#!/usr/bin/env bash
#
# Turns a throwaway GitHub machine into a server that runs `main`, the way our own do. Never run
# this anywhere else.
#
set -euxo pipefail
[[ "${GITHUB_ACTIONS:-}" == "true" ]] || { echo "Only for GitHub Actions." >&2; exit 1; }

APP=/opt/tetra-host
HERE="$(git rev-parse --show-toplevel)"
git branch -f candidate HEAD
git branch -f main origin/main

sudo apt-get update -qq
sudo apt-get install -y -qq sqlite3 python3-venv
sudo npm install -g --silent n
sudo n 22
sudo npm install -g --silent pnpm@10.30.3

sudo useradd --system --create-home --home-dir "$APP" --shell /bin/bash tetrahost
sudo git config --system --add safe.directory '*'
as_app() { sudo -u tetrahost -H "$@"; }
cd /
as_app git -C "$APP" init -q
as_app git -C "$APP" remote add origin "file://$HERE"
chmod o+x "$HOME" # so that tetrahost can read the repository
as_app git -C "$APP" fetch -q origin main
as_app git -C "$APP" checkout -q -B main origin/main
as_app mkdir -p "$APP/data" "$APP/logs"
as_app python3 -m venv "$APP/.venv"
as_app "$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"
as_app tee "$APP/.env" >/dev/null <<EOF
APP_ENV=production
APP_SECRET=$(openssl rand -hex 32)
BASE_URL=https://panel.example.com
DATABASE_URL=sqlite:///./data/tetra_host.db
ALLOWED_HOSTS_RAW=panel.example.com,127.0.0.1,localhost
SESSION_HTTPS_ONLY=true
FORCE_HTTPS_REDIRECT=true
ENABLE_PROVIDER_ACTIONS=false
ADMIN_BOOTSTRAP_EMAIL=admin@example.com
ADMIN_BOOTSTRAP_PASSWORD=$(openssl rand -hex 16)
ADMIN_BOOTSTRAP_NAME=Admin
EOF
sudo cp "$APP"/systemd/*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start tetra-host
# The first start creates the database, which the deploy then migrates.
curl -fsS -o /dev/null --retry 60 --retry-delay 1 --retry-all-errors \
  -H "X-Forwarded-Proto: https" http://127.0.0.1:8088/ready
sudo "$APP/scripts/deploy.sh" --ref main
curl -fsS -o /dev/null http://127.0.0.1:8099/auth/login
