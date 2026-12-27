"""Prepaid credit wallet — per-tenant balance in micro-USD with an append-only transaction
log. Powers metered AI-gateway billing: top-ups add credit, each metered call debits it, and
the balance gates whether a tenant may start a new call (soft cap: check-before, settle-after).
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tenant
from app.models.billing import (
    MICRO_USD_PER_USD,
    TXN_ADJUSTMENT,
    TXN_DEBIT,
    TXN_TOPUP,
    AiUsageEvent,
    CreditTransaction,
    TenantCredit,
)


class CreditService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def balance(self, tenant_id: str) -> int:
        """Current balance in micro-USD (0 when the tenant has no wallet yet)."""
        return await self.session.scalar(
            select(TenantCredit.balance_micro_usd).where(TenantCredit.tenant_id == tenant_id)
        ) or 0

    async def _apply(self, tenant_id: str, delta: int, *, kind: str, reference: str) -> int:
        """The database adds, not the panel: of two changes at once, both count."""
        dialect = sqlite if self.session.get_bind().dialect.name == "sqlite" else postgresql
        await self.session.execute(
            dialect.insert(TenantCredit)
            .values(tenant_id=tenant_id, balance_micro_usd=0)
            .on_conflict_do_nothing(index_elements=["tenant_id"])
        )
        await self.session.execute(
            update(TenantCredit)
            .where(TenantCredit.tenant_id == tenant_id)
            .values(balance_micro_usd=TenantCredit.balance_micro_usd + delta)
            .execution_options(synchronize_session=False)
        )
        # Read back on its own: the SQLite of enterprise Linux 8 can't answer an UPDATE. The row stays
        # this transaction's until it ends, so nobody else's change can come between the two.
        balance = await self.balance(tenant_id)
        self.session.add(
            CreditTransaction(
                tenant_id=tenant_id, delta_micro_usd=delta, kind=kind, reference=reference
            )
        )
        await self.session.flush()
        return balance

    async def topup(self, tenant_id: str, amount_micro_usd: int, *, reference: str = "") -> int:
        """Add prepaid credit (amount must be positive). Returns the new balance."""
        if amount_micro_usd <= 0:
            raise ValueError("Top-up amount must be positive.")
        return await self._apply(tenant_id, amount_micro_usd, kind=TXN_TOPUP, reference=reference)

    async def debit(self, tenant_id: str, amount_micro_usd: int, *, reference: str = "") -> int:
        """Consume credit for metered usage. Settle-after means the balance may dip slightly
        negative on the final call; that's expected and reconciled by the next top-up."""
        if amount_micro_usd < 0:
            raise ValueError("Debit amount must be non-negative.")
        return await self._apply(tenant_id, -amount_micro_usd, kind=TXN_DEBIT, reference=reference)

    async def adjust(self, tenant_id: str, delta_micro_usd: int, *, reference: str = "") -> int:
        """Manual compensating correction (can be positive or negative)."""
        return await self._apply(tenant_id, delta_micro_usd, kind=TXN_ADJUSTMENT, reference=reference)

    async def overview(self, *, days: int = 30) -> list[dict]:
        """Platform-admin view: every tenant with its wallet balance + recent AI spend."""
        tenants = list((await self.session.scalars(select(Tenant))).all())
        wallets = {
            w.tenant_id: w.balance_micro_usd
            for w in (await self.session.scalars(select(TenantCredit))).all()
        }
        since = datetime.now(UTC) - timedelta(days=days)
        rows = (
            await self.session.execute(
                select(
                    AiUsageEvent.tenant_id,
                    func.sum(AiUsageEvent.billed_micro_usd),
                    func.count(),
                )
                .where(AiUsageEvent.created_at >= since)
                .group_by(AiUsageEvent.tenant_id)
            )
        ).all()
        spend = {r[0]: (int(r[1] or 0), int(r[2] or 0)) for r in rows}
        out: list[dict] = []
        for t in tenants:
            billed, count = spend.get(t.id, (0, 0))
            out.append({
                "tenant_id": t.id,
                "tenant_name": t.name,
                "tenant_slug": t.slug,
                "balance_usd": wallets.get(t.id, 0) / MICRO_USD_PER_USD,
                "spend_30d_usd": billed / MICRO_USD_PER_USD,
                "requests_30d": count,
            })
        # The id settles ties, so that a list read in pages repeats and skips nobody.
        out.sort(key=lambda x: (-x["spend_30d_usd"], x["tenant_id"]))
        return out

    async def transactions(self, tenant_id: str, *, limit: int = 100) -> list[CreditTransaction]:
        rows = await self.session.scalars(
            select(CreditTransaction)
            .where(CreditTransaction.tenant_id == tenant_id)
            .order_by(CreditTransaction.created_at.desc())
            .limit(limit)
        )
        return list(rows.all())
