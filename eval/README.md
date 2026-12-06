# Labelled set and evaluation

1. `python eval/label_tool.py init --who <name>`: each member gets a blind copy of the 36 candidate ideas (`candidates.jsonl`,
   spread over clear GO / clear NO-GO by hours, risk, duplicate / borderline / thin evidence, plus the same idea with two profiles).
   Label ALL of them alone (field `human`), before looking at what the system says.
2. `python eval/label_tool.py merge eval/labels_<a>.jsonl eval/labels_<b>.jsonl`: prints agreement and Cohen's kappa, writes
   `disagreements.json`; discuss, write `resolutions.json`, rerun with `--resolutions`. Output: `labelled_ideas.jsonl`
   (replaces the 3 placeholder rows) with `labelled_by` filled in. Add or drop candidates if you disagree with their design: the set is yours.
3. `python jobs/evaluation/run_eval.py --orchestrator http://localhost:8002 --capture eval/results/captured_inputs.jsonl --out eval/results/before.json`
4. `python jobs/evaluation/tune_verdict.py --cv 5` -> before/after confusion matrices (see ADR 0004). Then `run_eval.py --write-baseline`.
Never use these ideas to train the scoring model (`build_dataset.py` excludes them). Retrieval quality lives in `eval/retrieval/`.
