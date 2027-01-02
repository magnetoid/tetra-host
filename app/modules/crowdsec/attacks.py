"""Keeping the attacks that CrowdSec found.

One address can try the apps of several teams in one go. So an attack is kept once for each host it was
aimed at, with only what was asked for there, and no team learns of another's.
"""

import json
import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from ipaddress import ip_address
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models import Attack, AttackNotice
from app.modules.analytics.countries import country_of
from app.services.engine_apps import app_at

logger = logging.getLogger("tetra.security")

KEEP_DAYS = 90
# So that nobody can fill the disk.
PER_DAY = 50_000
# Of one attack, what was asked for that is kept.
_ASKED = 20
_LONGEST_PATH = 300
_DAY = 86_400
_HOST = re.compile(r"[a-z0-9_.:\[\]-]{1,255}")
# Fewer values than SQLite takes in one question.
_AT_ONCE = 500


@dataclass
class _Found:
    ref: str
    kind: str
    address: str
    began_at: int
    at: int
    # By host: what was asked for there.
    hosts: dict[str, list[tuple[str, str, str]]] = field(default_factory=lambda: defaultdict(list))


def _plain(text: Any, longest: int) -> str:
    # Anybody can write anything into an address, and a database refuses some of it.
    return "".join(c for c in str(text or "") if c.isprintable())[:longest]


def _seconds(text: Any) -> int:
    return int(datetime.fromisoformat(str(text)).timestamp())


def _read(alert: dict[str, Any]) -> _Found | None:
    """None for what isn't one address doing something."""
    try:
        source = alert["source"]
        address = str(ip_address(str(source.get("ip") or source["value"])))
        found = _Found(
            ref=f"{alert['created_at']}/{alert['id']}"[:80], kind=_plain(alert["scenario"], 120), address=address,
            began_at=_seconds(alert["start_at"]), at=_seconds(alert["stop_at"]),
        )
        for event in alert.get("events") or []:
            said = {one["key"]: one["value"] for one in event.get("meta") or []}
            host = str(said.get("target_fqdn") or "").lower()
            # Whoever asks writes the host too. What can't be one isn't shown as if it were.
            found.hosts[host if _HOST.fullmatch(host) else ""].append((
                _plain(said.get("http_verb"), 10), _plain(str(said.get("http_path") or "").partition("?")[0], _LONGEST_PATH),
                _plain(said.get("http_status"), 3),
            ))
        if not found.hosts:
            found.hosts[""] = []
        return found
    except (KeyError, TypeError, ValueError, AttributeError):
        logger.info("an attack couldn't be read: %s", str(alert)[:200])
        return None


async def _known(session: AsyncSession, refs: list[str]) -> set[str]:
    known: set[str] = set()
    for start in range(0, len(refs), _AT_ONCE):
        known |= set(await session.scalars(
            select(Attack.ref).where(Attack.ref.in_(refs[start : start + _AT_ONCE]))
        ))
    return known


async def keep(alerts: list[dict[str, Any]], now: datetime) -> list[Attack]:
    """Those that weren't known. CrowdSec is asked about the last hour each minute, so most are."""
    found = {one.ref: one for alert in alerts if (one := _read(alert))}
    if not found:
        return []
    async with session_scope() as session:
        for ref in await _known(session, list(found)):
            del found[ref]
        today = int(now.timestamp()) // _DAY * _DAY
        room = PER_DAY - (await session.scalar(
            select(func.count()).select_from(Attack).where(Attack.at >= today)
        ) or 0)
        apps: dict[str, tuple[str, str]] = {}
        new: list[Attack] = []
        for one in sorted(found.values(), key=lambda f: f.at):
            for host, asked in one.hosts.items():
                if len(new) >= room:
                    break
                if host not in apps:
                    app = await app_at(session, host) if host else None
                    apps[host] = (app.tenant_id, app.project) if app else ("", "")
                team, project = apps[host]
                new.append(Attack(
                    ref=one.ref, host=host, kind=one.kind, address=one.address, country=country_of(one.address),
                    tenant_id=team, project=project,
                    # Those that CrowdSec shows. How many it counted in all may be at other teams too.
                    requests=max(1, len(asked)),
                    asked=json.dumps(list(dict.fromkeys(asked))[:_ASKED]), began_at=one.began_at, at=one.at,
                ))
        session.add_all(new)
    return new


async def forget_old(now: datetime) -> int:
    """How many went."""
    async with session_scope() as session:
        before = int((now - timedelta(days=KEEP_DAYS)).timestamp())
        await session.execute(delete(AttackNotice).where(AttackNotice.at < before))
        return (await session.execute(delete(Attack).where(Attack.at < before))).rowcount
