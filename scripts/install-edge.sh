#!/usr/bin/env bash
# Run the router that sends visitors to the apps: caddy-docker-proxy, which reads its routes from
# the labels of containers (prefix "tetra").
#
# Safe to run again, and the way to repair it: after a restart of Docker the router can be stopped,
# and its network can be gone or be another one of the same name. A router or app that remembers the
# old network refuses to start until it is taken off it. Apps that somebody stopped stay stopped.
#
# The panel's .env needs:   EDGE_NETWORK=tetra-edge   APPS_BASE_DOMAIN=apps.example.com
# The web server in front of it sends *.apps.example.com to 127.0.0.1:8090.
#
# EDGE_LISTEN may name more addresses, separated by spaces, for example one that Cloudflare reaches
# for customers' own domains (ADR 0009). Let the firewall accept only Cloudflare there.
#
# --renew makes the router anew when its log has no size limit, as in one made by an earlier version
# of this script. Apps can't be reached for some seconds. The old one stays, stopped, as
# <name>-before, and comes back when the new one doesn't run.
set -euo pipefail

RENEW=""
case "${1:-}" in
  "") ;;
  --renew) RENEW=1 ;;
  *) echo "usage: $0 [--renew]" >&2; exit 2 ;;
esac

NAME="${EDGE_CONTAINER:-tetra-caddy}"
NETWORK="${EDGE_NETWORK:-tetra-edge}"
LISTEN="${EDGE_LISTEN:-127.0.0.1:8090}"
IMAGE="${EDGE_IMAGE:-lucaslorentz/caddy-docker-proxy:alpine}"

if ! docker network inspect "$NETWORK" >/dev/null 2>&1; then
  docker network create --driver bridge "$NETWORK" >/dev/null
  echo "✓ created the network $NETWORK"
fi

# Which network of this name a container is on, if any.
network_of() {
  docker container inspect -f "{{with index .NetworkSettings.Networks \"$2\"}}{{.NetworkID}}{{end}}" "$1"
}

# Put a container on a network, unless it is on it already.
join() {
  local network="${2:-$NETWORK}" had now
  now=$(docker network inspect -f '{{.Id}}' "$network") || return 1
  had=$(network_of "$1" "$network")
  if [[ "$had" == "$now" ]]; then return; fi
  if [[ -n "$had" ]]; then docker network disconnect -f "$network" "$1" 2>/dev/null || true; fi
  docker network connect "$network" "$1" || return 1
  echo "✓ connected $1 to $network"
}

# Docker keeps everything a container writes unless it has a limit, and the router writes down requests.
log_never_ends() {
  [[ "$(docker container inspect -f '{{.HostConfig.LogConfig.Type}} {{index .HostConfig.LogConfig.Config "max-size"}}' "$NAME")" =~ ^json-file\ *$ ]]
}

is_running() {
  [[ "$(docker container inspect -f '{{.State.Running}} {{.State.Restarting}}' "$NAME")" == "true false" ]]
}

run_router() {
  local ports=() address
  for address in $LISTEN; do ports+=(-p "$address:80"); done
  docker run -d \
    --name "$NAME" \
    --restart unless-stopped \
    --network "$NETWORK" \
    --log-driver json-file --log-opt max-size=10m --log-opt max-file=3 \
    "${ports[@]}" \
    -v /var/run/docker.sock:/var/run/docker.sock:ro \
    -v "$NAME-data:/data" \
    -e CADDY_DOCKER_LABEL_PREFIX=tetra \
    -e CADDY_INGRESS_NETWORKS="$NETWORK" \
    "$IMAGE" docker-proxy >/dev/null
}

if ! docker container inspect "$NAME" >/dev/null 2>&1; then
  run_router
elif [[ -n "$RENEW" ]] && log_never_ends; then
  if docker container inspect "$NAME-before" >/dev/null 2>&1; then
    echo "✗ $NAME-before is still there. Remove it first: docker rm $NAME-before" >&2
    exit 1
  fi
  # What it has now, unless something else was asked for.
  if [[ -z "${EDGE_LISTEN:-}" ]]; then
    LISTEN=$(docker container inspect -f '{{range index .HostConfig.PortBindings "80/tcp"}}{{if .HostIp}}{{.HostIp}}:{{end}}{{.HostPort}} {{end}}' "$NAME")
  fi
  if [[ -z "${EDGE_IMAGE:-}" ]]; then IMAGE=$(docker container inspect -f '{{.Config.Image}}' "$NAME"); fi
  docker stop "$NAME" >/dev/null
  docker rename "$NAME" "$NAME-before"
  if ! { run_router && sleep 2 && is_running; }; then
    echo "✗ the new router doesn't run, so the old one is back" >&2
    docker logs --tail 20 "$NAME" >&2 || true
    docker rm --force "$NAME" >/dev/null 2>&1 || true
    docker rename "$NAME-before" "$NAME"
    docker start "$NAME" >/dev/null
    exit 1
  fi
  echo "✓ made $NAME anew. When everything works, remove the old one and its log: docker rm $NAME-before"
else
  join "$NAME"
  docker start "$NAME" >/dev/null
fi
if log_never_ends; then
  echo "! the log of $NAME has no size limit, so Analytics can't count. Run this again with --renew;" >&2
  echo "  apps can't be reached for some seconds then." >&2
fi

sleep 2
if ! is_running; then
  echo "✗ $NAME doesn't stay running:" >&2
  docker logs --tail 20 "$NAME" >&2
  exit 1
fi
echo "✓ $NAME is running"

failed=0
for app in $(docker ps --all --filter label=tetra --format '{{.Names}}'); do
  # One that only carries the addresses of an app has no network.
  if [[ "$(docker container inspect -f '{{.HostConfig.NetworkMode}}' "$app")" == "none" ]]; then continue; fi
  # Each app has a network of its own, and the router joins it. Apps deployed before that are on
  # the shared one until their next deployment.
  own="$(docker container inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$app")_default"
  if [[ -n "$(network_of "$app" "$NETWORK")" ]]; then
    joined() { join "$app"; }
  else
    joined() { join "$NAME" "$own"; }
  fi
  if ! joined; then
    echo "✗ the router and $app couldn't be connected" >&2
    failed=1
    continue
  fi
  state=$(docker container inspect -f '{{.State.Status}} {{.State.Error}}' "$app")
  if [[ "$state" != running* && "$state" == *network* ]]; then
    docker start "$app" >/dev/null && echo "✓ started $app" || { echo "✗ $app doesn't start" >&2; failed=1; }
  fi
done
exit "$failed"
