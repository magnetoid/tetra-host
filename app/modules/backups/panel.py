"""What of the panel itself is backed up: its database, its settings and the files of its apps.

It holds the keys of every team's backups, so with it and the recovery key all others open.
"""

import asyncio
import logging
import shlex
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

from sqlalchemy.engine import URL, make_url

from app.config import get_settings
from app.modules.backups.stores import BackupsNotReady
from app.services.docker_engine import DockerEngine, DockerEngineError, Mount

logger = logging.getLogger(__name__)

DATABASE = "tetra_host.db"
DUMP = "tetra_host.dump"
# The container that the panel's PostgreSQL runs in.
PANEL_DB_STACK, PANEL_DB_SERVICE = "tetra-panel-db", "db"
_READ_BACK = "pg_restore --list | grep -c 'TABLE DATA' >/dev/null"
_SETTINGS = (".env", "data/console.env")
_STACKS = "stacks"


def _stacks() -> Path:
    return Path(get_settings().engine_stacks_dir or "data/stacks").resolve()


async def copy_into(folder: Path, engine: DockerEngine) -> None:
    url = make_url(get_settings().database_url)
    if url.get_backend_name() == "postgresql":
        await _dump(url, folder, engine)
    elif url.get_backend_name() == "sqlite" and url.database:
        await asyncio.to_thread(_copy_file, Path(url.database).resolve(), folder)
    else:
        raise BackupsNotReady("The panel's database is of a kind that can't be backed up.")
    await asyncio.to_thread(_copy_settings, folder)


async def _dump(url: URL, folder: Path, engine: DockerEngine) -> None:
    """Whole and in one piece, while the panel goes on writing. Inside its own container the database asks for no
    password, so none is in a command."""
    dump = str(folder / DUMP)
    script = (
        f"exec pg_dump --format=custom --username={shlex.quote(url.username or '')} "
        f"--dbname={shlex.quote(url.database or '')}"
    )
    try:
        await engine.exec_to_file(PANEL_DB_STACK, PANEL_DB_SERVICE, script, dump)
        # One without a list of tables is found out now and not on the day it is needed.
        await engine.exec_from_gzip(PANEL_DB_STACK, PANEL_DB_SERVICE, _READ_BACK, dump)
    except DockerEngineError as exc:
        logger.warning("the panel's database couldn't be copied: %s", exc)
        raise BackupsNotReady("The panel's database couldn't be copied.") from exc


def _copy_file(database: Path, folder: Path) -> None:
    # SQLite's own way: whole and in one piece, while the panel goes on writing.
    with (
        closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True)) as source,
        closing(sqlite3.connect(folder / DATABASE)) as target,
    ):
        source.backup(target)


def _copy_settings(folder: Path) -> None:
    for name in _SETTINGS:
        if Path(name).is_file():
            copy = folder / Path(name).name
            shutil.copyfile(name, copy)
            copy.chmod(0o600)
    # Where restic sees the folder of the apps' files. They may belong to root, so they are
    # mounted there and not copied by the panel.
    (folder / _STACKS).mkdir()


def folders_inside(source: str) -> list[Mount]:
    stacks = _stacks()
    return [Mount(str(stacks), f"{source}/{_STACKS}", True)] if stacks.is_dir() else []
