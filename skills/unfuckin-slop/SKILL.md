---
name: unfuckin-slop
description: Find and combine original UI elements from the design catalog with EmbeddingGemma 2. Use for new sites, redesigns, or exact reuse of a known trained original.
---

# Unfuckin-Slop

1. For a new build or redesign, split the brief into independent UI needs. Run `unfslop compose "<brief>" --section "NAME=visual pattern" --section "NAME=visual pattern"`. Describe each interaction or layout in reusable terms. A novel library might need a cover grid, a reading panel, a multiline writing field, a sortable table, and sign-in.
2. Review each shortlist. Open specific records with `unfslop library --record ID` when you need their source or visual evidence. Export matching originals with the same sections, `--pick NAME=ID` per approved part, and `--export-dir NEW_PRIVATE_PACKET`. Continue with the selected elements when the export lists uncovered parts. Implement the requested product-specific UI and behavior where needed and identify those parts as project-authored.
3. Preserve the selected original files, dependencies, and attribution. Connect them to the product's data, routes, and actions. For requested changes to declared color tokens, use `--palette 'ID:--token=#3478f6'` and load the scoped overlay. Check the source receipt with `unfslop verify PACKET/manifest.json RECEIPT.json PROJECT`, then check the assembled experience in the browser.

For exact reuse of a known checkpoint record, run `unfslop plan RECORD_ID_OR_URL --export-dir NEW_PRIVATE_PACKET`. Use `unfslop setup --check` to diagnose the runtime, and see the [catalog guide](cards/imp.inspiration.md) for setup, receipts, and retrieval provenance. If needed, run the binary from the installed skill's `bin/` directory.
