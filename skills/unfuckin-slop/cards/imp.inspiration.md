---
id: imp.inspiration
title: Inspect and reuse trained UI
triggers: inspiration, reference, example, gallery, pixlpin, motionsites, skiper, 21st, screenshot, ui pattern, motion reference
pulls: imp.craft-floor, imp.layout, imp.modes
weight: 7
---

# Trained UI library

- `unfslop plan "<brief>" --export-dir NEW_PACKET` runs EmbeddingGemma 2 with the full matching training checkpoint. Set `UNFSLOP_CHECKPOINT`, `UNFSLOP_SOURCE_ROOT` for detached source, and `UNFSLOP_PYTHON` for your Python runtime. `UNFSLOP_MODEL` can point to the pinned local weights. A strict plan ranks checkpoint records directly; catalog indexes are optional.
- `unfslop plan "<brief>" --preview`, `unfslop library`, and `unfslop design` are for inspection. Registry links, specifications, videos, and screenshots can identify a reference. A build needs a verified implementation and matching positive training coverage.
- `unfslop extract --checkpoint DIRECTORY --require-source --record ID --export-dir NEW_PACKET` exports an already known record without inference. Use the strict plan for any UI build.
- The inference-only public LoRA archive is for experimentation. Use a full checkpoint with `coverage.json`, the matching training archive and source files for the build gate.

## Verify the integration

```json
{"records":[{"reference_id":"ID","files":[{"source":"source/Card.tsx","path":"src/Card.tsx"}]}]}
```

Copy each required path from the packet manifest into `source` in the receipt and set `path` to the actual project-relative file. Include all selected references and any `adaptation/palette.css`. Run `unfslop verify PACKET/manifest.json RECEIPT.json PROJECT`, then test the rendered entrypoint and original interactions.
