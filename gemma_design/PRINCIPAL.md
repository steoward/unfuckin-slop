# Gemma Design v5 – whole-page retrieval experiment

This optional query head applies only to automatic principal selection in compose.
The base, LoRA, document projection, indexes, component retrieval and explicit
blueprint path stay unchanged. For the current local installation the file is
in the configured adapter directory as principal_head.npz. Its SHA-256 is
ba424d4bfd9e3a055a6df7982001460c1236def3a0edf8ad31843e0dd8ac343a.
Remove that optional file to use the previous projection. The manifest records
the configured head digest. A digest alone is not evidence of a good match.

Training used 48 Arabic and English briefs for 12 references. The keys are
48 frozen 768-dimensional query embeddings. The values are 48 learned
768-dimensional ridge coefficients targeting centered catalog prototypes.
A similarity gate reduces the correction for distant queries. No base-model
weights were retrained. The mobile filter was fixed in both benchmark arms.

| Exact first reference | Before | After |
| --- | ---: | ---: |
| Initial development | 6/16 | 15/16 |
| Additional development | 11/16 | 15/16 |
| Final unseen wording | 10/16 | 16/16 |

The second set originally named holdout informed the expanded training set.
Only the last set was reserved for final evaluation. Its reference identities
also occur in training. Labels are manually chosen visual analogues, not user
ratings. The two misses and all other predictions are in principal_results.json.
This does not measure pixel fidelity or establish universal retrieval accuracy.

For reproduction use the v5 Python environment with UNFSLOP_MODEL,
UNFSLOP_ADAPTER, UNFSLOP_LIBRARY_DATA and UNFSLOP_INDEX_ROOT set to the
configured local paths. Run python train_principal.py NEW_DIRECTORY/candidate.npz
with an existing parent and a fresh filename. Compare the resulting JSON report
before installing. The current report used cached embeddings from separate
batches. Floating point differences between hardware and batch sizes are possible.

The design contract currently detects three signature patterns in written
specifications. Chromium inspects transformed cards, tilted images and
oversized translucent text. These heuristics cannot verify arbitrary canvas
implementations or the aesthetic quality of a page. Review both screenshots.
