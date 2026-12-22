from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import compose_rank
import design_system
import site_audit


class PrincipalTests(unittest.TestCase):
    def test_residual_is_scoped_normalized_and_nonmutating(self):
        x = np.eye(2, compose_rank.semantic.DIM, dtype=np.float32)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "weights.npz"
            np.savez(path, keys=x[:1], values=x[1:])
            y = compose_rank.project_principal(x, path)
            np.testing.assert_allclose(np.linalg.norm(y, axis=1), 1, rtol=1e-6)
            np.testing.assert_array_equal(y[1], x[1])
            self.assertEqual(x[0, 1], 0)
            self.assertGreater(y[0, 1], 0)
            np.savez(path, keys=x[:1], values=x * np.nan)
            with self.assertRaises(ValueError):
                compose_rank.project_principal(x, path)

    def test_mobile_scope(self):
        for q in ("تطبيق جوال لمقهى", "mobile loyalty app"):
            self.assertTrue(design_system.query_requests_mobile(q))
        self.assertFalse(
            design_system.query_requests_mobile("mobile responsive website")
        )

    def test_missing_signature_cannot_pass_on_color_alone(self):
        contract = design_system.extract_design_system(
            dict(
                id="fixture",
                title="Example",
                full_prompt="A true 3D perspective ring with a tilted polaroid",
            )
        )
        snapshot = dict(
            textLength=120, viewport=[1440, 900], bodyBackground="rgb(0,0,0)"
        )
        result = site_audit.evaluate_dom_against_contract(snapshot, contract)
        self.assertIn(
            "missing_reference_feature: perspective_carousel", result["issues"]
        )
        self.assertIn("missing_reference_feature: tilted_photo", result["issues"])
        snapshot["observedFeatures"] = ["perspective_carousel", "tilted_photo"]
        self.assertTrue(
            site_audit.evaluate_dom_against_contract(snapshot, contract)["passed"]
        )

    def test_visual_candidates_are_independent_and_deduplicated(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        index = SimpleNamespace(
            visual=np.array([[0.9, 0], [0.3, 0], [0.8, 0], [0.95, 0]]),
            owners=[0, 0, 1, 2],
            starts=[8, 0, 0, 0],
            asset_indices=[0] * 4,
        )
        designs = [dict(id=k, media=[dict(path=k)]) for k in "abc"]
        with (
            patch.object(
                compose_rank,
                "indexed_catalog",
                return_value=(index, dict(a=0, b=1, c=2)),
            ),
            patch.object(compose_rank.semantic, "load_encoder"),
            patch.object(
                compose_rank, "encode_queries", return_value=np.array([[1.0, 0]])
            ),
            patch.object(
                compose_rank.semantic,
                "verified_media_path",
                side_effect=[ValueError(), True, True],
            ),
        ):
            hits = compose_rank.visual_candidates("request", designs)
        self.assertEqual([(r["id"], r["start"]) for r in hits], [("a", 8), ("b", 0)])

    def test_margin_guard_requires_strong_original(self):
        from compose_plan import prefer_original

        a = [(1, 0, dict(id="a")), (0.7, 0, dict(id="b"))]
        b = [(1, 0, dict(id="b")), (0.98, 0, dict(id="a"))]
        self.assertTrue(prefer_original(a, b))
        self.assertFalse(prefer_original(b, a))
        self.assertFalse(prefer_original(a, a))

    def test_markdown_type_and_motion(self):
        contract = design_system.extract_design_system(
            dict(
                id="demo",
                title="Demo",
                full_prompt="**Example Serif Italic** 400/500. The loop crossfades. Entrance. Hidden for reduced motion.",
            )
        )
        self.assertEqual(contract["typography"]["font_families"], ["Example Serif"])
        self.assertIn("video_crossfade", contract["motion_choreography"]["mechanics"])
