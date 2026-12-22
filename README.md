# Unfuckin-Slop

Run EmbeddingGemma 2 for local semantic search, use your design catalog to assemble verified UI references, and audit rendered websites in headless Chromium.

[Gemma Design V6.1](gemma_design/HUMAN.md) adds a human-trained screenshot preference head. The skill uses it to compare matched renders. [Sahwa demo](https://steoward.github.io/unfuckin-slop/)

See [Gemma Design v5](gemma_design/V5.md) for the optional design retrieval profile and its [benchmark results](gemma_design/release.json). Its adapter, projection weights and catalog remain private.

## Run the model

From this checkout, with [uv installed](https://docs.astral.sh/uv/getting-started/installation/):

```sh
uv run --locked embeddinggemma check
uv run --locked embeddinggemma embed "collapsible navigation menu"
uv run --locked embeddinggemma embed --kind document "An accordion with keyboard navigation" "A rotating product hero"
```

The first run installs Python dependencies and downloads the pinned public model (about 1.5 GB of weights). Later runs reuse the cache. The CLI writes JSON to stdout. `embed --stdin` reads one UTF-8 item per line, and `--reference SCREENSHOT` combines an image with query text. Use `--offline` with an existing cache, `--model DIRECTORY` for a local copy, and `--adapter DIRECTORY` for a private LoRA. These flags follow the command name.

The locked environment uses CPU wheels on Windows x64 and Linux x64/ARM64, and PyPI wheels on Apple Silicon. With a device-specific PyTorch installation already available, run `python -m pip install .` in that environment and use `embeddinggemma check --device cuda` or `--device mps` where supported. The default selects CUDA when available and CPU otherwise.

### Run in a container

```sh
docker build -t unfslop-inference .
docker run --rm -v unfslop-model-cache:/cache/huggingface unfslop-inference check
docker run --rm -v unfslop-model-cache:/cache/huggingface unfslop-inference embed --offline "collapsible navigation menu"
```

Mount your catalog, model, or adapter directories and pass their container paths to the same flags.

## Search your design catalog

```sh
uv run --locked embeddinggemma search --catalog CATALOG --pool components "animated accordion panels"
uv run --locked embeddinggemma index --catalog CATALOG
uv run --locked embeddinggemma search --catalog CATALOG --pool showcases "interactive product hero"
```

The catalog contains `showcases_meta.json` and `components_meta.json`. Text search can encode candidates directly. An index adds payload matches and avoids re-encoding the catalog on each query. Rebuild indexes after changing model weights or the catalog. Use `index --visual` with local media to enable screenshot search. Video indexing also needs `ffmpeg` on `PATH`.

## Install the full CLI and connect the skill

Install Rust for the CLI build, then run from the checkout:

```sh
uv run --locked cargo run --locked --release --bin unfslop -- install --agent codex --user
uv run --locked cargo run --locked --release --bin unfslop -- setup --catalog CATALOG
```

Setup saves the Python environment and catalog paths for later CLI calls. Connect a LoRA with `--adapter`, indexes with `--index-root`, and media with `--media-root` if they live outside the catalog. `unfslop setup --check` verifies a query embedding and reports index coverage. `UNFSLOP_CONFIG` selects another settings file. Use `--force` to reinstall. On Windows, the installed CLI is `bin/unfslop.exe` inside the skill folder.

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
