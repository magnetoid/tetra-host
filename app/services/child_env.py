"""The environment of the programs that the panel starts, such as git, nixpacks and docker.

They work on code and compose files of customers, which can ask for a variable by its name. The
panel's own environment is its whole `.env`, so they get only what such a program needs to run.
"""

import os
from collections.abc import Mapping

_NAMES = frozenset({
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TZ", "TMPDIR",
    "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR", "SSL_CERT_FILE", "SSL_CERT_DIR",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY",
})
_PREFIXES = ("LC_", "DOCKER_", "BUILDKIT_")


def child_env(extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """``extra`` is what was made for this one program, such as an app's generated passwords."""
    passed = {
        name: value for name, value in os.environ.items()
        if name.upper() in _NAMES or name.startswith(_PREFIXES)
    }
    # Nobody is there to answer when git asks for a password.
    return {**passed, "GIT_TERMINAL_PROMPT": "0", **(extra or {})}
