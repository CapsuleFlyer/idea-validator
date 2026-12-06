## Fine-tuning

**Data.** 276 (idea, evidence, dimension) examples built from the 8,887-card knowledge base, covering all six dimensions (216 train, 24 validation, 36 test), split by idea; the labelled verdict set was excluded. Labels were drafted by a hosted model using the versioned rubrics. 36 test rows were checked by hand by one reviewer, who changed none, so agreement with the hosted drafts is not independent evidence. This is below the 300 examples and 60 checked rows the brief asks for.

**Training.** QLoRA on Llama-3.2-1B-Instruct (4-bit base, rank 16, alpha 32, dropout 0.05, all attention and MLP projections), learning rate 2e-4, 5 epochs, per-device batch 2, AdamW 8-bit, one Tesla T4 (Unsloth). Training loss fell from 2.10 to 0.18; validation loss was lowest at epochs 2 to 3 (0.560, 0.550) and rose to 0.593 at epoch 4, so the final model is somewhat overfit. The adapter was merged and quantised to GGUF Q4_K_M (808 MB, GitHub release).

**Results (36 test rows).** Base model: 0% valid JSON, no MAE. Fine-tuned: valid JSON 100%, MAE 0.92, 69% within one point, no invented evidence ids, 0.49 s per score. The hosted model is shown at MAE 0.0 only because it wrote the draft labels; this is circular and is not presented as accuracy.

**Where it did not help.** Three predictions were off by 3 points (gold 1, predicted 4): one feasibility and two learning rows. In the feasibility case the model ignored the student's 40 available hours and missing skill. The model also cites at least one evidence id in 8 of 36 outputs against 15 of 36 in the gold labels, so it under-cites; the live scorer treats an uncited score as an abstention.

**Limits and next steps.** Small test set (36), single reviewer, labels drafted by the model it is compared with, no best-checkpoint selection, not yet deployed in the cluster. Next: reach 300 examples and 60 checked rows with both members labelling, retrain for 3 epochs, then deploy the model and re-run the 36-idea verdict evaluation.
