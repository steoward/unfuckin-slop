---
id: imp.inspiration
title: Find and combine original UI
triggers: inspiration, reference, example, gallery, pixlpin, motionsites, skiper, 21st, screenshot, ui pattern, motion reference
pulls: imp.craft-floor, imp.layout, imp.modes
weight: 7
---

# Source selection

- `unfslop compose "brief" --section "library=cover grid" --section "editor=multiline writing field"` searches each requested role. Compare the `reusable` originals and `references`. Inspect records with `unfslop library --record ID`.
- Repeat the sections with `--pick library=ID --export-dir NEW_PACKET` to export reviewed sources. `uncovered_slots` records remaining work. Each extra visual part can have its own section.
- `unfslop setup --catalog DIRECTORY --python EXECUTABLE` connects a local catalog. Use `unfslop setup --check` to diagnose configured inputs.
- `unfslop plan RECORD_ID_OR_URL --export-dir NEW_PACKET` verifies positive checkpoint training for precise reproduction. A composed packet records catalog retrieval and original-source evidence. A score orders candidates for inspection.
- Search by screenshot with `unfslop library "pattern" --reference FILE`. Open the original media only within its usage terms.

## Verify selected files

```json
{"records":[{"reference_id":"ID","dependencies":[],"files":[{"source":"source/Card.tsx","path":"src/Card.tsx"}]}]}
```

Use the dependency list and required source, asset, and palette paths from the export manifest. Each selected record maps to its actual project files. Run `unfslop verify PACKET/manifest.json RECEIPT.json PROJECT`. The receipt verifies the declared originals. Check the running UI and authored behavior separately.
