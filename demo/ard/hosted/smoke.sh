#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Container smoke of the hosted seller image (DESIGN.md 7b; CI job hosted-image in .github/workflows/fast.yml): seed one seller
# inside the image into a throwaway volume (witness off, no network beyond the build's), serve it, and check what Cloud Run would
# serve. No registry, no credentials, no deploy. Usage: smoke.sh <image> <commit the image was built from>
set -euo pipefail
IMAGE=$1 SHA=$2 SELLER=kestrel PORT=${SMOKE_PORT:-18080}
NAME=ard-hosted-smoke-$$ VOL=ard-hosted-smoke-vol-$$
cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; docker volume rm "$VOL" >/dev/null 2>&1 || true; }
trap cleanup EXIT
fail() { echo "SMOKE FAILED: $*" >&2; docker logs "$NAME" 2>&1 | tail -20 >&2 || true; exit 1; }

docker volume create "$VOL" >/dev/null
docker run --rm --user 0 --entrypoint chown -v "$VOL":/bucket "$IMAGE" 10001 /bucket
echo "seed $SELLER in the image ..."
docker run --rm -v "$VOL":/bucket -e ARD_HOSTED_STORE_DIR=/bucket -e ARD_WITNESS=off "$IMAGE" seed "$SELLER"
docker run -d --name "$NAME" -p "$PORT":8080 -v "$VOL":/bucket -e ARD_HOSTED_STORE_DIR=/bucket \
  -e ARD_HOSTED_ORIGIN="http://127.0.0.1:$PORT" "$IMAGE" serve "$SELLER" >/dev/null
for _ in $(seq 1 60); do curl -fsS -m 3 "http://127.0.0.1:$PORT/healthz" >/dev/null 2>&1 && break; sleep 1; done
[ "$(curl -fsS -m 5 "http://127.0.0.1:$PORT/healthz")" = ok ] || fail "/healthz did not answer ok"
build=$(curl -fsS -m 5 "http://127.0.0.1:$PORT/build.json")
case "$build" in *"evidencebook-skills: $SHA"*) ;; *) fail "/build.json does not name commit $SHA: $build" ;; esac
case "$build" in *"capsulectl: v"*) ;; *) fail "/build.json names no capsulectl version: $build" ;; esac
case "$build" in *"capsule-engine: go/v"*) ;; *) fail "/build.json names no capsule-engine version: $build" ;; esac
curl -fsS -m 5 "http://127.0.0.1:$PORT/.well-known/ard.json" | grep -q '"entries"' || fail "the public ard.json is not served"
code=$(curl -sS -m 5 -o /dev/null -w '%{http_code}' -X POST "http://127.0.0.1:$PORT/mcp" -H 'content-type: application/json' -d '{}')
[ "$code" = 401 ] || fail "an unsigned MCP request got $code, not 401"
uid=$(docker exec "$NAME" id -u)
[ "$uid" != 0 ] || fail "the process runs as root"
echo "SMOKE OK: $IMAGE ($(docker image inspect --format '{{.Architecture}}' "$IMAGE")): healthz ok, build.json names $SHA, ard.json served, unsigned MCP 401, uid $uid"
