#!/usr/bin/env bash
# Run the router that sends visitors to the apps: caddy-docker-proxy, which reads its routes from
# the labels of containers (prefix "tetra").
#
# Safe to run again, and the way to repair it: after a restart of Docker the router can be stopped,
# and its network can be gone or be another one of the same name. A router that remembers the old
# network refuses to start until it is taken off it.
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

if docker container inspect "$NAME" >/dev/null 2>&1; then
  now=$(docker network inspect -f '{{.Id}}' "$NETWORK")
  had=$(docker container inspect -f "{{with index .NetworkSettings.Networks \"$NETWORK\"}}{{.NetworkID}}{{end}}" "$NAME")
  if [[ "$had" != "$now" ]]; then
    if [[ -n "$had" ]]; then docker network disconnect -f "$NETWORK" "$NAME" 2>/dev/null || true; fi
    docker network connect "$NETWORK" "$NAME"
    echo "✓ connected $NAME to $NETWORK"
  fi
  docker start "$NAME" >/dev/null
else
  ports=()
  for address in $LISTEN; do ports+=(-p "$address:80"); done
  docker run -d \
    --name "$NAME" \
    --restart unless-stopped \
    --network "$NETWORK" \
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
