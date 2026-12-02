# 0003 Hybrid search (BM25 + vectors, rank fusion) for the knowledge base
Status: Proposed (TODO(team): measure before accepting)
Context: Vector search alone tends to miss exact product names.
Options: (1) vector only, (2) keyword only, (3) hybrid with fusion and light rerank.
Decision: (3) is implemented in services/kb. It is NOT yet justified by numbers.
Why: TODO: report recall@5 for each option on your 20 hand-written queries (port the harness from reference/rahbar/eval).
Cost: one more service to run (Chroma) and an embedding model.
AI use: Drafted by AI; numbers still to be measured by us.
