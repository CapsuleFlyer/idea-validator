#!/usr/bin/env bash
# Point each Deployment at the new tag and wait for the rollout; on failure roll back and fail the pipeline.
set -euo pipefail
: "${TAG:?}"; : "${REGISTRY:?}"; NS="${NS:-idea-validator}"
kubectl apply -k k8s/overlays/dev
for d in gateway orchestrator kb agents scorer verdict critic toolgate agentops ui; do
  kubectl -n "$NS" set image "deploy/$d" "$d=$REGISTRY/$d:$TAG"
done
for d in gateway orchestrator kb agents scorer verdict critic toolgate agentops ui; do
  if ! kubectl -n "$NS" rollout status "deploy/$d" --timeout=180s; then
    echo "rollout of $d failed; rolling back"; kubectl -n "$NS" rollout undo "deploy/$d"; exit 1
  fi
done
