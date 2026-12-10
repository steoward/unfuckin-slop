from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import semantic_index as semantic
from eval.evaluate import evaluate, validate_holdout, validate_screenshot_pixels
from eval.verify_design_packet import PNG
from search_design_showcases import rank_catalog


class FixtureEncoder:
    def __init__(self):
        self.tokenizer = self
        self.calls = []

    def encode(self, text, *, add_special_tokens, truncation, verbose):
        assert not (add_special_tokens or truncation or verbose)
        return text.split()

    def decode(self, tokens, *, skip_special_tokens):
        assert skip_special_tokens
        return " ".join(tokens)

    def encode_document(self, texts, *, normalize_embeddings, show_progress_bar, batch_size=16):
        assert normalize_embeddings
        self.calls.append(list(texts))
        vectors = np.zeros((len(texts), semantic.DIM), dtype=np.float32)
        for vector, text in zip(vectors, texts):
            vector[0 if text in {"needle", "Metadata match"} else 1] = 1
        return vectors


class PayloadRetrievalTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        self.addCleanup(semantic.open_index.cache_clear)
        self.enterContext(patch.object(semantic, "DATA_DIR", directory))
        self.enterContext(patch.object(semantic, "model_key", return_value="fixture"))
        self.catalog = directory / "showcases_meta.json"
        self.rows = [
            {"id": "first", "title": "Payload match", "full_prompt": "word " * 384 + "needle"},
            {"id": "second", "title": "Metadata match"},
            {"id": "third", "title": "Other", "full_prompt": "unrelated"},
        ]
        self.save_catalog()
        self.query = np.eye(1, semantic.DIM, dtype=np.float32)[0]

    def save_catalog(self):
        self.catalog.write_text(json.dumps(self.rows), encoding="utf-8")

    def test_build_roundtrip_and_rank_payload_and_metadata(self):
        encoder = FixtureEncoder()
        with patch.object(semantic, "load_encoder", return_value=encoder):
            semantic.build_index("showcases", batch_size=2)
        self.assertEqual(encoder.calls[1:], [["word " * 383 + "word", "needle"], ["unrelated"]])
        index = semantic.open_index("showcases")
        np.testing.assert_array_equal(index.chunk_owners, [0, 0, 2])
        scores, visual = index.rank([2, 0, 1], self.query)
        np.testing.assert_array_equal(scores, [0, 1, 1])
        self.assertEqual(visual, {})

        self.rows[0]["full_prompt"] = "mutated"
        self.save_catalog()
        semantic.open_index.cache_clear()
        with self.assertRaisesRegex(ValueError, "rebuild"):
            semantic.open_index("showcases")

    def test_compatible_prefix_encodes_appended_rows(self):
        encoder = FixtureEncoder()
        self.addCleanup(semantic.retrieval_index.cache_clear)
        with patch.object(semantic, "load_encoder", return_value=encoder):
            semantic.build_index("showcases", batch_size=2)
            self.rows.append({"id": "appended", "title": "Other", "full_prompt": "needle"})
            self.save_catalog()
            index = semantic.retrieval_index("showcases")
        np.testing.assert_array_equal(index.chunk_owners, [0, 0, 2, 3])
        np.testing.assert_array_equal(index.rank_text([0, 1, 2, 3], self.query), [1, 1, 0, 1])

    def test_adapter_without_index_fails_explicitly(self):
        self.addCleanup(semantic.retrieval_index.cache_clear)
        with patch.dict(os.environ, {"UNFSLOP_ADAPTER": str(self.catalog.parent)}):
            with self.assertRaisesRegex(FileNotFoundError, "Missing adapter index"):
                semantic.retrieval_index("showcases")

    def test_legacy_index_keeps_metadata_ranking(self):
        encoder = FixtureEncoder()
        text = encoder.encode_document([row["title"] for row in self.rows],
                                       normalize_embeddings=True, batch_size=3, show_progress_bar=False)
        semantic.save_index(
            semantic.index_path("showcases"), model="fixture", corpus=semantic.row_digest(self.rows),
            text=text, visual=np.empty((0, semantic.DIM)), owners=[], asset_indices=[], starts=[],
        )
        index = semantic.open_index("showcases")
        np.testing.assert_array_equal(index.rank_text([0, 1, 2], self.query), [0, 1, 0])
        self.assertIsNone(index.chunks)

    def test_catalog_without_payloads_has_empty_chunk_matrix(self):
        chunks, owners = semantic.encode_payloads(FixtureEncoder(), [self.rows[1]], batch_size=2)
        self.assertEqual(chunks.shape, (0, semantic.DIM))
        self.assertEqual(owners.shape, (0,))

    def test_lexical_payload_fallback_finds_evidence_without_metadata_matches(self):
        rows = [{"id": "a", "title": "Pattern showcase"},
                {"id": "b", "title": "Experimental design", "full_prompt": "Use a lenticular optical effect"}]
        rank = rank_catalog("lenticular optical", 2, rows, lambda: (None, None), payload_fallback=True)
        self.assertEqual([row["id"] for row in rank], ["b"])
        self.assertEqual(rank[0]["retrieval"]["score_kind"], "lexical_payload_fusion")

    def test_metadata_ablation_uses_text_for_a_screenshot_case(self):
        text_vectors = np.eye(2, semantic.DIM, dtype=np.float32)
        empty = np.empty(0)
        index = semantic.Index(text_vectors, empty.reshape(0, semantic.DIM), empty, empty, empty)
        rows = [{"id": "text"}, {"id": "image"}]
        query = {"id": "case", "query": "brief", "split": "test",
                 "relevant": ["text"], "reference": "reference.png"}
        result = evaluate("metadata", rows, [query], "showcases", index,
                          {"case": text_vectors[0]}, {"case": text_vectors[1]})
        self.assertEqual(result["cases"][0]["top"], ["text", "image"])
        self.assertEqual(result["cases"][0]["query_input"], "text")

    def test_holdout_requires_training_coverage(self):
        with self.assertRaisesRegex(ValueError, "requires at least one training coverage file"):
            validate_holdout([], [])

    def test_holdout_rejects_indexed_image_bytes_as_a_query(self):
        directory = self.catalog.parent
        (directory / "screenshot.png").write_bytes(PNG)
        self.rows[0]["media"] = [{"kind": "image", "path": "original.png", "sha256": sha256(PNG).hexdigest()}]
        self.save_catalog()
        benchmark = directory / "benchmark.json"
        benchmark.write_text(json.dumps({"queries": [{"id": "case", "query": "brief", "split": "test",
            "relevant": ["first"], "family": ["first"], "reference": "screenshot.png"}]}), encoding="utf-8")
        coverage = directory / "coverage.json"
        coverage.write_text(json.dumps({"covered": {"text": ["third"]}}), encoding="utf-8")
        env = {**os.environ, "UNFSLOP_LIBRARY_DATA": str(directory)}
        evaluator = Path(__file__).with_name("evaluate.py")
        result = subprocess.run([sys.executable, str(evaluator), "--systems", "lexical", "--held-out",
                                 "--benchmark", str(benchmark), "--training-coverage", str(coverage)],
                                env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("duplicates an indexed catalog asset", result.stderr)

    def test_holdout_rejects_same_still_pixels_in_different_image_formats(self):
        directory = self.catalog.parent
        original = directory / "original.png"
        screenshot = directory / "screenshot.bmp"
        image = Image.new("RGB", (2, 2), "red")
        image.save(original)
        image.save(screenshot)
        self.assertNotEqual(original.read_bytes(), screenshot.read_bytes())
        self.rows[0]["media"] = [{"kind": "image", "path": original.name,
                                  "sha256": sha256(original.read_bytes()).hexdigest()}]
        self.save_catalog()
        benchmark = directory / "benchmark.json"
        benchmark.write_text(json.dumps({"queries": [{"id": "case", "query": "brief", "split": "test",
            "relevant": ["first"], "family": ["first"], "reference": screenshot.name}]}), encoding="utf-8")
        coverage = directory / "coverage.json"
        coverage.write_text(json.dumps({"covered": {"text": ["third"]}}), encoding="utf-8")
        env = {**os.environ, "UNFSLOP_LIBRARY_DATA": str(directory), "UNFSLOP_MEDIA_ROOT": str(directory)}
        evaluator = Path(__file__).with_name("evaluate.py")
        result = subprocess.run([sys.executable, str(evaluator), "--systems", "lexical", "--held-out",
                                 "--benchmark", str(benchmark), "--training-coverage", str(coverage)],
                                env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("duplicates the pixels of a catalog still", result.stderr)

    def test_holdout_rejects_screenshot_pixels_reused_across_splits(self):
        directory = self.catalog.parent
        dev, test = directory / "dev.png", directory / "test.bmp"
        image = Image.new("RGB", (2, 2), "green")
        image.save(dev)
        image.save(test)
        queries = [{"id": "dev", "split": "dev"}, {"id": "test", "split": "test"}]
        with self.assertRaisesRegex(ValueError, "share pixels across dev/test"):
            validate_screenshot_pixels(queries, {"dev": dev, "test": test}, self.rows)
        Image.new("RGB", (2, 2), "blue").save(test)
        self.assertEqual(validate_screenshot_pixels(queries, {"dev": dev, "test": test}, self.rows),
                         {"checked_catalog_stills": 0, "declared_catalog_stills": 0})


if __name__ == "__main__":
    unittest.main()
