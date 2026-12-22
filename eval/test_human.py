import hashlib
import json
from pathlib import Path
import unittest

import numpy as np
from human_features import split
from human_critic import score

ROOT = Path(__file__).resolve().parents[1]


class HumanTest(unittest.TestCase):
    def test_frozen_split_and_weights(self):
        report = json.loads((ROOT / "gemma_design/human_evaluation.json").read_bytes())
        a, b = split()
        self.assertFalse(set(a) & set(b))
        self.assertEqual((a, b), (report["train"], report["test"]))
        file = ROOT / "human_preference.npz"
        self.assertEqual(
            hashlib.sha256(file.read_bytes()).hexdigest(), report["sha256"]
        )
        with np.load(file, allow_pickle=False) as weights:
            self.assertTrue(np.all(weights["w"][768:] == 0))
            x = weights["mu"]
            values = score(np.stack([x, x + weights["w"]]), file)
        self.assertAlmostEqual(values[0], 0)
        self.assertGreater(values[1], 0)
