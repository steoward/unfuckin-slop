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
