# 0001 Verdict comes from deterministic code, not a model
Status: Accepted (required by the description, section 5)
Context: LLM judges drift unless rubrics are locked and evidence is required.
Options: (1) LLM outputs the verdict, (2) LLM scores and code decides, (3) rules only.
Decision: (2). Models produce evidence-backed 0-5 scores; `services/verdict` applies gates, weights, thresholds and sensitivity.
Why: same input gives same output; every gate and threshold edge is unit-tested.
Cost: the quality of the scores still limits the verdict; we measure that with the labelled set.
AI use: Drafted by AI; TODO(team): replace with your own numbers after tuning (before/after confusion matrices).
