"""Uptime monitoring — periodic HTTP probes of tenant-owned URLs.

The scheduler calls :meth:`UptimeService.run_all_due` once a minute. Each enabled
monitor is probed; the latest status/latency is recorded; and on a state
*transition* (up→down or down→up) an ``app.down`` / ``app.up`` event is dispatched
through the tenant's notification channels. Probes are best-effort — a slow or
dead target is recorded as ``down``, never raised.

Nothing is written while a site or a webhook is waited for: SQLite has one writer, so
everybody else's changes would fail until it answers.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import UptimeMonitor
from app.models.uptime import HISTORY_DAYS, UPTIME_DOWN, UPTIME_UNKNOWN, UPTIME_UP, UptimeChange
from app.services.notifications import NotificationService
from app.services.plugin_settings import plugin_settings
from app.services.plugin_state import PluginStateService

logger = logging.getLogger(__name__)

APP_DOWN = "app.down"
APP_UP = "app.up"

# How many sites are asked at the same time.
AT_ONCE = 10

Notifier = Callable[[str, str, dict[str, Any]], Awaitable[Any]]


@dataclass(frozen=True, slots=True)
class Alert:
    tenant_id: str
    event: str
    payload: dict[str, Any]


class UptimeService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 10.0,
    ) -> None:
        self.session = session
        self._transport = transport
        self._timeout = timeout

    async def list_for_tenant(self, tenant_id: str) -> list[UptimeMonitor]:
        rows = await self.session.execute(
            select(UptimeMonitor)
            .where(UptimeMonitor.tenant_id == tenant_id)
            .order_by(UptimeMonitor.created_at.desc())
        )
        return list(rows.scalars())

    async def get(self, tenant_id: str, monitor_id: str) -> UptimeMonitor | None:
        monitor = await self.session.get(UptimeMonitor, monitor_id)
        if monitor is None or monitor.tenant_id != tenant_id:
            return None
        return monitor

    async def create(
        self, tenant_id: str, *, name: str, url: str, project_id: str | None = None
    ) -> UptimeMonitor:
        monitor = UptimeMonitor(
            tenant_id=tenant_id, name=name.strip(), url=url.strip(), project_id=project_id
        )
        self.session.add(monitor)
        await self.session.flush()
        return monitor

    async def delete(self, tenant_id: str, monitor_id: str) -> bool:
        monitor = await self.get(tenant_id, monitor_id)
        if monitor is None:
            return False
        await self.session.execute(delete(UptimeChange).where(UptimeChange.monitor_id == monitor.id))
        await self.session.delete(monitor)
        await self.session.flush()
        return True

    async def probe(self, url: str) -> tuple[str, int, str]:
        """Return (status, latency_ms, detail) for one probe. 2xx/3xx = up."""
        start = time.monotonic()
        try:
            # The timeout of httpx is for each piece of the answer. A page without an end needs one.
            async with asyncio.timeout(self._timeout * 3), httpx.AsyncClient(
                transport=self._transport, timeout=self._timeout, follow_redirects=False
            ) as client:
                resp = await client.get(url)
            latency = int((time.monotonic() - start) * 1000)
            if resp.status_code < 400:
                return UPTIME_UP, latency, f"HTTP {resp.status_code}"
            return UPTIME_DOWN, latency, f"HTTP {resp.status_code}"
        except Exception as exc:  # noqa: BLE001 — a mistyped address raises many things, none an answer
            latency = int((time.monotonic() - start) * 1000)
            return UPTIME_DOWN, latency, str(exc)[:255] or "unreachable"

    @staticmethod
    def _should_alert(previous: str, current: str) -> bool:
        # Alert on any real transition, but not the first-ever up (unknown→up is
        # "came online", nothing was wrong). unknown→down still alerts.
        if current == previous:
            return False
        return not (previous == UPTIME_UNKNOWN and current == UPTIME_UP)

    async def check_one(self, monitor: UptimeMonitor, notify: Notifier | None = None) -> str:
        """Probe one monitor, save the result, and alert on a transition."""
        # Whatever the caller has written is saved before the site is waited for.
        await self.session.commit()
        answer = await self.probe(monitor.url)
        found = await self.session.get(UptimeMonitor, monitor.id, populate_existing=True)
        if found is not None:
            await self._record(found, answer, notify)
        return monitor.status

    async def _record(
        self, monitor: UptimeMonitor, answer: tuple[str, int, str], notify: Notifier | None
    ) -> None:
        alert = await self._apply(monitor, answer)
        await self.session.commit()
        if alert is None:
            return
        try:
            await (notify or self._default_notify)(alert.tenant_id, alert.event, alert.payload)
        except Exception:  # noqa: BLE001 — alerting must never break the check loop
            logger.warning("uptime alert dispatch failed for monitor %s", monitor.id, exc_info=True)

    async def _apply(self, monitor: UptimeMonitor, answer: tuple[str, int, str]) -> Alert | None:
        """Put what a probe found on the monitor. Answers what its team should hear."""
        previous = monitor.status
        current, latency, detail = answer
        monitor.failures = (monitor.failures or 0) + 1 if current == UPTIME_DOWN else 0
        if current == UPTIME_DOWN != previous:
            chosen = await plugin_settings(self.session, "uptime", monitor.tenant_id)
            if monitor.failures < int(chosen["failures"]):
                # Not down yet: the team wants to see it fail more often first.
                current = previous
        monitor.status = current
        monitor.last_checked_at = datetime.now(UTC)
        monitor.last_latency_ms = latency
        monitor.last_detail = detail
        if monitor.counting_since is None:
            monitor.counting_since = monitor.last_checked_at
        if current != previous:
            self.session.add(
                UptimeChange(
                    monitor_id=monitor.id, tenant_id=monitor.tenant_id, status=current,
                    at=monitor.last_checked_at,
                )
            )
        if not self._should_alert(previous, current):
            return None
        return Alert(
            monitor.tenant_id,
            APP_DOWN if current == UPTIME_DOWN else APP_UP,
            {
                "monitor": monitor.name,
                "url": monitor.url,
                "status": current,
                "latency_ms": latency,
                "detail": detail,
            },
        )

    async def _default_notify(self, tenant_id: str, event: str, payload: dict[str, Any]) -> None:
        await NotificationService(self.session).dispatch(tenant_id, event, payload)

    async def run_all_due(self, notify: Notifier | None = None) -> int:
        """Probe every enabled monitor of the teams that have the plugin on.

        Returns how many ran. The others keep their last status, so nobody is alerted about
        what happened in between. Each result is saved by itself.
        """
        await self.session.execute(
            delete(UptimeChange).where(
                UptimeChange.at < datetime.now(UTC) - timedelta(days=HISTORY_DAYS)
            )
        )
        paused = await PluginStateService(self.session, get_settings()).paused("uptime")
        rows = await self.session.execute(
            select(UptimeMonitor).where(UptimeMonitor.enabled.is_(True))
        )
        due = [(m.id, m.url) for m in rows.scalars() if not paused.covers(m.tenant_id)]
        await self.session.commit()
        turns = asyncio.Semaphore(AT_ONCE)

        async def check(monitor_id: str, url: str) -> None:
            async with turns:
                try:
                    answer = await self.probe(url)
                    async with session_scope() as session:
                        monitor = await session.get(UptimeMonitor, monitor_id)
                        # Somebody may have removed or paused it while its site was asked.
                        if monitor is not None and monitor.enabled:
                            await UptimeService(session)._record(monitor, answer, notify)
                except Exception:  # noqa: BLE001 — one team's check must never stop another's
                    logger.exception("uptime check %s failed", monitor_id)

        await asyncio.gather(*(check(*one) for one in due))
        return len(due)
