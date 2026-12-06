# Report outline (PDF, <= 10 pages excluding screenshots). Every number must come from a file named here.

| Section | Pages | Content | Source of the numbers |
|---|---|---|---|
| 1. Summary and changes from the given architecture | 0.5 | what you built; what you changed and why (e.g. Learning inside the Feasibility scorer; llama.cpp serves the tuned model) | `docs/STATUS.md` |
| 2. Modules and architecture figure | 1 | figure of M1-M14, who owns what | repo |
| 3. Verdict design | 2 | gates, weights per goal, thresholds, rubrics (anchors + worked examples), **before/after confusion matrix**, one worked example (ideas.md in spec) | `eval/results/tuning.json`, `config/verdict.json`, ADR 0004 |
| 4. Knowledge base | 1.5 | sources, card counts, freshness, retrieval recall@5/MRR keyword vs hybrid | `docs/data-report.md`, `eval/results/retrieval.json`, ADR 0003 |
| 5. Fine-tuning | 1.5 | data (n, hand-checked n), settings table, comparison table, **one case where it did not help** | `docs/finetune-settings.md`, `docs/finetune-comparison.md` |
| 6. AgenticOps | 1 | traces, dashboard, drift, cost per verdict, behaviour tests | agentops summary, test names |
| 7. Platform | 1.5 | pipeline (Actions + Jenkins), k8s design, **how you measured requests/limits** (`kubectl top` under load), rollout/rollback, NetworkPolicy | `k8s/`, screenshots |
| 8. Known limits and next steps | 0.5 | be honest: synthetic fixtures, small labelled set (n=36), noisy test set, offline-vs-real gaps | STATUS |
Do not report a result you did not run. If something was not finished, say so in section 8.
