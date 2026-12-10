import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prepare_catalog import classification, prompt_description, training_splits


class PrepareCatalogTests(unittest.TestCase):
    def test_prompt_description_skips_boilerplate_and_preserves_design_prose(self):
        prompt = (
            "# Prompt: Checkout\n\n"
            "```tsx\n"
            "const secret = 'this is a long multiline code sample';\n"
            "```\n"
            "Build a compact checkout form with a sticky cart summary.\n"
            "Use large touch targets through the mobile payment flow.\n"
            "Background image from https://example.com/checkout.jpg.\n"
        )
        result = prompt_description(prompt, "Checkout")
        self.assertIn("compact checkout form", result)
        self.assertIn("large touch targets", result)
        self.assertNotIn("const", result)
        self.assertNotIn("https://", result)
        self.assertEqual(prompt_description("---\n### Fonts\n", "Checkout"), "Checkout")

    def test_training_splits_group_duplicate_signals_and_preserve_all_ids(self):
        rows = {
            "alpha": ("showcases", {"title": "Café cards"}),
            "beta": ("components", {"title": "CAFE\u0301—CARDS", "full_prompt": "First paragraph.\nSecond paragraph."}),
            "gamma": ("components", {"title": "Compact grid", "full_prompt": "First paragraph. Second paragraph.",
                                      "media": [{"sha256": "asset-digest"}]}),
            "delta": ("components", {"title": "Gallery card", "media": [{"sha256": "asset-digest"}]}),
            "independent": ("showcases", {"title": "Editorial mosaic"}),
        }
        splits = training_splits(rows)
        self.assertEqual(splits, training_splits(dict(reversed(list(rows.items())))))
        membership = {record: split for split, records in splits.items() for record in records}
        self.assertCountEqual([record for records in splits.values() for record in records], list(rows))
        self.assertEqual(len({membership[record] for record in ("alpha", "beta", "gamma", "delta")}), 1)

    def test_classification_preserves_publisher_categories_and_license_provenance(self):
        rows = {
            "alpha": ("showcases", {"category": "Agency", "type": "Blog"}),
            "beta": ("components", {"category": "Tabs", "type": "component", "license": "unknown",
                                    "source_bundle": {"license": "MIT"}}),
            "gamma": ("components", {"category": "Tabs", "license": "mit"}),
        }
        report = classification(rows)
        self.assertEqual(report["categories"], {"Agency": 1, "Tabs": 2})
        self.assertEqual(report["types"], {"blog": 1, "component": 1, "unspecified": 1})
        self.assertEqual(report["declared_licenses"], {"mit": 2, "undeclared": 1})


if __name__ == "__main__":
    unittest.main()
