# Retrieval evaluation

Run against the configured private catalog. `tests/verify_dataset.py` checks
record IDs, media paths and vector shapes. `uv run --locked embeddinggemma check` exercises the official model and
optionally accepts `--reference SCREENSHOT`.

`eval/evaluate.py` compares lexical, metadata, payload-chunk and hybrid ranking
over the full configured pool. `hybrid-text` combines lexical and semantic text
scores while `current` uses the production ranker and adds visual evidence when
available. Metadata, payload and text hybrid use text input for every brief.
`current` and `visual` can use the paired text and screenshot for image cases.
`lexical-payload` exercises the whole-page fallback, which combines metadata and
payload keyword ranks when an embedding index is unavailable.
Use `--pool components` for a component benchmark
and `--benchmark` for a private query file. The report includes the catalog and
model fingerprints, benchmark and training coverage hashes, indexed and catalog
coverage counts, the query input and relevant and total returned candidates,
P@1, R@5,
MRR, MRR@10 and nDCG@5. Benchmark labels are canonical catalog IDs.

For a held-out comparison, give each case an `id`, `query`, `split` (`dev`
or `test`), `relevant` catalog IDs and a `family` of IDs including near
duplicates. Write each brief independently of the source's wording and keep
each family in one split. Pass `--held-out --training-coverage PATH` and use
the same file for the base and adapter runs. The adapter's own checkpoint
coverage is also checked. The evaluator rejects declared overlap with training
or between splits. The holdout depends on the coverage and families supplied.

Run both checkpoints against identical catalog snapshots. Use `--systems
metadata lexical --encode-metadata` to compare metadata while payload or media
indexing is in progress. For image queries, add a `reference` path relative
to the benchmark file and include `--systems visual`. Held-out runs reject
screenshot files with the same hash as a catalog asset, exact RGB matches to
available catalog stills, and identical screenshots shared across development
and test. Reports show how many distinct catalog stills were checked. Use
independent publisher captures and review for near duplicates and reused video
frames when creating the benchmark.

## Held-out results as of 2026-11-28

The test used five held-out briefs and all 979 showcase candidates. Three
development briefs were scored separately. The split check excluded two
documented adapter-training reference IDs from the labeled holdout families.
All three rows used the same test briefs and candidate pool.

| Retrieval method | P@1 | R@5 | MRR |
| --- | ---: | ---: | ---: |
| Lexical search after the stop-word and token-match fix | 0.60 | 0.60 | 0.6072 |
| Base EmbeddingGemma 2, metadata only | 0.40 | 0.60 | 0.5352 |
| Existing LoRA smoke adapter, metadata only | 0.40 | 0.60 | 0.5352 |

The lexical run found the labeled reference first on three briefs. Both
metadata runs found it first on two. Each method missed the labeled reference
in the first five on two briefs. The metadata runs missed architecture and
record pressing. The lexical run missed record pressing and the film library.
The adapter produced no ranking gain on this test. Five briefs give an early
comparison with wide uncertainty.

The publisher-supplied accordion export was checked against the original file
hash. The regression suite also verifies build receipts against fixture page
bundles. Delivery coverage depends on which records include authorized source
files.

## Independent follow-up

A separate benchmark used five development and ten held-out briefs over the
same pool of 979 showcase candidates. The text-only index includes all 979
metadata rows and 4,707 chunks covering all 328 records with a text payload.

| Retrieval method | P@1 | R@5 | MRR |
| --- | ---: | ---: | ---: |
| Lexical metadata | 0.10 | 0.10 | 0.1314 |
| Lexical metadata and payload fusion | 0.20 | 0.40 | 0.3125 |
| Base EmbeddingGemma 2, metadata only | 0.60 | 0.70 | 0.6645 |
| Base EmbeddingGemma 2, metadata and chunks | 0.50 | 0.80 | 0.6585 |
| Hybrid text | 0.40 | 0.70 | 0.5263 |

The visual pilot ranked the labeled reference first on two of three screenshot
queries. It indexed 123 of 398 declared media assets across 83 records and 298
windows. Full-pool visual measurements are still pending. Benchmark queries,
per-query results and rebuild logs are under the development worktree's
ignored `.slop-cache` directory.

The installed CLI test checks that a build plan without a checkpoint exits
with a blocker. It also exercises browsing, source records, and preview plans
with a fixture catalog. The unit tests inject a deterministic encoder to check
strict source selection without a Hugging Face download.
