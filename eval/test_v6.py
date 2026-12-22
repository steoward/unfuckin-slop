import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import numpy as np
import compose_rank
import v6_critic


class V6Tests(unittest.TestCase):
    def test_video_level_then_frame_level(self):
        v = np.eye(2, 768, dtype="float32")
        idx = SimpleNamespace(text=v, visual=v[[1, 0, 1]], owners=np.array([0, 0, 1]))
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "v6.npz"
            np.savez(
                path,
                qmean=np.zeros(768),
                vmean=np.zeros(768),
                projection=np.zeros((768, 768)),
            )
            scores, order = compose_rank.visual_scores(idx, v[0], path)
            self.assertEqual(order.tolist(), [1, 0, 2])
            self.assertAlmostEqual(scores[0], 2**-0.5, places=5)

    def test_still_and_static_clip(self):
        blank = np.zeros((96, 128, 3), dtype="uint8")
        self.assertEqual(v6_critic.spatial(blank).shape, (31,))
        self.assertTrue(np.isfinite(v6_critic.motion(np.stack([blank] * 10))).all())
