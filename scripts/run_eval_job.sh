#!/usr/bin/env bash
set -euo pipefail
NS="${NS:-idea-validator}"
kubectl -n "$NS" delete job eval --ignore-not-found
kubectl apply -f k8s/base/eval-job.yaml
kubectl -n "$NS" wait --for=condition=complete job/eval --timeout=600s || { kubectl -n "$NS" logs job/eval; exit 1; }
kubectl -n "$NS" logs job/eval
