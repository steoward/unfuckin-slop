# Unfuckin-Slop

Use EmbeddingGemma 2 to find UI elements for different parts of a build. Compose an app from verified sources, or reproduce a specific original recorded in a training checkpoint.

## Install and connect your library

Install Rust, Python 3.12 or 3.13, and a PyTorch build for your device.

```sh
python -m pip install -r requirements.txt
cargo run --locked --release --bin unfslop -- install --agent codex --user
unfslop setup --catalog DIRECTORY --python EXECUTABLE
unfslop setup --check
```

Use `--force` to reinstall. If the binary is outside `PATH`, run it from the installed skill’s `bin/` directory. In Windows PowerShell the command starts with `& "$env:USERPROFILE\.agents\skills\unfuckin-slop\bin\unfslop.exe"`.

The private catalog contains `showcases_meta.json` and `components_meta.json`. Keep its `sources/` and `prompts/` where the records expect them. Setup saves local defaults for the same OS user. `--model` chooses a pinned local model copy, `--media-root` and `--index-root` connect optional media and indexes. `UNFSLOP_CONFIG` selects another private configuration.

## Build from multiple sources

```sh
unfslop compose "Reading app" --section "library=cover grid" --section "editor=multiline writing field"
unfslop compose "Reading app" --section "library=cover grid" --section "editor=multiline writing field" --pick library=ID --export-dir NEW_PACKET
unfslop verify NEW_PACKET/manifest.json receipt.json PROJECT
```

Review each role's verified originals and reference suggestions. Pick an original by ID after inspecting it. A partial export still contains the selected files and lists `uncovered_slots`. Integrate the originals and author the requested project-specific UI and behavior wherever source reuse does not fit.

The [catalog guide](skills/unfuckin-slop/cards/imp.inspiration.md) shows the receipt format. The verifier checks the selected source bytes, assets and declared dependencies. Test the assembled interface and product behavior independently. For a declared color token, `--palette 'ID:--token=#3478f6'` exports a separate overlay.

## Reproduce a specific trained original

Configure `unfslop setup --checkpoint STEP` along with your catalog and runtime. A private bundle arranged as `catalog/`, `sources/`, and `checkpoints/` lets setup infer the first two paths. The step directory contains `coverage.json`, `adapter_config.json`, and `adapter_model.safetensors`. Its parent holds the matching `training-archive/catalog.json`. Keep all original files at their archived relative paths. A separate `--source-root` can point to checkpoint sources. Older checkpoints trained from a local model path may require that same model directory.

```sh
unfslop plan RECORD_ID_OR_URL --export-dir NEW_PACKET
```

Use `--scope component` for a known component. The [public LoRA preview](https://github.com/steoward/unfuckin-slop/releases/tag/embeddinggemma2-preview.1) contains inference weights. Use a full training bundle for the exact plan.

To prepare a private catalog, run [`prepare_catalog.py`](prepare_catalog.py) with authorized prompts and a source manifest. To train checkpoint records, run `train_gemma2.py --train-source --output CHECKPOINTS` with the corresponding catalog and originals. Both scripts have `--help`.

[License](LICENSE) · [Credits](NOTICE.md)
