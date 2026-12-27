"""Backups of mail that were begun on this server and may have left something in the stores.

A snapshot that no row names has everybody's mail and would stay for good. But one that isn't
named can also be good: after a server was lost the panel's own database is older than the store.
So only what this server itself began is ever looked for. That is written down in files beside the
stores here, which are lost with the server, unlike the database.
"""

from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from app.config import get_settings


@dataclass(frozen=True, slots=True)
class Begun:
    file: Path
    # What its snapshots are tagged with.
    tag: str
    backup_id: str


def _folder() -> Path:
    return Path(get_settings().backup_dir).resolve() / ".mail-begun"


def begin(backup_id: str) -> str:
    """The tag for a backup that begins. One that is tried again gets another."""
    return write_down(f"run:{uuid4()}", backup_id)


def write_down(tag: str, backup_id: str) -> str:
    _folder().mkdir(mode=0o700, parents=True, exist_ok=True)
    (_folder() / str(uuid4())).write_text(f"{tag}\n{backup_id}")
    return tag


def begun() -> list[Begun]:
    folder = _folder()
    notes = sorted(folder.iterdir()) if folder.is_dir() else []
    return [Begun(note, *told) for note in notes if len(told := note.read_text().split("\n")) == 2]
