"""Tests for whole-page Principal Design System composition and packet export."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import compose_plan


class WholePageComposeTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.media_root = self.root / "media"
        self.media_root.mkdir()
        self.enterContext(
            patch.dict(
                "os.environ",
                {
                    "UNFSLOP_SOURCE_ROOT": str(self.root),
                    "UNFSLOP_MEDIA_ROOT": str(self.media_root),
                    "UNFSLOP_MODEL": str(self.root / "no-hf-download"),
                },
            )
        )

        img_bytes = b"\x89PNG\r\n\x1a\nfake"
        img_sha = hashlib.sha256(img_bytes).hexdigest()
        (self.media_root / "roast.png").write_bytes(img_bytes)

        self.mobile_stub = {
            "id": "mobile-roast-slider",
            "title": "Interactive Coffee Roast Slider",
            "source_site": "pixlpin.com",
            "source_url": "https://pixlpin.com/mobile-roast-slider",
            "category": "Mobile",
            "type": "mobile",
            "description": "Mobile screen UI for coffee roast slider.",
            "full_prompt": "",
        }
        self.rich_architectural = {
            "id": "atelier-kanso",
            "title": "Atelier Kanso Roastery & Sound",
            "source_site": "motionsites.ai",
            "source_url": "https://motionsites.ai/atelier-kanso",
            "category": "Editorial",
            "type": "landing-page",
            "description": "Dark obsidian specialty coffee and sound editorial experience.",
            "full_prompt": "\n".join(
                [
                    "Desktop 1440x900 dark editorial landing page on #0b0c10 obsidian canvas with #f5f2eb warm ivory ink and #c86432 copper accent.",
                    "Load Cormorant Garamond and JetBrains Mono from https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@400;600&family=JetBrains+Mono.",
                    "## Technical Setup",
                    "## Required Packages",
                    "## Asymmetric Split Hero",
                    "Top fixed navigation header -> asymmetric split hero -> horizontal origins gallery -> brew specs -> monolithic footer.",
                    "Use GSAP ScrollTrigger scrub and Lenis smooth scroll.",
                    "```css\n:root { --bg: #0b0c10; --ink: #f5f2eb; --accent: #c86432; }\n```",
                ]
            ),
            "media": [{"kind": "image", "path": "roast.png", "sha256": img_sha}],
        }

        comp_bytes = (
            "import React from 'react';\n"
            "export const KineticCarousel = () => <div className='carousel'>Carousel</div>;\n"
        ).encode("utf-8")
        (self.root / "carousel.tsx").write_bytes(comp_bytes)
        self.verified_comp = {
            "id": "skiper-carousel-fixture",
            "title": "Kinetic Origins Carousel",
            "source_site": "skiper-ui.com",
            "source_url": "https://skiper-ui.com/carousel",
            "category": "Carousel",
            "type": "carousel",
            "description": "GSAP ScrollTrigger horizontal origins gallery with smooth scroll.",
            "npm_deps": ["gsap", "framer-motion"],
            "source_bundle": {
                "source_url": "https://skiper-ui.com/carousel",
                "revision": "fixture-rev-1",
                "license": "Skiper-UI Attribution",
                "rights": "Fixture rights",
                "dependencies": ["gsap", "framer-motion"],
                "files": [
                    {
                        "path": "carousel.tsx",
                        "target": "carousel.tsx",
                        "kind": "text",
                        "sha256": hashlib.sha256(comp_bytes).hexdigest(),
                    }
                ],
            },
        }
        bare_bytes = b"export const Textarea = () => <textarea />;\n"
        (self.root / "textarea.tsx").write_bytes(bare_bytes)
        self.bare_comp = {
            "id": "chronicle-textarea",
            "title": "Chronicle Textarea",
            "source_site": "21st.dev",
            "source_url": "https://21st.dev/r/chronicle/textarea",
            "category": "Textarea",
            "type": "textarea",
            "description": "React multiline input form field.",
            "npm_deps": ["gsap"],
            "source_bundle": {
                "source_url": "https://21st.dev/r/chronicle/textarea",
                "revision": "fixture-rev-2",
                "license": "MIT",
                "rights": "Fixture rights",
                "dependencies": ["gsap"],
                "files": [
                    {
                        "path": "textarea.tsx",
                        "target": "textarea.tsx",
                        "kind": "text",
                        "sha256": hashlib.sha256(bare_bytes).hexdigest(),
                    }
                ],
            },
        }
        self.catalogs = {
            "designs": [self.mobile_stub, self.rich_architectural],
            "components": [self.bare_comp, self.verified_comp],
        }

    def _fake_rank_slots(self, catalogs, queries, limit):
        out = []
        for _ in queries:
            rows = []
            for pool, items in catalogs.items():
                for row in items:
                    if row["id"] == "atelier-kanso":
                        score = 0.85
                    elif row["id"] == "chronicle-textarea":
                        score = 0.88
                    else:
                        score = 0.82
                    rows.append((row, pool, score))
            rows.sort(key=lambda item: (-item[2], item[0]["id"]))
            out.append(rows[:limit])
        return "gemma2_base", out

    def test_autonomous_compose_excludes_mobile_stub_and_exports_principal(self):
        export_dir = self.root / "packet"
        args = SimpleNamespace(
            section=None,
            blueprint=None,
            pick=[],
            palette=[],
            export_dir=export_dir,
            limit=3,
        )
        with patch("compose_rank.rank_slots", side_effect=self._fake_rank_slots):
            result = compose_plan.run(args, "Specialty single-origin coffee roastery", self.catalogs)
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["build_allowed"])
        self.assertEqual(result["composition_mode"], "whole_page")
        self.assertEqual(result["principal_reference"]["id"], "atelier-kanso")
        self.assertEqual(result["design_system"]["palette"]["theme_polarity"], "dark")
        self.assertEqual(result["recommended_components"][0]["id"], "skiper-carousel-fixture")
        self.assertTrue((export_dir / "design_contract.json").is_file())
        self.assertTrue((export_dir / "manifest.json").is_file())

        manifest = json.loads((export_dir / "manifest.json").read_text(encoding="utf-8"))
        principal = manifest["principal_reference"]
        self.assertEqual(principal["id"], "atelier-kanso")
        roles = {item["role"]: item for item in principal["files"]}
        self.assertIn("specification_payload", roles)
        self.assertIn("specification_code_block", roles)
        self.assertTrue((export_dir / roles["specification_payload"]["path"]).is_file())
        self.assertTrue((export_dir / roles["specification_code_block"]["path"]).is_file())
        self.assertEqual(manifest["records"][0]["id"], "skiper-carousel-fixture")

    def test_clean_section_cues_filters_boilerplate_headings(self):
        cues = compose_plan._clean_section_cues([
            "1. Technical Setup",
            "Required Packages",
            "Asymmetric Split Hero",
            "Palette",
            "Kinetic Origins Gallery",
        ])
        self.assertEqual(cues, ["Asymmetric Split Hero", "Kinetic Origins Gallery"])

    def test_mobile_brief_allows_mobile_reference_and_blueprint_pins(self):
        args = SimpleNamespace(
            section=None,
            blueprint="atelier-kanso",
            pick=[],
            palette=[],
            export_dir=None,
            limit=3,
        )
        with patch("compose_rank.rank_slots", side_effect=self._fake_rank_slots):
            pinned = compose_plan.run(args, "Coffee app mobile interface", self.catalogs)
        self.assertEqual(pinned["principal_reference"]["id"], "atelier-kanso")
        self.assertFalse(pinned["build_allowed"])
        self.assertGreaterEqual(len(pinned["recommended_components"]), 1)

        args_mobile = SimpleNamespace(
            section=None,
            blueprint=None,
            pick=[],
            palette=[],
            export_dir=None,
            limit=3,
        )
        with patch("compose_rank.rank_slots", side_effect=self._fake_rank_slots):
            shortlist = compose_plan.run(args_mobile, "iOS mobile coffee roast slider screen", self.catalogs)
        self.assertIn(shortlist["principal_reference"]["id"], {"atelier-kanso", "mobile-roast-slider"})


if __name__ == "__main__":
    unittest.main()
