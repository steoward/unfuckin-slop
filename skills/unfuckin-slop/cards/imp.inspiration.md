---
id: imp.inspiration
title: Find and combine original UI
triggers: inspiration, reference, example, gallery, pixlpin, motionsites, skiper, 21st, screenshot, ui pattern, motion reference
pulls: imp.craft-floor, imp.layout, imp.modes
weight: 7
---

# Whole-page design & source selection

- Run whole-page composition first: `unfslop compose "<brief>" --export-dir NEW_PACKET` (add `--blueprint ID` to pin a governing foundation). Inspect `principal/*/design_contract.json`, `payload.txt`, `code_blocks/*`, and `reference/*`, plus compatible verified components in `manifest.json`.
- For slot-by-slot composition: `unfslop compose "<brief>" --section "hero=..." --section "carousel=..."`, inspect candidates with `unfslop library --record ID`, then export with `--pick NAME=ID --export-dir NEW_PACKET`.
- `unfslop setup --catalog DIRECTORY --python EXECUTABLE` connects a local catalog; `unfslop setup --check` verifies paths and runtime readiness.
- `unfslop plan RECORD_ID_OR_URL --export-dir NEW_PACKET` verifies positive checkpoint coverage for precise reproduction.
- Search by screenshot with `unfslop library "pattern" --reference FILE`. Open original media only within its declared usage rights.

## Audit & verify

```json
{"records":[{"reference_id":"ID","dependencies":[],"files":[{"source":"source/Card.tsx","path":"src/Card.tsx"}]}]}
```

Use the dependency list, source bytes, assets, and scoped palette overlays from `NEW_PACKET/manifest.json`. Run `unfslop audit SITE_DIR_OR_URL --contract NEW_PACKET/design_contract.json --out-dir AUDIT_DIR` for headless Chromium verification at `1440x900` and `390x844`, `unfslop lint PROJECT`, and `unfslop verify NEW_PACKET/manifest.json RECEIPT.json PROJECT` when verified components are included.
