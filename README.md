# Unfuckin-Slop

Search a private library of UI prompts, components, screenshots and motion references using **EmbeddingGemma 2**. The CLI retrieves by text or screenshot, identifies matching moments in local videos, and exports selected original material with provenance. A build plan is anchored to one page reference rather than a generic landing-page template. The coding agent still has to integrate or reconstruct the reference and verify the rendered result. This is a work in progress, not a guarantee of source-level visual quality. See [development handoff](HANDOFF.md) for current evidence, limitations and next steps.

## Set up a private library

Install Python 3.12 or 3.13, Rust and FFmpeg. Install matching PyTorch and Torchvision builds for your device, then run:

```sh
python -m pip install -r requirements.txt
python prepare_catalog.py --prompts PATH_TO_PROMPTS --output design_showcases
python semantic_index.py rebuild
python semantic_index.py rebuild-components
cargo run --locked --release --bin unfslop -- install --agent codex
```

The importer reads `motionsites-free-prompts.txt`, `skiper-ui-free-prompts.txt` and `21st-dev-free-prompts.txt`. To preserve existing IDs and add existing Pixlpin metadata, pass `--archive PATH_TO_PRIVATE_CATALOG`. For media, pass `--media-manifest PATH_TO_JSONL --media-root PATH_TO_ASSETS`. Media rows may attach an asset to an existing ID or add a CollectUI/Pixlpin reference using an authorized asset. Each line contains `id`, `path` relative to the media root, and `rights`. For a new record, also include `title`, `source_url`, `description` and optionally `category` and `type`. The importer records local assets separately from remote video references. A media row may include an inline `annotation` report from Gemini or another reviewer. Use `catalog_id`, `asset_sha256`, `provider`, `model_display_name` and an `annotation` object with `summary`, `composition`, `palette`, `observed_motion` and optional timestamped `moments`. The importer checks the asset hash and video duration. The library indexes the visual description and returns the model provenance with matching moments. Keep prompt payloads and media private and follow the original sources' terms.

Pass `--archive-prompts` to preserve the three original dumps as private catalog files. Each prompt record carries the archive filename, byte range and checksum. A full record export writes those verified bytes to `archive/original-entry.txt` alongside the normalized `payload.txt`. If the dump contains named Skiper source files, the export preserves their code bytes as stored in the dump. Set `UNFSLOP_PROMPT_ROOT` when these archived files live outside the catalog's `prompts` directory.

A media manifest can preserve a `drive_id` from the original inventory so the library evidence and packet identify the Drive copy. Use `visual_review` for supplementary observations. It follows the `annotation` format and records an `inspection_method`, such as sampled frames. Reviews travel with the media evidence and leave search index fingerprints unchanged.

Set `UNFSLOP_LIBRARY_DATA` to the absolute catalog directory when running the installed CLI, and `UNFSLOP_MEDIA_ROOT` if media is stored separately. Set `UNFSLOP_INDEX_ROOT` to use a separate compatible index directory, or leave it unset to read and write indexes in the catalog directory. Set `UNFSLOP_PYTHON` to the Python executable with the installed dependencies. The runtime loads the pinned official Google checkpoint on demand. `UNFSLOP_MODEL` can point to a local copy. The index stores a fingerprint of its model adapter and catalog, and reports when changes require a rebuild.

Rebuild both indexes after upgrading the runtime. The version 2 index includes embeddings of the full stored prompt or code in 384-token chunks, as well as catalog descriptions and visual windows. Queries can match details beyond the title or summary. Local model weights, adapter weights and source payloads are fingerprinted; changed data requires rebuilding rather than silently serving a mismatched index.

For a large media collection, pass `--visual-cache PATH_TO_PRIVATE_CACHE` to `semantic_index.py rebuild`. A rerun with the same checkpoint and cache can reuse completed assets by content hash.

For a staged rebuild, use `--text-cache PATH_TO_PRIVATE_CACHE` to save resumable, content-addressed text shards. Point the subsequent multimodal rebuild at that same text cache and the full media catalog. `--text-only` produces a text index. The multimodal rebuild reports missing or corrupt local assets and preserves the previous index if any fail. Keep cache and delivery directories private.

## Use

```sh
unfslop plan "Industrial product site, photographic hero and interactive process walkthrough"
unfslop library "motion-led product carousel"
unfslop library "strong typographic hierarchy" --reference screenshot.png
unfslop library "drag stacked cards" --pool components --full
unfslop library "drag stacked cards" --pool components --limit 1 --export-dir NEW_PRIVATE_DIRECTORY
unfslop library --record 3d-character-studio --record skiper-skiper48
unfslop extract --checkpoint PATH_TO_CHECKPOINT
unfslop extract --checkpoint PATH_TO_CHECKPOINT --record FIRST_ID --record SECOND_ID --export-dir NEW_PRIVATE_DIRECTORY
unfslop context "audit a modal for keyboard and focus behavior"
unfslop lint src/
```

`library` supports paging and filters on provider, pool and category. Add `--full` to receive original stored payloads and named source files directly. `plan` selects one principal blueprint, preserves its composition and includes complete selected records. Supplementary sections are explicit (`--section NAME=QUERY`); `plan --full` expands alternatives. Exact IDs open the catalog without loading the model. Search reports `gemma2_text`, `gemma2_multimodal`, or lexical fallback; hybrid-relative ranking scores are not raw cosine or confidence. Screenshot retrieval ranks indexed visual evidence directly. A match with local video evidence includes the original path, the strongest matching window and a generated contact sheet when full material is requested. Search treats every local video as consecutive eight-sample windows at one frame per second.

`plan` exports selected material by default into a new directory under `UNFSLOP_DELIVERY_ROOT` (defaults to `.deliveries` inside the private catalog). The manifest records source, query/backend, scores, file hashes, dependencies and missing evidence. `--export-dir` chooses a new destination explicitly; `plan --no-export` inspects without writing. `library --export-dir` exports full matching records. Export does not execute code, install packages, authorize reuse or establish rendering fidelity. Keep the resulting packet out of public repositories.

`extract` lists the records documented by an adapter checkpoint. Export multiple exact IDs with `--record` or use `--all` to export every documented ID in one packet. The command checks the checkpoint's catalog fingerprints, exports unchanged archived text and documented media, and rejects unknown IDs, source drift and missing trained media. `--require-source` requires a checkpoint-bound implementation bundle for every selected ID. The packet labels source code, specifications, registry instructions, metadata and media by what is actually available. For an older checkpoint, point `UNFSLOP_LIBRARY_DATA` at its original catalog and pass the original `--legacy-batch-size`, `--legacy-limit` and `--legacy-text-only` settings when applicable. Legacy verification matches the corpus signature. It cannot attest an external bundle that was absent from that signature or recover IDs from a checkpoint with no coverage list.

To adapt an extracted item's colors, pass `--palette 'RECORD_ID:--accent=#3478f6'` for a color token declared globally in its original CSS. Repeat the flag for additional colors or records. Include the exported `adaptation/palette.css` in the project and put the matching `data-unfslop="RECORD_ID"` attribute around the component. The overlay changes inherited custom properties. Check rendered colors for hardcoded values and local token declarations. The original files remain byte-identical in the export.

Every entry reports its delivery tier: `source_bundle`, `source_snapshot`, `build_specification`, `registry_pointer`, `visual_reference` or `description_only`. A full entry provides `delivery.payload`, SHA-256 of the stored payload, and any named `delivery.files`. `inspection` verifies the local visual asset against its recorded SHA-256 and supplies a still or contact sheet. Set `UNFSLOP_REFERENCE_CACHE` to choose the private preview cache directory. These checks establish faithful delivery of the stored material, not that the result is a complete licensed build or visually identical to a source site. EmbeddingGemma 2 ranks records; original material remains external to its weights.

To add original implementation files that you are authorized to store and reuse, supply `prepare_catalog.py --source-manifest PATH --source-root DIRECTORY` along with the usual importer arguments. Each JSONL entry identifies an existing record by `id` and exact `source_url`, declares `revision`, `license`, `rights`, optional `dependencies` and a list of `files`. A file has a root-relative `path`, intended project-relative `target`, `kind` (`text` or `asset`) and optional expected `sha256`. Set `build_input: false` on a bundled file such as an unrelated test or document when its receipt mapping is optional. The importer hashes every file and records provenance. Set `UNFSLOP_SOURCE_ROOT` at runtime to locate those private files; full retrieval verifies all hashes before returning source text and asset paths. The source manifest is a declaration of rights, not independent legal verification. Do not scrape or redistribute restricted source material.

A whole-page bundle can also declare `composition`. Its `entrypoint` identifies a bundled source target. `regions` are ordered and each has an `id`, DOM `selector`, and bundled `files`. `viewports` have an `id`, `width` and `height`. Every viewport and region is exercised by `states`, each with an `id`, `viewport`, `regions`, `action`, `expected` behavior and an `evidence` target for a bundled comparison image or recording. Optional `extension_slots` name regions designed to accept supplementary sections. A flexible plan prefers a verified page bundle within its ranked shortlist when the declared slots fit. A pinned plan keeps the chosen reference.

For a page built from an exported bundle, record `reference_id` and an array of `files`. Each file records the original bundle `source` target, its actual project-relative `path`, `sha256`, and a `change` description when adapted. Set the receipt's `mode` independently of the plan's selection mode. Use `reproduction` to require byte equality for every mapped input. The default `adaptation` mode reports whether any mapped inputs changed. Run `python delivery_packet.py EXPORT/manifest.json RECEIPT.json PROJECT_ROOT` to verify the selected blueprint, exported source bytes and receipt mappings. The entrypoint and declared region inputs always require mappings. Other bundled source files require mappings by default and can be marked `build_input: false`. Comparison images are optional outside the declared region inputs unless marked `build_input: true`. The receipt reports any supplementary sections that need separate verification. Use the page's viewport states to check the rendered composition and interactions in a browser.

## EmbeddingGemma 2 adapter preview

The default runtime downloads the [pinned Google base model](https://huggingface.co/google/embeddinggemma-2/tree/f9972ac22e696a105c482202646979e33e4b5a1e). The [GitHub preview release](https://github.com/steoward/unfuckin-slop/releases/tag/embeddinggemma2-preview.1) offers an optional LoRA adapter trained on eight text examples from two source-backed components. Its effect on held-out retrieval is unverified.

Unzip the adapter, set `UNFSLOP_ADAPTER` to the directory containing `adapter_config.json`, and rebuild both indexes. The download is an inference adapter. The `extract` command requires a full local checkpoint and its matching catalog and source files.

## Fine-tune

```sh
python train_gemma2.py --output PATH_TO_CHECKPOINTS --batch-size 4
```

The trainer uses contrastive LoRA with imported text records and available local visual assets. It tokenizes long source payloads into chunks and samples videos across their timeline. New runs save a private catalog snapshot alongside the checkpoints. Coverage identifies processed records, negative metadata inputs and media windows; hashes bind the snapshot and adapter files to the checkpoint. Keep the private media and original source directories with the snapshot, and use `UNFSLOP_MEDIA_ROOT` and `UNFSLOP_SOURCE_ROOT` to relocate them. A record's coverage and archived payload do not establish how many of its chunks were processed in an early-stopped run. Use `--resume PATH_TO_STEP` to resume a matching corpus/configuration. Point `UNFSLOP_ADAPTER` at the chosen checkpoint and rebuild both indexes before evaluating. A GPU is recommended for the full corpus. The current smoke runs prove checkpoint mechanics, not a gain over the base model. Before a full training run, make disjoint training and evaluation inputs and compare the adapter against the base model on held-out queries and visual references. See [Google's EmbeddingGemma 2 fine-tuning guide](https://gemma.ai/models/embeddinggemma/fine-tuning-multimodal/).

Add `--train-source` to require a verified original implementation bundle for every selected record and include its original build-source text in training. The checkpoint records each processed source chunk's record ID, file hash, chunk position and source path. Use a source-backed catalog to prepare an adapter intended to deliver every trained implementation by exact ID.

Project code is [MIT licensed](LICENSE). See [credits and third-party material](NOTICE.md).
