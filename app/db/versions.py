"""Which migration a database is at, and what that means for the start of the panel."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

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
