# 0002 One controlled exit to the internet (toolgate)
Status: Accepted
Context: Fetched pages can contain instructions aimed at models, and scouts must respect terms, robots.txt and rate limits.
Options: (1) each scout fetches directly, (2) one tool layer + NetworkPolicy.
Decision: (2). Only `toolgate` is allowed egress (k8s/base/networkpolicy.yaml); it sanitises everything it returns.
Why: one place to enforce allow-list, limits and sanitising; a bypass is blocked by the network, not by convention.
Cost: one more service on the request path; per-domain queueing adds latency.
AI use: Drafted by AI; TODO(team): add the NetworkPolicy test result from your cluster.
