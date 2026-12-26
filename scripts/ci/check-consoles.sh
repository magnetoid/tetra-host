#!/usr/bin/env bash
# Both dashboards answer at one address, and the old addresses lead into the new one.
set -euo pipefail
site="${1:-http://127.0.0.1:8099}"
fail() { echo "✗ $*" >&2; exit 1; }

page="$(curl -fsS "$site/auth/login")"
[[ "$page" == *"Use single sign-on"* ]] || fail "$site/auth/login isn't the new console"
page="$(curl -fsS "$site/classic/auth/register")"
[[ "$page" == *"/classic/_next/"* ]] || fail "$site/classic isn't the classic dashboard"
# People sign in at one page, which can ask for the code of two-step sign-in.
to="$(curl -fsS -o /dev/null -w '%{redirect_url}' "$site/classic/auth/login")"
[[ "$to" == "$site/auth/login" ]] || fail "$site/classic/auth/login leads to '$to'"
# No old address opens the classic dashboard by itself any more.
to="$(curl -fsS -o /dev/null -w '%{redirect_url}' "$site/monitors")"
[[ "$to" == */settings/uptime ]] || fail "$site/monitors leads to '$to'"
curl -fsS -o /dev/null "$site/api/health" || fail "$site/api/health doesn't answer"
# Platform admin is in the new console now.
to="$(curl -fsS -o /dev/null -w '%{redirect_url}' "$site/audit")"
[[ "$to" == */admin/audit-log ]] || fail "$site/audit leads to '$to'"
# A domain's mail is its Mail tab in the new console now.
to="$(curl -fsS -o /dev/null -w '%{redirect_url}' "$site/mail")"
[[ "$to" == */domains ]] || fail "$site/mail leads to '$to'"
to="$(curl -fsS -o /dev/null -w '%{redirect_url}' "$site/projects")"
[[ "$to" == */auth/login* ]] || fail "$site/projects is open without signing in ('$to')"
echo "✓ both dashboards answer at $site"
