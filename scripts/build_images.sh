#!/usr/bin/env bash
# One image per module, tagged by commit SHA. Usage: REGISTRY=host:port TAG=abc1234 ./scripts/build_images.sh
set -euo pipefail
cd "$(dirname "$0")/.."
: "${TAG:?set TAG to the commit sha}"; REGISTRY="${REGISTRY:-idea-validator}"
for s in gateway orchestrator kb agents scorer verdict critic toolgate agentops scouts; do docker build -f services/$s/Dockerfile -t "$REGISTRY/$s:$TAG" .; done
docker build -f services/ui/Dockerfile -t "$REGISTRY/ui:$TAG" .
docker build -f jobs/evaluation/Dockerfile -t "$REGISTRY/eval:$TAG" .
