---
name: unfuckin-slop
description: Use when asked to build with Unfuckin-Slop, reuse its original trained UI, or review UI with its design cards. Builds retrieve verified implementations using EmbeddingGemma 2.
---

# Unfuckin-Slop

## Build from the trained library

1. Before editing UI, run `unfslop plan "<brief>" --export-dir NEW_PRIVATE_PACKET`. Setup supplies the saved checkpoint and library paths. If the runtime reports missing inputs, run `unfslop setup --check` and follow the [catalog guide](cards/imp.inspiration.md) with the authorized private bundle. Add `--scope component` for an individual element or `--section NAME=QUERY` for a component in an original page slot. If needed, run the binary from the installed skill's `bin/` directory.
2. Proceed only on exit zero with `build_allowed: true`. Read the selected originals and confirm they cover the required layout, elements, actions, and states. If the command blocks or a required part is absent, stop the UI build and report the missing material. Catalog previews, craft cards, and templates cannot satisfy this gate.
3. Copy the exported `source/` bytes unchanged. Wire product data and actions through existing interfaces. Keep layout, assets, styles, and motion from the selected originals. For a requested color change, use `--palette 'ID:--token=#3478f6'` for a declared token. Load the exported `adaptation/palette.css` and put `data-unfslop="ID"` on the component wrapper.
4. Map the actual imported source, assets and palette files in a receipt. Run `unfslop verify PACKET/manifest.json RECEIPT.json PROJECT`. In the browser, confirm the original entrypoint is rendered and exercise the relevant viewports and interactions. Report the model backend, reference IDs, and outcomes.

For receipt format, configuration, or catalog exploration, see the [catalog guide](cards/imp.inspiration.md). For critique, accessibility, or motion review without creating UI, run `unfslop context "<task>"`.
