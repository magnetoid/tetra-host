#!/usr/bin/env bash
#
# Puts up a Mailcow on a throwaway GitHub machine, for tests/test_real_mail.py. Never run this
# anywhere else: it takes the ports and the name of a real mail server.
#
#   scripts/ci/mailcow.sh 2026-05c
#
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == "true" ]] || { echo "Only for GitHub Actions." >&2; exit 1; }

REF="$1"
DIR=/opt/mailcow-trial
KEY="$(openssl rand -hex 16)"

sudo mkdir -p "$DIR"
sudo chown "$USER" "$DIR"
git clone -q --depth 1 --branch "$REF" https://github.com/mailcow/mailcow-dockerized "$DIR"
cd "$DIR"
echo "127.0.0.1 mail.trial.test" | sudo tee -a /etc/hosts >/dev/null

# Its answers come from the environment. --dev keeps the version that was asked for.
export MAILCOW_HOSTNAME=mail.trial.test MAILCOW_TZ=UTC SKIP_CLAMD=y
sudo -E bash ./generate_config.sh --dev </dev/null
sudo chown "$USER" mailcow.conf

set_to() {
  sed -i "/^#\?$1=/d" mailcow.conf
  echo "$1=$2" >>mailcow.conf
}
set_to COMPOSE_PROJECT_NAME mailcowtrial
set_to HTTP_PORT 8080
set_to HTTPS_PORT 8443
set_to HTTP_REDIRECT n
set_to SKIP_LETS_ENCRYPT y
set_to SKIP_CLAMD y
set_to SKIP_OLEFY y
set_to SKIP_SOGO y
set_to SKIP_FTS n
set_to SKIP_UNBOUND_HEALTHCHECK y
set_to USE_WATCHDOG n
set_to API_KEY "$KEY"
set_to API_ALLOW_FROM 127.0.0.1,172.22.1.1

docker compose pull -q
docker compose up -d
{
  echo "MAILCOW_URL=http://mail.trial.test:8080"
  echo "MAILCOW_API_KEY=$KEY"
} >>"$GITHUB_ENV"

echo "Waiting for Mailcow"
for _ in $(seq 120); do
  said="$(curl -sS -m 5 -H "X-API-Key: $KEY" http://mail.trial.test:8080/api/v1/get/domain/all 2>&1 || true)"
  if [[ "$said" == "{}" || "$said" == "[]" ]] \
    && docker compose exec -T dovecot-mailcow doveadm service status >/dev/null 2>&1; then
    echo "It answers."
    exit 0
  fi
  sleep 5
done
echo "Mailcow didn't start. It last said: ${said:0:500}" >&2
docker compose ps --all >&2
for service in dovecot-mailcow php-fpm-mailcow nginx-mailcow mysql-mailcow; do
  docker compose logs --tail 40 "$service" >&2
done
exit 1
