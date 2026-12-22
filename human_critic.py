"""Score matched screenshots with a trained human-preference head."""

import argparse
import json
from pathlib import Path
import numpy as np


def score(features, weights):
    with np.load(weights, allow_pickle=False) as model:
        mean, w = model["mu"], model["w"]
    if (
        w.shape != (799,)
        or mean.shape != w.shape
        or not np.isfinite(w).all()
        or not np.isfinite(mean).all()
    ):
        raise ValueError("Invalid human preference weights")
    return (features - mean) @ w


if __name__ == "__main__":
    from human_features import features

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--weights", type=Path, default=Path(__file__).with_name("human_preference.npz")
    )
    parser.add_argument("frames", nargs="+", type=Path)
    args = parser.parse_args()
    from PIL import Image

    sizes = set()
    for frame in args.frames:
        with Image.open(frame) as img:
            sizes.add(img.size)
    if len(sizes) > 1:
        parser.error("Compare screenshots with the same viewport dimensions")
    print(
        json.dumps(
            dict(
                zip(
                    map(str, args.frames),
                    score(features(args.frames), args.weights).tolist(),
                )
            ),
            indent=2,
        )
    )
