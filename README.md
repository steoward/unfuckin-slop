# Unfuckin-Slop

Use EmbeddingGemma 2 to retrieve governing whole-page Design Systems and verified UI components from your design catalog, export verified specifications and source bundles, and audit rendered websites in headless Chromium.

## Install and connect your library

Install Rust, Python 3.12 or 3.13, and a PyTorch build for your device.

```sh
python -m pip install -r requirements.txt
cargo run --locked --release --bin unfslop -- install --agent codex --user
unfslop setup --catalog DIRECTORY --python EXECUTABLE
unfslop setup --check
```

Use `--force` to reinstall. If the binary is outside `PATH`, run it from the installed skill’s `bin/` directory. In Windows PowerShell the command starts with `& "$env:USERPROFILE\.agents\skills\unfuckin-slop\bin\unfslop.exe"` (or `--agent antigravity` for `~/.gemini/antigravity/skills/unfuckin-slop`).

The private catalog contains `showcases_meta.json` and `components_meta.json`. Keep its `sources/` and `prompts/` where the records expect them. Setup saves local defaults for the same OS user. `--model` chooses a pinned local model copy, `--adapter` connects a retrieval LoRA, and `--media-root` and `--index-root` connect media and indexes. The indexes must match the configured catalog and model weights. `setup --check` encodes a real query and reports each pool’s index coverage. `UNFSLOP_CONFIG` selects another private configuration.

## Whole-page design & composition

Run whole-page autonomous composition from any ordinary product brief without supplying design references manually:

```sh
unfslop compose "Specialty single-origin coffee roastery" --export-dir NEW_PACKET
```

In autonomous whole-page mode:

1. **Principal Design System selection** ([`compose_plan.py`](compose_plan.py) + [`design_system.py`](design_system.py)) filters out mobile-only mockups, social cards, and promo-video stubs unless requested, ranks architectural desktop foundations, and exports `design_contract.json`, `principal/<id>/payload.txt`, `principal/<id>/code_blocks/*`, and `principal/<id>/reference/*` visual evidence.
2. **Compatibility-scored component retrieval** scores verified reusable components (`skiper-ui.com` snapshots and verified `source_bundle` records) against the Principal Design System's stack, theme polarity, motion mechanics, and section cues while demoting bare form primitives on showcase pages.
3. **Explicit slot mode** (`--section NAME=QUERY` and `--pick NAME=ID`) remains supported alongside `--blueprint ID` and `--palette 'ID:--token=#color'` scoped CSS overlays:

```sh
unfslop compose "Reading app" --section "library=cover grid" --section "editor=multiline writing field"
unfslop compose "Reading app" --section "library=cover grid" --section "editor=multiline writing field" --pick library=ID --export-dir NEW_PACKET
unfslop verify NEW_PACKET/manifest.json receipt.json PROJECT
```

4. **Headless browser audit & linting** ([`site_audit.py`](site_audit.py)) renders the built website in headless Chromium/Chrome/Edge at `1440x900` desktop and `390x844` mobile, captures screenshots, and checks horizontal overflow, broken images/videos, collapsed canvases, webfont loading, runtime console/network errors, and theme polarity against `design_contract.json`:

```sh
unfslop audit SITE_DIR_OR_URL --contract NEW_PACKET/design_contract.json --out-dir AUDIT_DIR
unfslop lint PROJECT
```

The [catalog guide](skills/unfuckin-slop/cards/imp.inspiration.md) documents provenance tiers and receipt verification.

## Retrieval & evaluation

Measured over the full 979-showcase catalog (`motionsites.ai` + `pixlpin.com`) with pinned base `google/embeddinggemma-2` (excluding declared LoRA training records on held-out runs):

- **70-query showcase benchmark (`eval/benchmark.json`)**: `current` (semantic + visual) achieves **P@1 0.9857**, **R@5 0.9583**, **MRR 0.9886** (test split P@1 **1.0000**, MRR **1.0000**) vs `lexical` P@1 0.9286, MRR 0.9524.
- **15-query independent leak-free holdout**: `hybrid-text` / `current` achieve **P@1 0.7333** (test **0.70**), **MRR 0.7694 / 0.7652** (with `gemma2` at **R@5 0.8667**) vs `lexical` P@1 0.1333, MRR 0.1842.
- **3-query independent visual holdout (unseen screenshots)**: multimodal `current` / `gemma2` achieve **P@1 0.6667**, **R@5 1.0000**, **MRR 0.8333**, **nDCG@5 0.8770** vs `lexical` P@1 0.00, MRR 0.1726.

See [`eval/README.md`](eval/README.md) for benchmark rules and evaluation scripts.

## Train and evaluate on Modal

```sh
python prepare_catalog.py --prompts PROMPTS --output CATALOG --archive-prompts
uvx --from modal modal run --detach modal_gemma2.py::main --run-name RUN --catalog CATALOG --holdout
```

Pass `--media-root` for local video and image assets already bound to catalog records and `--use-source --source-root SOURCES` to include verified original source bundles. The run saves checkpoints on the private `unfslop-gemma2-training` Volume. A holdout run compares base and adapter models on the development split, retains the test scores, and builds the indexes with the selected model. Read the artifact paths in `/runs/RUN/result.json` and download them with `modal volume get`. On Windows PowerShell, set `$env:PYTHONUTF8 = "1"` before running the Modal CLI. Pass `--adapter STEP` to `unfslop setup` when `indexed_model` is `adapter`. Use the Modal `benchmark` entry point with separate showcase and component query files to compare the committed checkpoint against the base model on independently written queries. Add `--calibrate` to compare LoRA strengths on the development split and export matching indexes if a trained variant qualifies.

## Reproduce a specific trained original

Configure `unfslop setup --checkpoint STEP` along with your catalog and runtime. A private bundle arranged as `catalog/`, `sources/`, and `checkpoints/` lets setup infer the first two paths. The step directory contains `coverage.json`, `adapter_config.json`, and `adapter_model.safetensors`. Its parent holds the matching `training-archive/catalog.json`. Keep all original files at their archived relative paths. A separate `--source-root` can point to checkpoint sources. Older checkpoints trained from a local model path may require that same model directory.

```sh
unfslop plan RECORD_ID_OR_URL --export-dir NEW_PACKET
```

Use `--scope component` for a known component. The [public LoRA preview](https://github.com/steoward/unfuckin-slop/releases/tag/embeddinggemma2-preview.1) contains inference weights. Use a full training bundle for the exact plan.

To prepare a private catalog, run [`prepare_catalog.py`](prepare_catalog.py) with authorized prompts and a source manifest. To train checkpoint records, run `train_gemma2.py --train-source --output CHECKPOINTS` with the corresponding catalog and originals. Both scripts have `--help`.

[License](LICENSE) · [Credits](NOTICE.md)
