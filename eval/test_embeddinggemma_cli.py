import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

import embeddinggemma
import semantic_index as semantic


class ModelCLITests(unittest.TestCase):
    def test_text_and_stdin_are_exclusive(self):
        for args in (("embed",), ("embed", "--stdin", "text")):
            with self.subTest(args=args), patch("sys.stderr"), self.assertRaises(SystemExit):
                embeddinggemma.arguments(args)

    def test_embed_uses_document_prompt_and_returns_vectors(self):
        args = embeddinggemma.arguments(["embed", "--kind", "document", "first", "second"])
        vectors = np.eye(2, semantic.DIM)
        with patch.object(semantic, "load_encoder") as model:
            model.return_value.encode_document.return_value = vectors
            result = embeddinggemma.run(args)
        model.return_value.encode_document.assert_called_once_with(
            ["first", "second"], batch_size=16, normalize_embeddings=True, show_progress_bar=False,
        )
        self.assertEqual(result["embeddings"], vectors.tolist())

    def test_pinned_snapshot_with_adapter_extras_gets_distinct_key(self):
        with tempfile.TemporaryDirectory() as folder:
            model = Path(folder)
            weights = b"base weights"
            (model / "model.safetensors").write_bytes(weights)
            (model / "README.md").write_text("Documentation", encoding="utf-8")
            with (patch.dict("os.environ", {"UNFSLOP_MODEL": str(model)}),
                  patch.object(semantic, "OFFICIAL_MODEL_FILES", {"model.safetensors": hashlib.sha256(weights).hexdigest()})):
                self.assertEqual(semantic.model_key(adapter=False), semantic.REVISION)
                (model / "adapter_config.json").write_text("{}", encoding="utf-8")
                self.assertNotEqual(semantic.model_key(adapter=False), semantic.REVISION)

    def test_checkpoint_hash_is_reused_until_weights_change(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "model.safetensors"
            path.write_bytes(b"base")
            with (patch.dict("os.environ", {"UNFSLOP_MODEL": folder}),
                  patch.object(hashlib, "file_digest", wraps=hashlib.file_digest) as digest):
                original = semantic.model_key(adapter=False)
                self.assertEqual(semantic.model_key(adapter=False), original)
                self.assertEqual(digest.call_count, 1)
                path.write_bytes(b"updated weights")
                self.assertNotEqual(semantic.model_key(adapter=False), original)
                self.assertEqual(digest.call_count, 2)

    def test_catalog_location_is_resolved_per_call(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            for location, identifier in ((first, "first"), (second, "second")):
                path = Path(location) / "showcases_meta.json"
                path.write_text(json.dumps([{"id": identifier}]), encoding="utf-8")
                with patch.dict("os.environ", {"UNFSLOP_LIBRARY_DATA": location}):
                    self.assertEqual(semantic.canonical_rows("showcases"), [{"id": identifier}])

    def test_equal_sized_catalogs_get_their_own_cached_index(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            for i, directory in enumerate((first, second)):
                rows = [{"id": str(i), "title": f"Catalog {i}"}]
                root = Path(directory)
                (root / "showcases_meta.json").write_text(json.dumps(rows), encoding="utf-8")
                vectors = np.eye(2, semantic.DIM, dtype=np.float32)[i:i + 1]
                semantic.save_index(root / "showcases_gemma2.npz", corpus=semantic.row_digest(rows),
                                    model="fixture", text=vectors, visual=np.empty((0, semantic.DIM)),
                                    owners=[], asset_indices=[], starts=[])
                with (patch.dict("os.environ", {"UNFSLOP_LIBRARY_DATA": directory, "UNFSLOP_INDEX_ROOT": directory}),
                      patch.object(semantic, "model_key", return_value="fixture")):
                    np.testing.assert_array_equal(semantic.retrieval_index("showcases").text, vectors)

    def test_screenshot_search_requires_an_index(self):
        args = argparse.Namespace(pool="showcases", reference=Path("example.png"))
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", {"UNFSLOP_INDEX_ROOT": folder}):
            with patch.object(semantic, "canonical_rows", return_value=[{"id": "first"}]):
                with self.assertRaisesRegex(ValueError, "Screenshot search requires an index"):
                    embeddinggemma.search_catalog(args, semantic)
