#!/usr/bin/env bash
set -euo pipefail
: "${TAG:?}"; : "${REGISTRY:?}"
for s in gateway orchestrator kb agents scorer verdict critic toolgate agentops scouts ui eval; do docker push "$REGISTRY/$s:$TAG"; done
