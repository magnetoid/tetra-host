"""Which migration a database is at, and what that means for the start of the panel."""

import logging
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, inspect, text

logger = logging.getLogger(__name__)

# Repo root (…/app/db/versions.py → parents[2]) so Alembic resolves regardless of
# the process working directory (systemd runs with WorkingDirectory=/opt/tetra-host).
_REPO_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = _REPO_ROOT / "alembic.ini"


def _on_disk() -> ScriptDirectory:
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("script_location", str(_REPO_ROOT / "alembic"))
    return ScriptDirectory.from_config(config)


def newest() -> str | None:
    return _on_disk().get_current_head()


class DatabaseNotReady(RuntimeError):
    """The panel can't work on this database yet. The message says what helps."""


_HOW = "Run: .venv/bin/alembic upgrade head"


def is_empty(connection: Connection) -> bool:
    """Nothing is in it. Tables that no migration of ours has marked are somebody's, so those are refused."""
    if of(connection) is not None:
        return False
    if set(inspect(connection).get_table_names()) - {"alembic_version"}:
        raise DatabaseNotReady("The panel's database has tables but no version. Nothing was changed.")
    return True


def of(connection: Connection) -> str | None:
    if "alembic_version" not in inspect(connection).get_table_names():
        return None
    return connection.scalar(text("SELECT version_num FROM alembic_version"))


def ready_to_start(connection: Connection) -> None:
    """Refuse a database that is behind. One that this code doesn't know is newer: a deployment was taken back, and
    the tables it left serve the old code too."""
    if is_empty(connection):
        raise DatabaseNotReady(f"The panel's database is empty. {_HOW}")
    disk, now = _on_disk(), of(connection)
    if now == disk.get_current_head():
        return
    if now in {script.revision for script in disk.walk_revisions()}:
        raise DatabaseNotReady(
            f"The panel's database is at {now} and needs {disk.get_current_head()}. {_HOW}"
        )
    logger.warning("the database is at %s, which this version of the panel doesn't know: it is newer", now)
