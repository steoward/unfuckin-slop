"""Calista comparison data only, pinned to a public repository commit."""

import csv, io, os, json, sys, random
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from urllib.request import urlopen
import numpy as np
from PIL import Image
from v6_critic import spatial

REV = "b45fb864e819425f5dbf43023c7c2000484b8822"
URL = f"https://raw.githubusercontent.com/calista-ai/website-aesthetics-datasets/{REV}/comparison-based-dataset/"


def split():
    ids = list(range(100))
    random.Random(62026).shuffle(ids)
    return sorted(ids[:70]), sorted(ids[70:])


def fetch(root):
    root.mkdir(parents=True, exist_ok=True)

    def download(name):
        path = root / Path(name).name
        if path.exists():
            return
        for attempt in range(4):
            try:
                with urlopen(URL + name, timeout=45) as f:
                    raw = f.read()
                if name.endswith(".png"):
                    Image.open(io.BytesIO(raw)).verify()
                path.write_bytes(raw)
                return
            except OSError:
                if attempt == 3:
                    raise

    with ThreadPoolExecutor(6) as pool:
        list(
            pool.map(
                download,
                ["data/comparisons.csv", "images/website_data.json"]
                + [f"images/{i}.png" for i in range(100)],
            )
        )


def features(paths):
    import semantic_index as s

    path = Path.home() / ".unfuckin-slop/config.json"
    if path.exists():
        cfg = json.loads(path.read_bytes())
        if cfg.get("model"):
            os.environ.setdefault("UNFSLOP_MODEL", cfg["model"])
    model = s.load_encoder(vision=True, adapter=False)
    result = []
    for i, path in enumerate(paths):
        with Image.open(path) as src:
            img = src.convert("RGB")
        desc = spatial(np.array(img.resize((128, 96))))
        img.thumbnail((512, 512))
        v = model.encode(
            {"image": img}, normalize_embeddings=True, show_progress_bar=False
        )
        result.append(np.r_[v, desc])
        if i % 10 == 0:
            print("encoded", i, flush=True, file=sys.stderr)
    return np.stack(result)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    if sys.argv[2] == "fetch":
        fetch(root)
    else:
        paths = [root / f"{i}.png" for i in range(100)]
        np.save(root / "features.npy", features(paths))
