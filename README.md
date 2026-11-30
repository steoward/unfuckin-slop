# Unfuckin-Slop

Build with original UI selected by EmbeddingGemma 2. A build requires the trained checkpoint, its catalog snapshot, and the matching local source files.

## Install and connect your library

Install Rust, Python 3.12 or 3.13, and a PyTorch build for your device. Run the following from this checkout.

```sh
python -m pip install -r requirements.txt
cargo run --locked --release --bin unfslop -- install --agent codex --user
```

For an existing install, rerun the install command with `--force`. If `unfslop` is outside `PATH`, run `~/.agents/skills/unfuckin-slop/bin/unfslop` directly. On Windows use `& "$env:USERPROFILE\.agents\skills\unfuckin-slop\bin\unfslop.exe"` in PowerShell.

Copy the private bundle from a machine or owner you are authorized to access. Keep the layout below.

```text
BUNDLE/
  catalog/{showcases_meta.json,components_meta.json}
  checkpoints/training-archive/catalog.json
  checkpoints/step-N/{coverage.json,adapter_config.json,adapter_model.safetensors}
  sources/
```

The archive must come from the same training run as the selected checkpoint. Keep the original source files at their archived relative paths. If records reference archived prompts, also copy `catalog/prompts/` or set `UNFSLOP_PROMPT_ROOT`. The [public LoRA preview](https://github.com/steoward/unfuckin-slop/releases/tag/embeddinggemma2-preview.1) contains inference weights only. Keep the full checkpoint, archive, catalog, and sources private.

Run setup once for this OS user. Supply the path to the Python executable that has the dependencies installed.

```sh
unfslop setup --checkpoint "BUNDLE/checkpoints/step-N" --python "PATH_TO_PYTHON"
unfslop setup --check
unfslop library --limit 12
```

Setup saves defaults in `~/.unfuckin-slop/config.json` for agents under the same OS user in other directories. If the data lives separately, pass `--catalog DIRECTORY` and `--source-root DIRECTORY` for the checkpoint sources. Browsing defaults to `<catalog>/sources`. Use `--model DIRECTORY` for the matching local EmbeddingGemma 2 base. Checkpoints trained against the pinned Google model ID can load that base directly. Older checkpoints trained from a local path may require their original base directory. `--media-root` and `--index-root` connect optional browse data. `UNFSLOP_CONFIG` selects a different config file. Runtime environment variables override its defaults.

`setup --check` reports browse catalog counts and verified training coverage by scope. A strict `plan` also loads the model weights and runs inference.

## Build

```sh
unfslop plan "Image FAQ accordion" --scope component --export-dir NEW_PACKET
unfslop verify NEW_PACKET/manifest.json receipt.json PROJECT
```

Use a brief that matches your bundle. The default scope is a whole page and requires a trained entrypoint and trained source for each declared region. A bundle with component coverage can support `--scope component`. Use `--section NAME=QUERY` for a trained component in an existing extension slot.

Open the exported manifest. Proceed only when the command succeeds, `build_allowed` is true, and the selected UI covers the brief. Copy the original files and connect them through their existing interfaces. Requested colors can use `--palette 'ID:--token=#3478f6'` for supported CSS tokens. Keep any overlay separate from the originals.

A receipt maps each manifest file to its location in your project. For example:

```json
{"records":[{"reference_id":"ID","files":[{"source":"source/Card.tsx","path":"src/Card.tsx"}]}]}
```

Include every required source, asset, and palette file. Verify their bytes, then render and test the original UI in a browser.

`unfslop plan "brief" --preview` explores the catalog. A blocked build needs the missing trained material before visual implementation can start.

## Maintain the library

To prepare your own bundle, import authorized sources with [`prepare_catalog.py`](prepare_catalog.py) using `--prompts`, `--output`, `--source-manifest`, and `--source-root`. Use a training catalog with at least two records and an original source bundle for each. Set `UNFSLOP_LIBRARY_DATA` and `UNFSLOP_SOURCE_ROOT` to your training catalog and originals, then run `python train_gemma2.py --train-source --output BUNDLE/checkpoints`. Both commands have `--help`. See the [catalog guide](skills/unfuckin-slop/cards/imp.inspiration.md) and [handoff](HANDOFF.md) for coverage and tests.

[License](LICENSE) · [Credits](NOTICE.md)
