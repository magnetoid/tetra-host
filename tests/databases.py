"""A database for every test. `DATABASE_URL` says which kind: a SQLite file, which is what tests take by themselves, or
a PostgreSQL server where the user may create databases. There every database but the ones made here is left alone."""

import asyncio
import os
import shutil
from pathlib import Path

import asyncpg
from alembic.config import Config
from sqlalchemy.engine import make_url

from alembic import command

URL = make_url(os.environ["DATABASE_URL"])
ON_POSTGRES = URL.get_backend_name() == "postgresql"
SQLITE_FILE = Path(URL.database) if not ON_POSTGRES else None
_NEW = f"{URL.database}_new"


def _on_the_server(*statements: str) -> None:
    assert URL.database.startswith("test_"), "tests drop their database: its name has to begin with test_"

    async def go() -> None:
        connection = await asyncpg.connect(
            host=URL.host, port=URL.port or 5432, user=URL.username, password=URL.password,
            database="postgres",
        )
        try:
            for statement in statements:
                await connection.execute(statement)
        finally:
            await connection.close()

    asyncio.run(go())


def _drop(name: str) -> str:
    return f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'


def _create(name: str, like: str = "template1") -> str:
    return f'CREATE DATABASE "{name}" TEMPLATE "{like}"'


def forget_engine() -> None:
    """It is bound to the event loop of a test that has ended."""
    import app.db.session as session

    session._engine = None
    session._session_factory = None


def forget() -> None:
    """After a test. On a server the next one drops the database, together with making its own."""
    forget_engine()
    if not ON_POSTGRES:
        SQLITE_FILE.unlink(missing_ok=True)


def new(folder: Path) -> None:
    """What the panel's first start makes. Every test gets a copy, because making one takes seconds."""
    from app.db import close_db, init_db

    async def start() -> None:
        await init_db()
        await close_db()

    forget()
    if ON_POSTGRES:
        _on_the_server(_drop(_NEW), _drop(URL.database), _create(URL.database))
        command.upgrade(Config("alembic.ini"), "head")
        asyncio.run(start())
        _on_the_server(f'ALTER DATABASE "{URL.database}" RENAME TO "{_NEW}"')
    else:
        SQLITE_FILE.parent.mkdir(exist_ok=True)
        asyncio.run(start())
        shutil.move(SQLITE_FILE, folder / "new.db")


def copy(folder: Path) -> None:
    forget_engine()
    if ON_POSTGRES:
        _on_the_server(_drop(URL.database), _create(URL.database, _NEW))
    else:
        shutil.copyfile(folder / "new.db", SQLITE_FILE)


def empty() -> None:
    """Nothing in it, as on a server before the first start. SQLite makes the file itself."""
    forget()
    if ON_POSTGRES:
        _on_the_server(_drop(URL.database), _create(URL.database))
