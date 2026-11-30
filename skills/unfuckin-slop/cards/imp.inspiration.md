---
id: imp.inspiration
title: Find a reference for a design decision
triggers: inspiration, reference, example, gallery, pixlpin, motionsites, skiper, 21st, screenshot, ui pattern, motion reference
pulls: imp.craft-floor, imp.layout, imp.modes
weight: 7
---

# Find evidence for a design decision

Describe the interaction or layout you need to study. For a bilingual events calendar, ask how a week view becomes a readable agenda at phone width. Search the product’s own screens first for a focused repair.

- Run `unfslop library "<specific brief>"` to rank page and component records, or omit the brief to browse. Narrow by `--pool components`, `--source DOMAIN` or `--category NAME`. Use `unfslop design "<specific brief>"` for a compact packet with craft guidance.
- Choose by title, description, and source. Inspect the original preview or video where available. Read the full stored material with `unfslop library --record ID`. Read multiple records by repeating `--record`.
- A video link can show movement in the original when you open it. A build prompt can describe layout and motion. A component snapshot can reveal the interaction’s structure. A registry entry points to upstream code and may require access. Check the actual assets and dependencies before using a reference as an implementation guide.
- Borrow a relationship the product needs, such as a fixed price column next to wrapping names. Check it with real content and the primary input methods. If the closest matches miss the task, query again with the interaction or use product conventions and the craft cards.

## Extract exact trained elements

List a checkpoint's coverage with `unfslop extract --checkpoint DIRECTORY`. Export exact IDs together with repeated `--record ID` and `--export-dir NEW_PRIVATE_DIRECTORY`. Use `--all` to export the whole recorded set. Add `--require-source` when you need original implementation files. Use the packet manifest to identify the exact original material. A specification, registry pointer or visual reference may lack implementation files. Describe the gap before making a fidelity claim.

For a requested color change on a tokenized source, add `--palette 'ID:--token=#hex'`. Use the emitted `adaptation/palette.css` and wrap the reused element in `data-unfslop="ID"`. Keep the original files from `source/` for comparison. Check the rendered colors, interactive states and local token declarations in the composed page.
