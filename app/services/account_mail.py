"""Messages about an account as a whole: it waits, it is ready, it wasn't approved."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser, Tenant
from app.services import mail_texts
from app.services.outbox import Outbox, console_link
from app.services.people import owners_of, platform_admins


async def new_account_waits(session: AsyncSession, account: Tenant, owner: AdminUser) -> None:
    """To every platform admin: somebody signed up and waits for them."""
    link = console_link("/admin/accounts")
    if link is None:
        return
    text = mail_texts.account_waits(account.name, owner.email, link)
    for admin in await platform_admins(session):
        await Outbox(session).tell("signup.waiting", admin.email, text)


async def account_was_approved(session: AsyncSession, account: Tenant) -> None:
    link = console_link("/auth/login")
    if link is None:
        return
    for owner in await owners_of(session, account.id):
        await Outbox(session).tell(
            "account.ready", owner.email, mail_texts.account_ready(account.name, link), tenant_id=account.id
        )


async def account_was_refused(session: AsyncSession, account: Tenant) -> None:
    for owner in await owners_of(session, account.id):
        await Outbox(session).tell(
            "account.refused", owner.email, mail_texts.account_refused(account.name), tenant_id=account.id
        )
