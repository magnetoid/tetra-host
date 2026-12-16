#!/usr/bin/env bash
#
# deploy.sh — roll a Tetra Host server forward to the latest code, safely and in order.
#
#   sudo scripts/deploy.sh                    # backend + console from origin/main
#   sudo scripts/deploy.sh --ref my-branch    # deploy another branch
#   sudo scripts/deploy.sh --backend-only     # skip the console build
#   sudo scripts/deploy.sh --console-only     # rebuild the console only
#   sudo scripts/deploy.sh --rollback-console # switch the console back to its previous build
#
# Backend: back up the database → pull → install deps → migrate → preflight → restart →
# wait for /ready. Nothing is restarted if an earlier step fails.
#
# Console: two Next.js apps at one address. `tetra-console` (apps/console) answers it, and passes
# /classic on to `tetra-classic` (apps/web), the dashboard from before it. Each is built into
# the idle one of its two slots (.next-a, .next-b) while the current build keeps serving; the
# service is switched to the new slot only after the build succeeds, and switched back if the
# new build doesn't answer. The active slots are recorded in data/console.env and
# data/classic.env (TETRA_NEXT_DIST_DIR), read by the services.
#
# On a server where apps/web still is the console, the first run puts apps/console in its place.
# --rollback-console undoes that too, until the next deploy.
#
# Env overrides: APP_DIR (/opt/tetra-host), USER_NAME (tetrahost), NODE_DIR (directory
# with node + pnpm; default $APP_DIR/.node/bin when present), KEEP_BACKUPS (10).
#
set -Eeuo pipefail

APP_DIR="${APP_DIR:-/opt/tetra-host}"
USER_NAME="${USER_NAME:-tetrahost}"
KEEP_BACKUPS="${KEEP_BACKUPS:-10}"
REF="main"
DO_BACKEND=1
DO_CONSOLE=1
ROLLBACK_CONSOLE=0

UNIT_DIR=/etc/systemd/system
# What served the console before apps/console did.
OLD_UNIT="$APP_DIR/data/tetra-console.service.before"
OLD_ENV="$APP_DIR/data/console.env.before"
BACKUP_DIR="$APP_DIR/data/backups"

STEP="starting"
log()  { STEP="$*"; printf '\033[1;36m==>\033[0m %s\n' "$*"; }
ok()   { printf '\033[1;32m ✓\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[warn]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[error]\033[0m %s\n' "$*" >&2; exit 1; }
trap 'printf "\033[1;31m[error]\033[0m deploy stopped during: %s\n" "$STEP" >&2' ERR

usage() { sed -n '2,/^[^#]/s/^# \{0,1\}//p' "$0"; exit 0; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --ref)              REF="${2:?--ref needs a branch}"; shift 2 ;;
    --backend-only)     DO_CONSOLE=0; shift ;;
    --console-only)     DO_BACKEND=0; shift ;;
    --rollback-console) ROLLBACK_CONSOLE=1; DO_BACKEND=0; DO_CONSOLE=0; shift ;;
    -h|--help)          usage ;;
    *) die "Unknown option: $1 (try --help)" ;;
  esac
done

[[ $EUID -eq 0 ]] || die "Run as root (sudo scripts/deploy.sh)."
# A server installed from a copy of the code can still build its console.
[[ -d "$APP_DIR/.git" || $DO_BACKEND -eq 0 ]] || die "$APP_DIR is not a git checkout."

# One deploy at a time.
exec 9>/run/tetra-deploy.lock
flock -n 9 || die "Another deploy is running."

as_app() { sudo -u "$USER_NAME" -H env PATH="$PATH" "$@"; }
in_app() { as_app bash -c "cd '$APP_DIR' && set -a && . ./.env && set +a && $*"; }

# Wait until a URL answers with HTTP 200 (extra curl args after the URL).
wait_for_200() {
  local url="$1" seconds="$2"; shift 2
  local code=""
  for _ in $(seq "$seconds"); do
    code="$(curl -s -o /dev/null -w '%{http_code}' "$@" "$url" || true)"
    [[ "$code" == "200" ]] && return 0
    sleep 1
  done
  warn "$url answered ${code:-nothing} after ${seconds}s"
  return 1
}

# ── Console slots ─────────────────────────────────────────────────────────
# The functions below work on the app that was last chosen with `use`.
CLASSIC_URL="http://127.0.0.1:8097"
use() {
  case "$1" in
    console)
      NAME="console"; UNIT="tetra-console"; WEB_DIR="$APP_DIR/apps/console"
      LOGIN="http://127.0.0.1:8099/auth/login"; BUILD_ENV="TETRA_CLASSIC_URL=$CLASSIC_URL" ;;
    classic)
      NAME="classic dashboard"; UNIT="tetra-classic"; WEB_DIR="$APP_DIR/apps/web"
      LOGIN="$CLASSIC_URL/classic/auth/login"; BUILD_ENV="NEXT_PUBLIC_BASE_PATH=/classic" ;;
  esac
  SLOT_ENV="$APP_DIR/data/$1.env"
  BUILD_LOG="$APP_DIR/logs/$1-build.log"
}

slot_setting()  { [[ -f "$SLOT_ENV" ]] && sed -n "s/^$1=//p" "$SLOT_ENV" || true; }
active_slot()   { local s; s="$(slot_setting TETRA_NEXT_DIST_DIR)"; printf '%s' "${s:-.next}"; }
previous_slot() { slot_setting TETRA_NEXT_PREVIOUS_DIST_DIR; }

other_slot() { [[ "$1" == ".next-a" ]] && printf '.next-b' || printf '.next-a'; }

write_slots() {
  local tmp
  tmp="$(mktemp "$APP_DIR/data/.slots.XXXXXX")"
  printf 'TETRA_NEXT_DIST_DIR=%s\nTETRA_NEXT_PREVIOUS_DIST_DIR=%s\n' "$1" "$2" > "$tmp"
  chmod 0644 "$tmp"
  mv -f "$tmp" "$SLOT_ENV"
}

install_unit() {
  cmp -s "$APP_DIR/systemd/$UNIT.service" "$UNIT_DIR/$UNIT.service" && return 0
  install -m 0644 "$APP_DIR/systemd/$UNIT.service" "$UNIT_DIR/$UNIT.service"
  systemctl daemon-reload
  systemctl enable -q "$UNIT"
}

switch_to() { write_slots "$1" "$2"; systemctl restart "$UNIT"; }
answers()   { wait_for_200 "$LOGIN" 30; }

# True where apps/web still answers the console's address.
before_takeover() { grep -qs "^WorkingDirectory=.*/apps/web$" "$UNIT_DIR/tetra-console.service"; }

undo_takeover() {
  log "Putting the earlier dashboard back in its place"
  install -m 0644 "$OLD_UNIT" "$UNIT_DIR/tetra-console.service"
  if [[ -f "$OLD_ENV" ]]; then cp -p "$OLD_ENV" "$APP_DIR/data/console.env"; else rm -f "$APP_DIR/data/console.env"; fi
  systemctl daemon-reload
  systemctl restart tetra-console
  wait_for_200 "http://127.0.0.1:8099/auth/login" 30
}

# Build the app chosen with `use` beside the running build, then switch to it.
deploy_app() {
  local takeover=0 built=1 current next
  if [[ "$UNIT" == "tetra-console" ]] && before_takeover; then
    takeover=1; current=""; next=".next-a"
  else
    current="$(active_slot)"; next="$(other_slot "$current")"
  fi

  log "Building the $NAME into $next (${current:-the earlier dashboard} is still serving)"
  as_app rm -rf "${WEB_DIR:?}/$next"
  as_app bash -c "cd '$WEB_DIR' && NODE_ENV=production TETRA_NEXT_DIST_DIR='$next' $BUILD_ENV pnpm build" \
    > "$BUILD_LOG" 2>&1 || built=0
  # `next build` may add its build folder's type paths to tsconfig.json; keep the
  # checkout clean so the next deploy's working-tree check passes.
  [[ ! -d "$APP_DIR/.git" ]] || as_app git -C "$APP_DIR" checkout -q -- "$WEB_DIR/tsconfig.json"
  [[ $built -eq 1 ]] || { tail -n 30 "$BUILD_LOG" >&2; die "The build of the $NAME failed; nothing was switched."; }
  [[ -f "$WEB_DIR/$next/BUILD_ID" ]] || die "The build of the $NAME left no BUILD_ID; nothing was switched."

  log "Switching the $NAME to $next"
  if [[ $takeover -eq 1 ]]; then
    cp -p "$UNIT_DIR/tetra-console.service" "$OLD_UNIT"
    if [[ -f "$SLOT_ENV" ]]; then cp -p "$SLOT_ENV" "$OLD_ENV"; else rm -f "$OLD_ENV"; fi
  fi
  install_unit
  switch_to "$next" "$current"
  if ! answers; then
    journalctl -u "$UNIT" -n 20 --no-pager >&2 || true
    if [[ $takeover -eq 1 ]]; then
      undo_takeover || warn "The earlier dashboard does not answer either."
      die "The new console did not answer. The earlier dashboard is back."
    fi
    [[ -f "$WEB_DIR/$current/BUILD_ID" ]] || die "The $NAME does not answer, and has no earlier build."
    warn "The new build of the $NAME does not answer; switching back to $current"
    # Nothing to go back to: the other slot holds the build that doesn't answer.
    switch_to "$current" ""
    answers || warn "$current does not answer either."
    die "The $NAME was rolled back to $current."
  fi
  ok "$NAME serving $next"
}

if [[ $DO_CONSOLE -eq 1 || $ROLLBACK_CONSOLE -eq 1 ]]; then
  NODE_DIR="${NODE_DIR:-}"
  [[ -z "$NODE_DIR" && -x "$APP_DIR/.node/bin/node" ]] && NODE_DIR="$APP_DIR/.node/bin"
  [[ -n "$NODE_DIR" ]] && export PATH="$NODE_DIR:$PATH"
  command -v node >/dev/null || die "node not found (set NODE_DIR)."
  node_major="$(node -v | sed -n 's/^v\([0-9]\{1,\}\).*/\1/p')"
  [[ "${node_major:-0}" -ge 22 ]] || die "Node 22+ required for the console, found $(node -v)."
  command -v pnpm >/dev/null || die "pnpm not found next to node (corepack enable)."
fi

if [[ $ROLLBACK_CONSOLE -eq 1 ]]; then
  use console
  if [[ -f "$OLD_UNIT" ]] && ! before_takeover; then
    undo_takeover || die "The earlier dashboard does not answer."
    ok "the earlier dashboard is back; the next deploy replaces it again"
    exit 0
  fi
  current="$(active_slot)"
  previous="$(previous_slot)"
  [[ -n "$previous" && -f "$WEB_DIR/$previous/BUILD_ID" ]] \
    || die "No previous console build to go back to."
  log "Switching the console back from $current to $previous"
  switch_to "$previous" "$current"
  if ! answers; then
    switch_to "$current" ""
    answers || warn "$current does not answer either."
    die "The previous console build does not answer. Switched back to $current."
  fi
  ok "console serving $previous"
  exit 0
fi

# ── Backend ───────────────────────────────────────────────────────────────
if [[ $DO_BACKEND -eq 1 ]]; then
  PREV_COMMIT="$(as_app git -C "$APP_DIR" rev-parse --short HEAD)"
  log "Checking the working tree"
  as_app git -C "$APP_DIR" diff --quiet HEAD -- \
    || die "Tracked files in $APP_DIR have local changes; commit or discard them first."

  log "Backing up the database"
  db_info="$(in_app ".venv/bin/python -c 'from app.config import get_settings; from sqlalchemy.engine import make_url; u = make_url(get_settings().database_url); print(u.get_backend_name(), u.database or \"\")'")"
  db_backend="${db_info%% *}"
  db_path="${db_info#* }"
  if [[ "$db_backend" == "sqlite" ]]; then
    [[ "$db_path" == /* ]] || db_path="$APP_DIR/${db_path#./}"
    as_app mkdir -p "$BACKUP_DIR"
    backup="$BACKUP_DIR/$(basename "$db_path" .db)-$(date +%Y%m%d-%H%M%S)-$PREV_COMMIT.db"
    as_app sqlite3 "$db_path" ".backup '$backup'"
    [[ "$(as_app sqlite3 -readonly "$backup" 'pragma integrity_check;')" == "ok" ]] \
      || die "Backup $backup failed its integrity check."
    ok "backup: $backup"
    # Keep the newest KEEP_BACKUPS automatic backups.
    find "$BACKUP_DIR" -maxdepth 1 -name '*.db' -printf '%T@ %p\n' | sort -rn \
      | tail -n "+$((KEEP_BACKUPS + 1))" | cut -d' ' -f2- | xargs -r rm -f --
  else
    warn "Database is $db_backend; back it up with its own tools (not done here)."
  fi

  log "Pulling origin/$REF"
  as_app git -C "$APP_DIR" fetch -q origin "$REF"
  # The running console reads its own folder, so a version without it would take it down.
  if grep -qs "^WorkingDirectory=.*/apps/console$" "$UNIT_DIR/tetra-console.service"; then
    as_app git -C "$APP_DIR" cat-file -e "origin/$REF:apps/console/package.json" 2>/dev/null \
      || die "origin/$REF is from before the new console. Run --rollback-console first, or choose another --ref."
  fi
  as_app git -C "$APP_DIR" reset -q --hard "origin/$REF"
  NEW_COMMIT="$(as_app git -C "$APP_DIR" rev-parse --short HEAD)"
  ok "$PREV_COMMIT → $NEW_COMMIT"

  log "Installing Python dependencies"
  as_app "$APP_DIR/.venv/bin/pip" install -q --disable-pip-version-check -r "$APP_DIR/requirements.txt"

  log "Running database migrations"
  in_app ".venv/bin/alembic upgrade head"

  log "Checking production configuration"
  as_app env APP_DIR="$APP_DIR" "$APP_DIR/scripts/check-production.sh"

  log "Restarting the backend"
  systemctl restart tetra-host
  if ! wait_for_200 "http://127.0.0.1:8088/ready" 30 -H "X-Forwarded-Proto: https"; then
    journalctl -u tetra-host -n 30 --no-pager >&2 || true
    die "Backend not ready. To go back: git -C $APP_DIR reset --hard $PREV_COMMIT, restore ${backup:-the database backup}, restart tetra-host."
  fi
  ok "backend ready"
fi

# ── Console ───────────────────────────────────────────────────────────────
if [[ $DO_CONSOLE -eq 1 ]]; then
  log "Installing console dependencies"
  as_app bash -c "cd '$APP_DIR' && pnpm install --frozen-lockfile --reporter=silent"

  if before_takeover; then
    # The build that apps/web serves now stays, and the classic one goes into its other slot.
    use console; serving="$(active_slot)"
    use classic; write_slots "$serving" ""
  else
    # The undo of the takeover needs a build that is overwritten now.
    rm -f "$OLD_UNIT" "$OLD_ENV"
  fi
  # The new console passes /classic on, so that has to be there first.
  use classic
  deploy_app
  use console
  deploy_app
fi

STEP="done"
ok "deploy finished$([[ -d "$APP_DIR/.git" ]] && printf ' at %s' "$(as_app git -C "$APP_DIR" rev-parse --short HEAD)" || true)"
