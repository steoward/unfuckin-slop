import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import semantic_index
from training_archive import extract, row_fingerprint, save_catalog_snapshot, training_signature


class TrainingArchiveTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.checkpoint = self.root / "step-00000002"
        self.checkpoint.mkdir()
        self.media = b"original archived video bytes"
        (self.root / "trained.mp4").write_bytes(self.media)
        self.enterContext(patch.object(semantic_index, "MEDIA_DIR", self.root))
        digest = hashlib.sha256(self.media).hexdigest()
        self.rows = [
            {"id": "page", "title": "Publisher specification", "source_site": "motionsites.ai",
             "source_url": "https://motionsites.ai/page", "full_prompt": "Line 1\r\nLine 2\n",
             "media": [{"kind": "video", "path": "trained.mp4", "sha256": digest}]},
            {"id": "component", "title": "Other source", "source_site": "skiper-ui.com",
             "source_url": "https://skiper-ui.com/component",
             "full_prompt": "--- file: widget.tsx ---\n```tsx\nconst Widget = 1;\r\n```\n"},
        ]
        self.coverage = {"text": ["page", "component"], "video": [f"page:{digest}"],
                         "video_windows": [f"page:{digest}:0.0"]}
        self.args = SimpleNamespace(checkpoint=self.checkpoint, record=[], all=True,
                                    export_dir=self.root / "export", require_source=False, palette=[],
                                    legacy_batch_size=None, legacy_limit=None, legacy_text_only=False)

    def save_report(self, **values):
        report = {"step": 2, "covered": self.coverage, "training_signature": "fixture", **values}
        (self.checkpoint / "coverage.json").write_text(json.dumps(report), encoding="utf-8")

    def fingerprinted_report(self):
        self.save_report(record_fingerprints={row["id"]: row_fingerprint(row) for row in self.rows},
                         catalog_sha256=save_catalog_snapshot(self.root, self.rows))

    def test_exports_two_sources_with_original_bytes_and_coverage(self):
        self.fingerprinted_report()
        result = extract(self.args)
        self.assertEqual(result["training"]["covered_count"], 2)
        self.assertEqual((self.args.export_dir / "page/payload.txt").read_bytes(), self.rows[0]["full_prompt"].encode())
        self.assertEqual((self.args.export_dir / "page/reference/trained.mp4").read_bytes(), self.media)
        self.assertEqual((self.args.export_dir / "component/source/widget.tsx").read_bytes(), b"const Widget = 1;\r\n")
        manifest = json.loads((self.args.export_dir / "manifest.json").read_bytes())
        self.assertEqual(manifest["records"][1]["training"]["coverage"]["video_windows"], self.coverage["video_windows"])

    def test_rejects_missing_original_and_does_not_export_partial_packet(self):
        self.fingerprinted_report()
        (self.root / "trained.mp4").write_bytes(b"different video")
        with self.assertRaisesRegex(ValueError, "Cannot export exact media"):
            extract(self.args)
        self.assertFalse(self.args.export_dir.exists())
        self.args.require_source = True
        with self.assertRaisesRegex(ValueError, "No checkpoint-bound, verified implementation"):
            extract(self.args)
        self.assertFalse(self.args.export_dir.exists())

    def test_does_not_substitute_a_similar_catalog_record(self):
        self.fingerprinted_report()
        self.args.all = False
        self.args.record = ["similar-page"]
        with self.assertRaisesRegex(ValueError, "absent from checkpoint coverage"):
            extract(self.args)
        self.assertFalse(self.args.export_dir.exists())

    def test_training_negative_is_excluded_from_extraction(self):
        self.coverage["text"] = ["page"]
        self.coverage["negative_text"] = ["component"]
        self.fingerprinted_report()
        result = extract(self.args)
        self.assertEqual([item["id"] for item in result["records"]], ["page"])
        self.args.all = False
        self.args.record = ["component"]
        self.args.export_dir = self.root / "negative"
        with self.assertRaisesRegex(ValueError, "only as training negatives"):
            extract(self.args)
        self.assertFalse(self.args.export_dir.exists())

    def test_palette_exports_scoped_override_next_to_verified_original(self):
        stylesheet = b':root { --accent: #123456; }\r\n.card { color: var(--accent); }'
        (self.root / "styles.css").write_bytes(stylesheet)
        self.enterContext(patch.dict("os.environ", {"UNFSLOP_SOURCE_ROOT": str(self.root)}))
        self.rows[1]["source_bundle"] = {
            "source_url": self.rows[1]["source_url"], "revision": "fixture", "license": "MIT",
            "rights": "test fixture", "dependencies": [],
            "files": [{"kind": "text", "path": "styles.css", "target": "styles.css",
                       "sha256": hashlib.sha256(stylesheet).hexdigest()}],
        }
        self.fingerprinted_report()
        self.args.all = False
        self.args.record = ["component"]
        self.args.palette = ["component:--accent=#ff5100"]
        self.args.require_source = True
        result = extract(self.args)
        component = self.args.export_dir / "component"
        self.assertEqual((component / "source/styles.css").read_bytes(), stylesheet)
        self.assertEqual((component / "adaptation/palette.css").read_text(),
                         '[data-unfslop="component"] {\n  --accent: #ff5100;\n}\n')
        self.assertTrue(result["records"][0]["source_bundle_verified"])
        self.args.palette = ["component:--not-declared=#fff"]
        self.args.export_dir = self.root / "rejected"
        with self.assertRaisesRegex(ValueError, "no global declaration"):
            extract(self.args)
        self.assertFalse(self.args.export_dir.exists())

    def test_legacy_checkpoint_requires_exact_matching_catalog_signature(self):
        original = training_signature(self.rows, 1, True, legacy=True)
        self.save_report(training_signature=original)
        self.args.legacy_batch_size = 1
        with patch("training_archive.canonical_rows", side_effect=[self.rows[:1], self.rows[1:]]):
            self.assertEqual(extract(self.args)["training"]["provenance"], "legacy_corpus_signature")
        self.rows[0]["full_prompt"] = "Similar specification"
        with patch("training_archive.canonical_rows", side_effect=[self.rows[:1], self.rows[1:]]):
            with self.assertRaisesRegex(ValueError, "do not match the checkpoint signature"):
                extract(self.args)
