#!/usr/bin/env bash
set -euo pipefail

APP_DIR=${APP_DIR:-/opt/tetra-host}
PYTHON=${PYTHON:-"$APP_DIR/.venv/bin/python"}

if [[ ! -f "$APP_DIR/.env" ]]; then
  echo "Missing $APP_DIR/.env"
  exit 1
fi

if [[ ! -x "$PYTHON" ]]; then
  echo "Missing Python interpreter at $PYTHON"
  exit 1
fi

(
  cd "$APP_DIR"
  set -a
  source ./.env
  set +a

  "$PYTHON" - <<'PY'
from urllib.parse import urlparse

from app.config import get_settings

settings = get_settings()
required = [
    ("APP_SECRET", settings.app_secret),
    ("DATABASE_URL", settings.database_url),
]

for key, value in required:
    if not value:
        raise SystemExit(f"Missing required setting: {key}")

if settings.is_production and settings.app_secret.startswith("change-me"):
    raise SystemExit("APP_SECRET still uses the insecure default.")

if settings.is_production:
    parsed_base_url = urlparse(settings.base_url)
    if parsed_base_url.scheme != "https":
        raise SystemExit("Production BASE_URL must use https.")
    if not parsed_base_url.hostname:
        raise SystemExit("Production BASE_URL must include a hostname.")
    if parsed_base_url.hostname not in settings.allowed_hosts:
        raise SystemExit("Production BASE_URL hostname must be present in ALLOWED_HOSTS_RAW.")
    if settings.console_url:
        parsed_console_url = urlparse(settings.console_url)
        if parsed_console_url.scheme != "https" or not parsed_console_url.hostname:
            raise SystemExit("Production CONSOLE_URL must use https and include a hostname.")
    if not settings.session_https_only:
        raise SystemExit("SESSION_HTTPS_ONLY must be true in production.")
    if not settings.force_https_redirect:
        raise SystemExit("FORCE_HTTPS_REDIRECT must be true in production.")

print("Configuration preflight passed.")

import shutil

if shutil.which("ssh") is None:
    # Everything else works without it.
    print("WARNING: ssh isn't installed, so private repositories can't be deployed. Install openssh-client.")

# Never a reason not to start: the panel is needed to see what is wrong.
try:
    import asyncio

    from app.services.docker_engine import DockerEngine
    from app.services.edge import edge_enabled
    from app.services.edge_status import edge_status

    engine = DockerEngine(docker_bin=settings.docker_bin)
    routing = asyncio.run(edge_status(engine))
    if routing.works is False:
        print(f"! Visitors can't reach apps: {routing.reason} See scripts/install-edge.sh.")
    if edge_enabled() and asyncio.run(engine.router_log_never_ends()):
        print("! Analytics can't count: the router's log has no size limit. Run scripts/install-edge.sh --renew.")
except Exception as exc:
    print(f"! Could not check the router: {exc}")
PY
)
