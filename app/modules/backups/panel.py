"""What of the panel itself is backed up: its database, its settings and the files of its apps.

It holds the keys of every team's backups, so with it and the recovery key all others open.
"""

import asyncio
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

from sqlalchemy.engine import make_url

from app.config import get_settings
from app.modules.backups.stores import BackupsNotReady
from app.services.docker_engine import Mount

DATABASE = "tetra_host.db"
_SETTINGS = (".env", "data/console.env", "data/classic.env")
_STACKS = "stacks"


def _stacks() -> Path:
    return Path(get_settings().engine_stacks_dir or "data/stacks").resolve()


async def copy_into(folder: Path) -> None:
    url = make_url(get_settings().database_url)
    if url.get_backend_name() != "sqlite" or not url.database:
        raise BackupsNotReady("Only the SQLite database can be backed up so far.")
    await asyncio.to_thread(_copy, Path(url.database).resolve(), folder)


def _copy(database: Path, folder: Path) -> None:
    # SQLite's own way: whole and in one piece, while the panel goes on writing.
    with (
        closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True)) as source,
        closing(sqlite3.connect(folder / DATABASE)) as target,
    ):
        source.backup(target)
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
