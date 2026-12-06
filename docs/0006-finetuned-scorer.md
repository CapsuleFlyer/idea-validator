# Use a fine-tuned 1B model as the primary scorer, with hosted fallback

Status: Accepted
Context: The hosted free tier ran out of quota mid-evaluation (179 of 216 scores abstained), so we could not rely on it as the only scorer. The base 1B model produced no valid JSON.
Options: (1) hosted only, (2) base 1B model, (3) LoRA fine-tuned 1B with hosted fallback
Decision: Option 3, chain: fine-tuned -> schema check -> retry once -> hosted fallback (logged) -> abstain.
Why: Valid JSON went from 0% to 100%, MAE reached 0.92 and 69% within one point on 36 hand-checked rows, at 0.49 s per score on CPU and no per-call cost.
Cost: Weakest on learning and feasibility; cites evidence ids in only 8 of 36 outputs; 808 MB model to host outside git; n is small and labels were drafted by the hosted model.
AI use: Training notebook and analysis drafted with AI; settings and numbers read from the run's own files and checked by us.
