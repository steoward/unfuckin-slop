from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from semantic_index import DIM, MODEL_ID, REVISION
from training_archive import row_fingerprint, save_catalog_snapshot
from trained_plan import run


class TrainedPlanTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.sources = self.root / "sources"
        self.sources.mkdir()
        self.checkpoint = self.root / "step-00000002"
        self.checkpoint.mkdir()
        self.args = SimpleNamespace(
            checkpoint=self.checkpoint, mode_scope="component", section=[], palette=[],
            reference=None, export_dir=self.root / "export",
        )
        self.enterContext(patch.dict("os.environ", {
            "UNFSLOP_SOURCE_ROOT": str(self.sources), "UNFSLOP_CHECKPOINT": "",
        }))

    def file(self, name, contents, kind="text"):
        (self.sources / name).write_bytes(contents)
        return {"path": name, "target": name, "kind": kind, "sha256": sha256(contents).hexdigest()}

    def record(self, key, title, files):
        source = f"https://21st.dev/example/{key}"
        return {
            "id": key, "title": title, "source_site": "21st.dev", "source_url": source,
            "category": "Status", "type": "component", "description": title, "tags": [],
            "full_prompt": (self.sources / files[0]["path"]).read_bytes().decode("utf-8"),
            "source_training_file": files[0]["target"],
            "source_bundle": {"source_url": source, "revision": "fixture", "license": "MIT",
                              "rights": "Test fixture", "dependencies": [], "files": files},
        }

    def save_checkpoint(self, rows, covered=None):
        if covered is None:
            covered = {"text": [row["id"] for row in rows]}
        adapter = {
            "adapter_config.json": json.dumps({"base_model_name_or_path": MODEL_ID, "revision": REVISION,
                                               "peft_type": "LORA"}).encode(),
            "adapter_model.safetensors": b"fixture weights; inference is injected in unit tests",
        }
        for name, contents in adapter.items():
            (self.checkpoint / name).write_bytes(contents)
        report = {
            "step": 2, "examples": {"text": 2}, "epoch": 1, "next_batch": 0,
            "training_signature": "fixture", "covered": covered,
            "catalog_sha256": save_catalog_snapshot(self.root, rows),
            "record_fingerprints": {row["id"]: row_fingerprint(row) for row in rows},
            "adapter_sha256": {name: sha256(contents).hexdigest() for name, contents in adapter.items()},
        }
        (self.checkpoint / "coverage.json").write_text(json.dumps(report), encoding="utf-8")

    def assert_blocked(self, result):
        self.assertEqual(result["status"], "blocked", result)
        self.assertTrue(result["reason"])
        self.assertNotIn("export", result)
        self.assertFalse(self.args.export_dir.exists())
        self.assertIs(result["build_allowed"], False)

    def test_missing_checkpoint_blocks_without_starting_inference(self):
        self.args.checkpoint = None
        with patch("trained_plan.load_checkpoint_encoder") as load:
            self.assert_blocked(run(self.args, "interactive status badge"))
        load.assert_not_called()

    def test_stale_or_missing_adapter_blocks_without_export(self):
        file = self.file("badge.tsx", b"export const Badge = () => <b>Original badge</b>;\r\n")
        self.save_checkpoint([self.record("badge", "Original badge", [file])])
        adapter = self.checkpoint / "adapter_model.safetensors"
        with patch("trained_plan.load_checkpoint_encoder") as load:
            with self.subTest("modified weights"):
                adapter.write_bytes(b"changed")
                self.assert_blocked(run(self.args, "interactive status badge"))
            with self.subTest("missing weights"):
                adapter.unlink()
                self.assert_blocked(run(self.args, "interactive status badge"))
        load.assert_not_called()

    def test_verified_bundle_requires_positive_source_training_coverage(self):
        file = self.file("badge.tsx", b"export const Badge = () => <b>Original badge</b>;\r\n")
        row = self.record("badge", "Original badge", [file])
        self.save_checkpoint([row], {"negative_text": [row["id"]]})
        with patch("trained_plan.load_checkpoint_encoder", return_value=FixtureEncoder()):
            self.assert_blocked(run(self.args, "interactive status badge"))

    def page_record(self):
        component = self.file("badge.tsx", b"export const Badge = () => <b>Original badge</b>;\r\n")
        page = self.file("page.tsx", b"export const Page = () => <main><Badge /></main>;\r\n")
        capture = self.file("capture.png", b"comparison image fixture", "asset")
        row = self.record("page-fixture", "Status dashboard", [component, page, capture])
        row["source_bundle"]["composition"] = {
            "entrypoint": "page.tsx",
            "regions": [{"id": "main", "selector": "main", "files": ["page.tsx", "badge.tsx"]}],
            "viewports": [{"id": "desktop", "width": 1280, "height": 800}],
            "states": [{"id": "initial", "viewport": "desktop", "regions": ["main"],
                        "action": "Open", "expected": "The original badge appears", "evidence": "capture.png"}],
            "extension_slots": ["main"],
        }
        return row

    def test_page_with_only_subcomponent_trained_is_blocked(self):
        self.save_checkpoint([self.page_record()])
        self.args.mode_scope = "page"
        with patch("trained_plan.load_checkpoint_encoder", return_value=FixtureEncoder()):
            self.assert_blocked(run(self.args, "entire status dashboard"))

    def test_page_and_component_require_trained_source_and_declared_slot(self):
        page = self.page_record()
        button = self.file("blue.tsx", b"export const Button = () => <button>Blue status</button>;\r\n")
        component = self.record("blue-button", "Blue status button", [button])
        self.save_checkpoint([page, component], {
            "text": [page["id"], component["id"]],
            "source_chunks": [
                f"{page['id']}:{file['sha256']}:0:{file['target']}"
                for file in page["source_bundle"]["files"]
                if file["kind"] == "text"
            ],
        })
        self.args.mode_scope = "page"
        with patch("trained_plan.load_checkpoint_encoder", return_value=FixtureEncoder()):
            self.args.section = [("undeclared-slot", "blue status button")]
            self.assert_blocked(run(self.args, "entire status dashboard"))
            self.args.section = [("main", "blue status button")]
            result = run(self.args, "entire status dashboard")
        self.assertIs(result["build_allowed"], True, result)
        self.assertEqual(result["inference"]["record_ids"], ["page-fixture", "blue-button"])
        self.assertEqual(result["sections"][0]["selected"]["id"], "blue-button")
        for record, filename in (("page-fixture", "page.tsx"), ("page-fixture", "badge.tsx"),
                                 ("blue-button", "blue.tsx")):
            self.assertEqual((self.args.export_dir / record / "source" / filename).read_bytes(),
                             (self.sources / filename).read_bytes())

    def test_missing_original_source_blocks_even_with_verified_training_report(self):
        file = self.file("badge.tsx", b"export const Badge = () => <b>Original badge</b>;\r\n")
        self.save_checkpoint([self.record("badge", "Original badge", [file])])
        (self.sources / "badge.tsx").unlink()
        with patch("trained_plan.load_checkpoint_encoder", return_value=FixtureEncoder()):
            self.assert_blocked(run(self.args, "interactive status badge"))

    def test_component_selection_requires_model_ranking_and_preserves_original_bytes(self):
        expected = b"export const Badge = () => <b>Blue status</b>;\r\n"
        blue = self.file("blue.tsx", expected)
        gray = self.file("gray.tsx", b"export const Badge = () => <b>Gray status</b>;\r\n")
        self.save_checkpoint([
            self.record("gray-badge", "Gray status badge", [gray]),
            self.record("blue-badge", "Blue status badge", [blue]),
        ])
        model = FixtureEncoder()
        brief = "status badge indicator"
        with patch("trained_plan.load_checkpoint_encoder", return_value=model) as load:
            result = run(self.args, brief)
        self.assertEqual(result["status"], "ok", result)
        self.assertIs(result["build_allowed"], True)
        self.assertEqual(result["blueprint"]["selected"]["id"], "blue-badge")
        self.assertIsNotNone(result.get("inference"))
        load.assert_called_once()
        self.assertIn(brief, model.queries)
        self.assertTrue(any("Blue status" in doc for doc in model.documents))
        self.assertTrue(any("Gray status" in doc for doc in model.documents))
        self.assertEqual((self.args.export_dir / "blue-badge/source/blue.tsx").read_bytes(), expected)
        self.assertFalse((self.args.export_dir / "gray-badge").exists())

    def test_model_load_failure_does_not_fall_back_to_catalog(self):
        file = self.file("badge.tsx", b"export const Badge = () => <b>Original badge</b>;\r\n")
        self.save_checkpoint([self.record("badge", "Original badge", [file])])
        with patch("trained_plan.load_checkpoint_encoder", side_effect=RuntimeError("Model unavailable")):
            self.assert_blocked(run(self.args, "badge"))


class FixtureEncoder:
    """Deterministic ranker for exercising selection and export wiring."""

    def __init__(self):
        self.queries = []
        self.documents = []
        self.tokenizer = SimpleNamespace(
            encode=lambda text, **kwargs: list(text.encode()),
            decode=lambda tokens, **kwargs: bytes(tokens).decode(),
        )

    @staticmethod
    def vector(axis):
        vector = np.zeros(DIM, dtype=np.float32)
        vector[axis] = 1
        return vector

    def encode_query(self, queries, **options):
        self.queries.extend(queries)
        return np.array([self.vector(0) for _ in queries])

    def encode_document(self, documents, **options):
        self.documents.extend(documents)
        return np.array([self.vector(0 if "Blue status" in doc else 1) for doc in documents])
