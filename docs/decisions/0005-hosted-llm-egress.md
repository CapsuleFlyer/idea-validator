# 0005 How the hosted-model fallback reaches the internet
Status: OPEN, decide before the demo
Context: `k8s/base/networkpolicy.yaml` lets only `toolgate` reach the internet (ADR 0002). The scorer's fallback (and the critic/agents
if they use a hosted model) call `https://api.groq.com` directly from their own pods, which that policy blocks.
Options: (1) add a narrow egress rule for the pods that call the hosted model (port 443 to the provider only), (2) route model calls
through a small proxy inside `toolgate` (one exit, one place to log cost and sanitise), (3) run without a hosted fallback in-cluster
and keep the fine-tuned model as the only model.
Note: the agents pods now also call the hosted model when `IDEATION_PROVIDER=hosted` (M8 ideator and skeptic), so `k8s/optional-scorer-egress.yaml` selects both `scorer` and `agents` pods. Every other pod stays blocked.
Decision: TODO(team). Our suggestion: (1) (ready to apply: `k8s/optional-scorer-egress.yaml`) with a rule per pod label, documented as the single exception to ADR 0002, because (2)
means building and testing a new proxy path, and (3) removes the fallback behaviour the spec asks you to demonstrate.
Why: TODO. Whatever you pick, the NetworkPolicy screenshot must still show a normal pod (e.g. gateway) failing to reach the internet.
Cost: (1) widens the egress surface to the model provider; (2) adds latency and a new failure point.
AI use: Found by AI while reading the manifests; the choice is yours.
