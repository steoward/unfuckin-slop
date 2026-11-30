# Unfuckin-Slop

Build with original UI selected by EmbeddingGemma 2. A build requires the trained checkpoint, its catalog snapshot, and the matching local source files.

## Install

Install Rust, Python 3.12 or 3.13, and a PyTorch build for your device. From this checkout run:

```sh
python -m pip install -r requirements.txt
cargo run --locked --release --bin unfslop -- install --agent codex --user
```

Use the installed binary in the skill's `bin/` directory. Set `UNFSLOP_PYTHON` if dependencies are in a virtual environment and `UNFSLOP_SOURCE_ROOT` if the original source is stored separately. The runtime downloads the pinned Google model. `UNFSLOP_MODEL` can point to a matching local copy.

## Build

```sh
unfslop plan "Image FAQ accordion" --scope component --checkpoint CHECKPOINT --export-dir NEW_PACKET
unfslop verify NEW_PACKET/manifest.json receipt.json PROJECT
```

`CHECKPOINT` is a full training step directory with `coverage.json` and the LoRA weights. Set `UNFSLOP_CHECKPOINT` to omit the flag. The default scope is a whole page. It requires a trained page entrypoint and trained source for each declared region. Use `--section NAME=QUERY` for a trained component in an existing extension slot.

Open the exported manifest. Proceed only when the command succeeds, `build_allowed` is true, and the selected UI covers the brief. Copy the original files and connect them through their existing interfaces. Requested colors can use `--palette 'ID:--token=#3478f6'` for supported CSS tokens. Keep any overlay separate from the originals.

A receipt maps each manifest file to its location in your project. For example:

```json
{"records":[{"reference_id":"ID","files":[{"source":"source/Card.tsx","path":"src/Card.tsx"}]}]}
```

Include every required source, asset, and palette file. Verify their bytes, then render and test the original UI in a browser.

`unfslop plan "brief" --preview` explores the catalog. A blocked build needs the missing trained material before visual implementation can start.

## Maintain the library

Import sources you have rights to reuse with `prepare_catalog.py --source-manifest … --source-root …`. Train with `train_gemma2.py --train-source --output CHECKPOINTS`. Both commands have `--help`. See the [catalog guide](skills/unfuckin-slop/cards/imp.inspiration.md) for the workflow and [handoff](HANDOFF.md) for coverage and tests. The [public LoRA preview](https://github.com/steoward/unfuckin-slop/releases/tag/embeddinggemma2-preview.1) contains inference weights. Keep the training corpus and full checkpoint private.

[License](LICENSE) · [Credits](NOTICE.md)
