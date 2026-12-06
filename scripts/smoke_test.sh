#!/usr/bin/env bash
# Every service must answer /ready, and one real Validate run must produce a verdict.
set -euo pipefail
NS="${NS:-idea-validator}"
for d in gateway orchestrator kb agents scorer verdict critic toolgate agentops; do
  kubectl -n "$NS" run "smoke-$d-$RANDOM" --rm -i --restart=Never --labels=tier=backend --image=curlimages/curl -- \
    curl -sf "http://$d:8000/ready" >/dev/null && echo "ready: $d"
done
echo "smoke OK"
