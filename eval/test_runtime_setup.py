import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from runtime_setup import catalog_counts, validate_setup


class RuntimeSetupTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.checkpoint = self.root / "step-00000001"
        self.checkpoint.mkdir()
        self.sources = self.root / "sources"
        self.sources.mkdir()
        self.enterContext(patch.dict("os.environ", {
            "UNFSLOP_CHECKPOINT": str(self.checkpoint),
            "UNFSLOP_LIBRARY_DATA": str(self.root),
            "UNFSLOP_SOURCE_ROOT": str(self.sources),
        }))
        for pool in ("showcases", "components"):
            (self.root / f"{pool}_meta.json").write_text(
                json.dumps([{"id": pool, "title": pool.title()}]), encoding="utf-8"
            )

    def test_missing_archive_is_reported_as_incomplete_checkpoint(self):
        with self.assertRaisesRegex(ValueError, "A full checkpoint is required"):
            validate_setup()

    def test_invalid_catalog_is_reported_before_loading_model(self):
        (self.root / "components_meta.json").write_text("{}", encoding="utf-8")
        with patch("runtime_setup.check_model") as model:
            with self.assertRaisesRegex(ValueError, "components_meta.json"):
                validate_setup()
        model.assert_not_called()

    def test_catalog_can_have_one_empty_pool(self):
        (self.root / "showcases_meta.json").write_text("[]", encoding="utf-8")
        self.assertEqual(catalog_counts(self.root), {"showcases": 0, "components": 1})
        (self.root / "components_meta.json").write_text("[]", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "catalog is empty"):
            catalog_counts(self.root)

    def test_catalog_only_setup_has_no_positive_checkpoint_coverage(self):
        from os import environ
        environ.pop("UNFSLOP_CHECKPOINT")
        with patch("runtime_setup.check_model") as model:
            result = validate_setup()
        model.assert_called_once_with(None, None)
        self.assertEqual(result["status"], "ready")
        self.assertIsNone(result["checkpoint_step"])
        self.assertEqual(result["trained"], {"component": 0, "page": 0})

    def test_valid_component_does_not_imply_whole_page_coverage(self):
        badge = {"id": "badge", "source_bundle": {"files": ["badge.tsx"]}}
        page = {"id": "page", "source_bundle": {"composition": {"entrypoint": "page.tsx"}}}
        report = {"step": 1}
        coverage = {row["id"]: {"text": [row["id"]]} for row in (badge, page)}
        with (patch("trained_plan.verified_checkpoint", return_value=([badge, page], coverage, report, {})),
              patch("runtime_setup.check_model", return_value=SimpleNamespace()),
              patch("trained_plan.eligible_source", side_effect=[{"delivery": {}}, None])):
            result = validate_setup()
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["catalog"], {"showcases": 1, "components": 1})
        self.assertEqual(result["trained"], {"component": 1, "page": 0})

    def test_unreadable_checkpoint_source_reports_the_original_error(self):
        row = {"id": "badge", "source_bundle": {"files": ["badge.tsx"]}}
        result = [row], {"badge": {"text": ["badge"]}}, {"step": 1}, {}
        with (patch("trained_plan.verified_checkpoint", return_value=result),
              patch("runtime_setup.check_model", return_value=SimpleNamespace()),
              patch("trained_plan.eligible_source", side_effect=ValueError("Source checksum mismatch"))):
            with self.assertRaisesRegex(ValueError, "badge: Source checksum mismatch"):
                validate_setup()
