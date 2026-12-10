import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

import compose_plan
import compose_rank
import trained_plan


class ComposePlanTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.enterContext(patch.dict("os.environ", {"UNFSLOP_SOURCE_ROOT": str(self.root)}))
        self.grid = self.original("cover-grid", "alpha.example", "Cover grid")
        self.field = self.original("chapter-field", "beta.example", "Multiline field")
        self.reference = {"id": "login-description", "title": "Login", "source_site": "gamma.example"}
        self.catalogs = {"designs": [self.reference], "components": [self.grid, self.field]}
        self.args = SimpleNamespace(section=[("library", "grid"), ("editor", "writing"), ("auth", "login")],
                                    pick=[], palette=[], export_dir=None, limit=2)
        self.enterContext(patch("compose_rank.rank_slots", side_effect=self.rank))

    def original(self, name, site, title):
        body = f"export const name = '{name}';\n".encode()
        (self.root / f"{name}.tsx").write_bytes(body)
        url = f"https://{site}/{name}"
        return {"id": name, "title": title, "source_site": site, "source_url": url, "source_bundle": {
            "source_url": url, "revision": "verified-fixture", "license": "MIT", "rights": "Fixture",
            "dependencies": [], "files": [{"path": f"{name}.tsx", "target": f"{name}.tsx",
                "kind": "text", "sha256": hashlib.sha256(body).hexdigest()}],
        }}

    def rank(self, catalogs, queries, limit):
        available = {row["id"]: (row, pool, .83) for pool, records in catalogs.items() for row in records}
        matches = {"grid": self.grid["id"], "writing": self.field["id"], "login": self.reference["id"]}
        return "gemma2_base", [[available[matches[query]]] if matches[query] in available else []
                              for query in queries]

    def test_shortlist_independent_and_no_automatic_authorization(self):
        result = compose_plan.run(self.args, "Novel platform", self.catalogs)
        self.assertEqual(result["status"], "shortlist")
        self.assertFalse(result["build_allowed"])
        library, editor, auth = result["slots"]
        self.assertEqual(library["reusable"][0]["id"], self.grid["id"])
        self.assertEqual(editor["reusable"][0]["id"], self.field["id"])
        self.assertEqual(auth["reusable"], [])
        self.assertEqual(auth["references"][0]["id"], self.reference["id"])

    def test_partial_packet_keeps_originals_and_declares_the_gap(self):
        self.args.pick = [f"library={self.grid['id']}", f"editor={self.field['id']}"]
        self.args.export_dir = self.root / "packet"
        result = compose_plan.run(self.args, "Novel platform", self.catalogs)
        self.assertEqual(result["status"], "partial")
        self.assertFalse(result["build_allowed"])
        manifest = json.loads(Path(result["export"]["manifest"]).read_bytes())
        self.assertEqual(manifest["uncovered_slots"], ["auth"])
        self.assertEqual([record["source"] for record in manifest["records"]], ["alpha.example", "beta.example"])
        self.assertFalse(manifest["inference"]["checkpoint_evidence"])

    def test_reference_cannot_be_picked_as_implementation(self):
        self.args.pick = [f"auth={self.reference['id']}"]
        self.args.export_dir = self.root / "rejected"
        with self.assertRaisesRegex(ValueError, "does not have a verified reusable original"):
            compose_plan.run(self.args, "Novel platform", self.catalogs)
        self.assertFalse(self.args.export_dir.exists())

    def test_changed_original_cannot_be_exported(self):
        (self.root / "cover-grid.tsx").write_bytes(b"different")
        self.args.pick = [f"library={self.grid['id']}"]
        self.args.export_dir = self.root / "rejected"
        with self.assertRaisesRegex(ValueError, "does not have a verified reusable original"):
            compose_plan.run(self.args, "Novel platform", self.catalogs)
        self.assertFalse(self.args.export_dir.exists())

    def test_exact_plan_refuses_a_free_form_brief_before_loading_model(self):
        args = SimpleNamespace(require_exact=True)
        with patch("trained_plan.verified_checkpoint", return_value=([self.grid], {}, {}, {})), \
             patch("trained_plan.load_checkpoint_encoder") as encoder:
            with self.assertRaisesRegex(ValueError, "Use unfslop compose"):
                trained_plan.build(args, "a whole app with a screenplay editor", self.root, "page")
        encoder.assert_not_called()

    def test_appended_original_is_encoded_while_existing_index_is_used(self):
        class Index:
            def rank_text(self, indices, vector):
                return np.array([.25])

        def encode(documents, **options):
            self.assertEqual(len(documents), 1)
            self.assertIn("Multiline field", documents[0])
            return np.array([[.75, 0]])

        with patch("compose_rank.indexed_catalog", return_value=(Index(), {self.grid["id"]: 0})), \
             patch("compose_rank.query_vectors", return_value=np.array([[1., 0]])), \
             patch("compose_rank.retrieval_encoder", return_value=SimpleNamespace(encode_document=encode)):
            rows, scores, narrowed = compose_rank.semantic_scores("components", [self.grid, self.field], ["editor"], 2)
        self.assertEqual([row["id"] for row in rows], [self.grid["id"], self.field["id"]])
        np.testing.assert_allclose(scores.ravel(), [.25, .75])
        self.assertFalse(narrowed)
