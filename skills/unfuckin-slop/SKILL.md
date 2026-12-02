---
name: unfuckin-slop
description: Retrieve governing whole-page Design Systems and verified UI components from the design catalog with EmbeddingGemma 2. Use for new sites, redesigns, or exact reuse of a known trained original.
---

# Unfuckin-Slop

1. For a new website or redesign, run whole-page composition first: `unfslop compose "<brief>" --export-dir NEW_PRIVATE_PACKET` (add `--blueprint ID` to pin a foundation, or `--section NAME=QUERY` and `--pick NAME=ID` for explicit slot selection).
2. Open the exported `principal/*/design_contract.json`, `principal/*/payload.txt`, `principal/*/code_blocks/*`, and `principal/*/reference/*` visual evidence, plus the compatible verified components in `manifest.json`. Let the Principal Design System govern the entire page: theme polarity, palette, loaded typography families/scale, spatial hierarchy, density, negative space, motion choreography, and real art direction or WebGL/canvas craft. Never wrap a retrieved component inside a generic card/CTA/footer template or replace photography with generic SVGs.
3. Preserve verified original source files, dependencies, attribution, and scoped `--palette 'ID:--token=#color'` overlays. Connect them cleanly to the product's data, copy, routes, and real high-resolution media.
4. Before finishing, verify the actual rendered site in headless Chromium: run `unfslop audit SITE_DIR_OR_URL --contract NEW_PRIVATE_PACKET/design_contract.json --out-dir AUDIT_DIR` (`1440x900` desktop + `390x844` mobile), inspect the captured screenshots against the principal visual evidence, run `unfslop lint PROJECT`, and check receipts with `unfslop verify NEW_PRIVATE_PACKET/manifest.json RECEIPT.json PROJECT` when verified components are included.

For exact reproduction of a trained checkpoint record, run `unfslop plan RECORD_ID_OR_URL --export-dir NEW_PRIVATE_PACKET`. Use `unfslop setup --check` to inspect configuration, and see [catalog guide](cards/imp.inspiration.md) for receipts and provenance tiers.
