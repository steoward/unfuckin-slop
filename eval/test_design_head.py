import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

import semantic_index as s


class DesignHeadTests(unittest.TestCase):
    def test_metadata_views_and_fingerprint(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, {"UNFSLOP_ADAPTER": tmp, "UNFSLOP_MODEL": ""}),
        ):
            directory = Path(tmp)
            for name in ("adapter_config.json", "adapter_model.safetensors"):
                (directory / name).write_bytes(b"a")
            original = s.model_key()
            head = directory / "design_head.npz"
            np.savez(head, mix=np.eye(2, 4), projection=np.zeros((s.DIM, s.DIM)))
            self.assertNotEqual(s.model_key(), original)
            encoder = Mock()
            e = np.eye(4, s.DIM)
            encoder.encode_document.return_value = np.stack([e[0], e[0]])
            encoder.encode_query.side_effect = [np.stack([v, v]) for v in e[1:]]
            model = s.DesignEncoder(encoder, head)
            docs = ["A\nwidget\nshort", "B\npage\n" + "word " * 40]
            np.testing.assert_array_equal(model.encode_document(docs), e[:2])
            self.assertEqual(
                encoder.encode_query.call_args_list[2].args[0],
                ["A. short", " ".join(["word"] * 16)],
            )
            self.assertEqual(model.encode_document([]).shape, (0, s.DIM))
            np.savez(head, mix=np.eye(2, 4), projection=np.full((s.DIM, s.DIM), np.nan))
            with self.assertRaises(ValueError):
                s.DesignEncoder(encoder, head)

    def test_plain_text_has_no_assumed_metadata(self):
        self.assertEqual(
            s.DesignEncoder.fields("one line"), ("one line", "one line", 0)
        )


class ProfileTests(unittest.TestCase):
    def test_staging_preserves_original_and_deduplicates(self):
        import hashlib
        import json
        from stage_profile import stage

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}):
            root = Path(tmp)
            active, new = root / "active", root / "new"
            active.mkdir()
            (root / "inference").mkdir()
            (root / "catalog").mkdir()
            sums = {}
            for name in (
                "adapter_config.json",
                "adapter_model.safetensors",
                "design_head.npz",
            ):
                (root / "inference" / name).write_bytes(b"test")
                sums[name] = hashlib.sha256(b"test").hexdigest()
            report = dict(passed=True, fingerprint="verified", adapter_sha256=sums)
            (root / "release.json").write_text(json.dumps(report))
            for pool in ("components", "showcases"):
                name = pool + "_meta.json"
                original = [{"id": "gd-" + pool, "title": "local"}]
                (active / name).write_text(json.dumps(original))
                (root / "catalog" / name).write_text(
                    json.dumps(original + [{"id": "gd-extra-" + pool, "title": "new"}])
                )
            settings = dict(catalog=str(active))
            with (
                patch.object(s, "model_key", return_value="verified"),
                patch.object(s, "build_index") as build,
                patch.object(s, "open_index"),
            ):
                build.side_effect = RuntimeError("index failed")
                with self.assertRaises(RuntimeError):
                    stage(settings.copy(), root, new)
                self.assertFalse(new.exists())
                build.reset_mock(side_effect=True)
                stage(settings.copy(), root, new)
                self.assertEqual(os.environ["UNFSLOP_MODEL"], s.MODEL_ID)
                config = json.loads((new / "config.json").read_bytes())
                self.assertEqual(Path(config["catalog"]), new.resolve() / "catalog")
                self.assertEqual(build.call_count, 2)
                with self.assertRaises(FileExistsError):
                    stage(settings.copy(), root, new)
            self.assertEqual(len(json.loads((active / name).read_bytes())), 1)
            self.assertEqual(len(json.loads((new / "catalog" / name).read_bytes())), 2)
