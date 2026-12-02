#!/usr/bin/env bash
# Run every service's tests. Each service is tested alone (own rootdir) with the shared lib and
# the other services on PYTHONPATH, which only the end-to-end tests need.
set -euo pipefail
cd "$(dirname "$0")/.."
ALL="$PWD/libs/common"
for s in verdict scorer kb toolgate critic agentops agents scouts orchestrator gateway; do ALL="$ALL:$PWD/services/$s"; done
status=0
(cd libs/common && python -m pytest -q) || status=1
for s in verdict scorer kb toolgate critic agentops agents scouts orchestrator gateway; do
  echo "== $s"
  (cd services/$s && PYTHONPATH="$ALL:$PWD/tests" python -m pytest -q) || status=1
done
echo "== jobs"
PYTHONPATH="$ALL" python -m pytest -q jobs/tests || status=1
exit $status
