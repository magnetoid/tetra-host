#!/usr/bin/env bash
# The console answers, old addresses lead into it, and nothing is left of the dashboard before it.
set -euo pipefail
site="${1:-http://127.0.0.1:8099}"
app="${APP_DIR:-/opt/tetra-host}"
fail() { echo "✗ $*" >&2; exit 1; }
leads_to() { curl -fsS -o /dev/null -w '%{redirect_url}' "$site$1"; }

page="$(curl -fsS "$site/auth/login")"
[[ "$page" == *"Use single sign-on"* ]] || fail "$site/auth/login isn't the console"
curl -fsS -o /dev/null "$site/api/health" || fail "$site/api/health doesn't answer"
to="$(leads_to /monitors)"
[[ "$to" == */settings/uptime ]] || fail "$site/monitors leads to '$to'"
to="$(leads_to /audit)"
[[ "$to" == */admin/audit-log ]] || fail "$site/audit leads to '$to'"
to="$(leads_to /mail)"
[[ "$to" == */domains ]] || fail "$site/mail leads to '$to'"
to="$(leads_to /projects)"
[[ "$to" == */auth/login* ]] || fail "$site/projects is open without signing in ('$to')"

! systemctl is-active -q tetra-classic || fail "the old dashboard still runs"
for left in /etc/systemd/system/tetra-classic.service "$app/apps/web" "$app/data/classic.env"; do
  [[ ! -e "$left" ]] || fail "$left is still there"
done
[[ -z "$(find /etc/systemd/system -name 'tetra-classic*')" ]] || fail "the old dashboard still starts with the server"
echo "✓ the console answers at $site, alone"
