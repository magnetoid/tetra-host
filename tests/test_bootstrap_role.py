import asyncio
import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import select, update

from app.config import get_settings
from app.db import session_scope
from app.models import AdminUser
from app.modules.auth.service import AuthService


def test_bootstrap_admin_is_platform_admin(client):
    async def go():
        async with session_scope() as s:
            admin = (await s.scalars(select(AdminUser).where(AdminUser.email == "admin@example.com"))).first()
            assert admin is not None
            assert admin.role == "platform_admin"

    asyncio.run(go())


NEW = "someone@example.com"


async def _platform_admins() -> list[str]:
    async with session_scope() as s:
        return sorted(await s.scalars(select(AdminUser.email).where(AdminUser.role == "platform_admin")))


async def _start() -> None:
    """What a start of the panel does about the first admin."""
    async with session_scope() as s:
        await AuthService(s).ensure_bootstrap_admin(get_settings())


async def _change(**values) -> None:
    async with session_scope() as s:
        await s.execute(update(AdminUser).values(**values))


def test_a_start_makes_no_second_admin_after_the_first_changed_their_email(client):
    async def go():
        await _change(email=NEW)
        await _start()
        return await _platform_admins()

    assert asyncio.run(go()) == [NEW]


def test_a_start_makes_an_admin_where_none_can_sign_in(client):
    async def go():
        await _change(email=NEW, is_active=False)
        await _start()
        return await _platform_admins()

    assert asyncio.run(go()) == ["admin@example.com", NEW]


def test_the_script_makes_the_admin_it_was_asked_for_beside_another(client, tmp_path):
    """`scripts/bootstrap-admin.sh` is the way back in when nobody can sign in any more."""
    root = Path(__file__).parent.parent
    # The script goes to a folder of its own, so the address of a file has to be a whole one.
    url = os.environ["DATABASE_URL"].replace(":///./", f":///{root}/")
    (tmp_path / ".env").write_text(f"DATABASE_URL={url}\n")
    ran = subprocess.run(
        ["bash", str(root / "scripts/bootstrap-admin.sh")], capture_output=True, text=True,
        env={**os.environ, "APP_DIR": str(tmp_path), "PYTHON": sys.executable, "PYTHONPATH": str(root),
             "ADMIN_EMAIL": NEW, "ADMIN_PASSWORD": "a-long-test-password"},
    )
    assert ran.returncode == 0, ran.stderr
    assert asyncio.run(_platform_admins()) == ["admin@example.com", NEW]
