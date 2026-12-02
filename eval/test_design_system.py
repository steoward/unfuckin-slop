import hashlib
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import compose_rank
import design_system


RICH_SHOWCASE = {
    "id": "orbital-audio",
    "title": "Orbital Audio Release",
    "source_site": "motionsites.ai",
    "source_url": "https://motionsites.ai/showcase/orbital-audio",
    "category": "Audio",
    "type": "Hero",
    "media": [{"kind": "video", "path": "orbital.mp4", "sha256": "deadbeef"}],
    "full_prompt": """Load Google Fonts: `Syne`, `JetBrains Mono`.
https://fonts.googleapis.com/css2?family=Syne:wght@500;700&family=JetBrains+Mono:wght@400;500&display=swap
Background: #0c0d10; Accent: #e35d2b; Muted: #8c9099;
```css
:root {
  --bg: #0c0d10;
  --accent: #e35d2b;
  --ease: cubic-bezier(0.22, 1, 0.36, 1);
}
```
## 1. Fixed Top Masthead
- Single-screen hero locked to 100svh with overflow-hidden.
## 2. Central Boomerang Stage
- Boomerang forward / backward video canvas with magnetic drag scrubbing.
## 3. Acoustic Specs Matrix
- Tabular-nums readout grid with interactive filter toggles.
Media URL: https://cdn.example.com/poster.jpg#ffffff
""",
}

MOBILE_SCREEN = {
    "id": "coffee-rewards",
    "title": "Coffee Rewards App",
    "source_site": "motionsites.ai",
    "source_url": "https://motionsites.ai/showcase/coffee-rewards",
    "category": "Ecommerce",
    "type": "Mobile",
    "full_prompt": "A mobile profile screen framed inside a phone mockup at 390x844px. Background #f5efe6.",
}

SKIPER_COMP = {
    "id": "skiper-skiper50",
    "title": "Creative Carousel 001",
    "source_site": "skiper-ui.com",
    "source_url": "https://skiper-ui.com/v1/skiper50",
    "category": "Carousel",
    "type": "component",
    "prompt_archive": {"path": "prompts/skiper50.txt", "sha256": "abc"},
    "full_prompt": """Build with react, framer-motion, and swiper EffectCreative.
```tsx
--- file: skiper50.tsx ---
export const Carousel_004 = () => null;
```
Background #111111
""",
}

SKIPER_SCROLL_COMP = {
    "id": "skiper-skiper4",
    "title": "Kinetic Minimal Reveal",
    "source_site": "skiper-ui.com",
    "source_url": "https://skiper-ui.com/v1/skiper4",
    "category": "Minimal Interactions",
    "type": "component",
    "prompt_archive": {"path": "prompts/skiper4.txt", "sha256": "def"},
    "full_prompt": "React component with #0c0d10 dark surface and gsap scroll choreography.",
}

BARE_TEXTAREA_COMP = {
    "id": "chronicle-textarea",
    "title": "Chronicle Textarea",
    "source_site": "21st.dev",
    "source_url": "https://21st.dev/r/chronicle/textarea",
    "category": "Textarea",
    "type": "textarea",
    "source_bundle": {"files": [{"path": "textarea.tsx", "sha256": "aaa"}]},
    "full_prompt": "React dark mode textarea input primitive on #0c0d10 with gsap.",
}


class DesignSystemTests(unittest.TestCase):
    def test_extracts_palette_without_url_fragments(self):
        contract = design_system.extract_design_system(RICH_SHOWCASE, include_code=True)
        self.assertEqual(contract["viewport_scope"], "desktop_hero")
        self.assertEqual(contract["provenance_tier"], "specification_with_code")
        self.assertGreaterEqual(contract["richness_score"], 0.7)
        self.assertIn("#0c0d10", contract["palette"]["hex_colors"])
        self.assertIn("#e35d2b", contract["palette"]["hex_colors"])
        self.assertNotIn("#ffffff", contract["palette"]["hex_colors"])
        self.assertEqual(contract["palette"]["theme_polarity"], "dark")
        self.assertIn("Syne", contract["typography"]["font_families"])
        self.assertIn("JetBrains Mono", contract["typography"]["font_families"])
        self.assertEqual(len(contract["typography"]["font_urls"]), 1)
        self.assertIn("cubic-bezier(0.22, 1, 0.36, 1)", contract["motion_choreography"]["easing_curves"])
        self.assertIn("boomerang_video", contract["motion_choreography"]["mechanics"])
        self.assertTrue(contract["layout_architecture"]["viewport_lock"])
        self.assertEqual(contract["code_block_count"], 1)
        self.assertEqual(
            contract["code_blocks"][0]["sha256"],
            hashlib.sha256(contract["code_blocks"][0]["content"].encode("utf-8")).hexdigest(),
        )

    def test_detects_mobile_screens_vs_mobile_briefs(self):
        mobile_contract = design_system.extract_design_system(MOBILE_SCREEN)
        self.assertEqual(mobile_contract["viewport_scope"], "mobile_screen")
        self.assertFalse(design_system.query_requests_mobile("specialty coffee roastery website"))
        self.assertTrue(design_system.query_requests_mobile("build an iOS screen for coffee rewards"))

    def test_scores_compatible_verified_component(self):
        principal = design_system.extract_design_system(RICH_SHOWCASE)
        compat = design_system.component_compatibility(principal, SKIPER_COMP)
        self.assertGreaterEqual(compat["score"], 0.45)
        self.assertIn("verified_skiper_snapshot", compat["reasons"])
        self.assertIn("showcase_motion_fit", compat["reasons"])
        self.assertIn("matching_polarity:dark", compat["reasons"])

    def test_demotes_bare_form_primitives_for_showcase_pages(self):
        principal = design_system.extract_design_system(RICH_SHOWCASE)
        rich_compat = design_system.component_compatibility(principal, SKIPER_SCROLL_COMP)
        bare_compat = design_system.component_compatibility(principal, BARE_TEXTAREA_COMP)
        self.assertIn("showcase_motion_fit", rich_compat["reasons"])
        self.assertIn("bare_primitive_penalty", bare_compat["reasons"])
        self.assertGreater(rich_compat["score"], bare_compat["score"] + 0.4)

    def test_generic_aesthetic_adjectives_do_not_drive_lexical_boost(self):
        rows = [
            {
                "id": "saas-builder",
                "title": "Dark Mode Precision Builder",
                "category": "SaaS",
                "description": "Clean luxury dark mode layout precision polish.",
                "full_prompt": "SaaS website builder.",
            },
            {
                "id": "horology-atelier",
                "title": "Geneve Horology Watchmaker",
                "category": "Ecommerce",
                "description": "Mechanical tourbillon watchmaker atelier showcase.",
                "full_prompt": "Luxury mechanical watchmaker showcase.",
            },
        ]
        scores = compose_rank.lexical_scores(rows, ["dark mode precision watchmaker atelier"])
        self.assertGreater(float(scores[1, 0]), float(scores[0, 0]))


if __name__ == "__main__":
    unittest.main()
