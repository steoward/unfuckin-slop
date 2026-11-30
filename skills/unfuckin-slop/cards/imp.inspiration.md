---
id: imp.inspiration
title: Inspect and reuse trained UI
triggers: inspiration, reference, example, gallery, pixlpin, motionsites, skiper, 21st, screenshot, ui pattern, motion reference
pulls: imp.craft-floor, imp.layout, imp.modes
weight: 7
---

# Trained UI library

## Connect the private library

Run `unfslop setup --check` if either `plan` or `library` reports missing inputs. For first-time setup, run these commands with the installed binary.

```sh
unfslop setup --checkpoint "BUNDLE/checkpoints/step-N" --python "PATH_TO_PYTHON"
unfslop setup --check
```

Use the Python executable with the runtime dependencies installed. The step directory holds `coverage.json`, `adapter_config.json`, and `adapter_model.safetensors`. Copy the matching `checkpoints/training-archive/catalog.json`, the browse catalog (`catalog/showcases_meta.json` and `catalog/components_meta.json`), and `sources/` from the authorized bundle. Use `--catalog` and `--source-root` if those inputs are stored separately, and `--model` for a matching local base model. The public LoRA preview only supplies inference weights.

## Retrieve material

- `unfslop plan "<brief>" --export-dir NEW_PACKET` uses the saved checkpoint and ranks its records directly. Add `--scope component` for a component brief. Whole-page plans require trained page coverage. Catalog indexes are optional for strict planning.
- `unfslop plan "<brief>" --preview`, `unfslop library`, and `unfslop design` are for inspection. Registry links, specifications, videos, and screenshots can identify a reference. A build needs a verified implementation and matching positive training coverage.
- `unfslop extract --checkpoint DIRECTORY --require-source --record ID --export-dir NEW_PACKET` exports an already known record without inference. Use the strict plan for any UI build.

## Verify the integration

```json
{"records":[{"reference_id":"ID","files":[{"source":"source/Card.tsx","path":"src/Card.tsx"}]}]}
```

Copy each required path from the packet manifest into `source` in the receipt and set `path` to the actual project-relative file. Include all selected references and any `adaptation/palette.css`. Run `unfslop verify PACKET/manifest.json RECEIPT.json PROJECT`, then test the rendered entrypoint and original interactions.
