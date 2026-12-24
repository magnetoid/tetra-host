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
set -euo pipefail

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

if docker container inspect "$NAME" >/dev/null 2>&1; then
  join "$NAME"
  docker start "$NAME" >/dev/null
else
  ports=()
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
fi

sleep 2
if [[ "$(docker container inspect -f '{{.State.Running}} {{.State.Restarting}}' "$NAME")" != "true false" ]]; then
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
