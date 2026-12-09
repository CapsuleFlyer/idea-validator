# Runbook

## First thing to do on the cluster
1. `make kind-up`, then install Calico (command in `k8s/kind-config.yaml`). kind's default network does not enforce NetworkPolicy.
2. `make images`, load images into kind (`kind load docker-image ...`) or push to a local registry (`REGISTRY` in the Jenkinsfile).
3. `kubectl apply -f k8s/base/namespace.yaml`, create the secret (never commit it):
   `kubectl -n idea-validator create secret generic idv-secrets --from-literal=JWT_SECRET=... --from-literal=LLM_API_KEY=...`
4. `make deploy`, then `make status`. Pods not Ready? `kubectl -n idea-validator describe pod <name>` and `kubectl logs deploy/<name> -n idea-validator`.

## Demonstrations the report needs (screenshots)
- Rollout and rollback: `kubectl -n idea-validator set image deploy/gateway gateway=idea-validator/gateway:BAD`, `rollout status`, then `make undo`.
- NetworkPolicy test (Guide 9.3): from a non-toolgate pod `kubectl exec ... -- python -c "import urllib.request as u; u.urlopen('https://example.com', timeout=5)"` must FAIL; from the toolgate pod it must work.
- Replay a run: `python -m agentops.replay <run_id> --api http://localhost:<port>`.
- Resource measurement: `kubectl top pods -n idea-validator` under load, then update `RES` in the manifests and write down how you measured.

## Data
`make seed-cards` regenerates the synthetic seed. Real data: `kubectl create job --from=cronjob/scout-hn scout-now -n idea-validator`.


## Using a hosted model (optional)
The default is fully offline: `SCORER_PROVIDER=stub` and `IDEATION_PROVIDER=rules`. To use a model for the M8 ideator/skeptic and/or the scorer:
- Compose: set `LLM_API_KEY`, `IDEATION_PROVIDER=hosted` and/or `SCORER_PROVIDER=hosted` in `.env` (optionally `HOSTED_URL`, `HOSTED_MODEL`: any OpenAI-compatible endpoint). `docker compose up --build`.
- Kubernetes: put the key in the `idv-secrets` Secret, set `IDEATION_PROVIDER` / `SCORER_PROVIDER` in `k8s/base/configmap.yaml`, and apply `k8s/optional-scorer-egress.yaml` (ADR 0005), otherwise the NetworkPolicy blocks the call.
- With no key the ideator falls back to the rules. If the model call fails or returns something unusable, the response says `engine: rules (fallback: ...)` and the run continues.
