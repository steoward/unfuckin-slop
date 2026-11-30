# Development handoff

## EmbeddingGemma 2 preview

- Retrieval uses a pinned Google EmbeddingGemma 2 checkpoint. The index covers metadata, long prompt or code chunks, and visual windows from local media. Rebuild the indexes when switching model or adapter.
- Exact extraction verifies the selected checkpoint coverage, catalog and original files before export. A scoped CSS overlay can recolor supported source tokens while preserving the exported source bytes.
- The experimental LoRA adapter completed one text-only pass over eight examples from two source-backed records. It demonstrates training and extraction mechanics. A retrieval gain over the base model has yet to be established.
- Original training archives, source catalogs, private media, indexes and full training checkpoints are managed separately. The optional public adapter package contains inference weights and configuration.

## Verification status

The private benchmark, using 979 showcase candidates, put the correct result first in six of ten independently authored briefs with base metadata retrieval. Adding payload chunks increased recall at five from seven to eight of ten. The visual pilot ranked the correct reference first for two of three screenshot queries across 123 indexed assets. See [retrieval evaluation](eval/README.md) for methods and coverage.

The source packet and build receipt verified 212 inputs from a pinned Chronicle Users checkout. Its initial screen matched the publisher capture in one desktop and one mobile viewport, and direct interaction checks covered the sidebar and filter persistence. The result applies to the tested page and states. [Chronicle source revision](https://github.com/shadcnstore/shadcn-dashboard-landing-template/tree/148234476980e909d85cd857f4e25ad3407c01bc)

Exact source coverage remains incomplete. Where an archived record only contains a specification or registry instruction, the tool exports that material and reports the missing implementation. Broader source coverage, full-pool visual evaluation and independent page reproduction benchmarks remain open.

## Verify from a checkout

```sh
python -m unittest discover -s eval -p 'test_*.py'
cargo test --locked
cargo run --locked --bin unfslop -- install --dir PATH_TO_TEMP_SKILL
python eval/verify_design_packet.py PATH_TO_TEMP_SKILL/bin/unfslop
```

On Windows use `unfslop.exe`. Use a private destination for indexes and deliveries. See [setup and usage](README.md) for runtime variables.
