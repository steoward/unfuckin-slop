"""Prepare disjoint visual families before fitting any V6 weights."""

import hashlib, json, subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np


def sample(record):
    path = Path(record["path"])
    if hashlib.sha256(path.read_bytes()).hexdigest() != record["sha"]:
        raise ValueError(path)
    args = [
        "ffmpeg",
        "-loglevel",
        "error",
        "-threads",
        "1",
        "-i",
        str(path),
        "-an",
        "-vf",
        "fps=5,scale=128:96",
        "-frames:v",
        "20",
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "-",
    ]
    buf = subprocess.run(args, capture_output=True, timeout=60, check=True).stdout
    return np.frombuffer(buf, np.uint8).reshape(-1, 96, 128, 3)


if __name__ == "__main__":
    config = json.loads((Path.home() / ".unfuckin-slop/config.json").read_bytes())
    root = Path(config["catalog"])
    data = json.loads((root / "showcases_meta.json").read_bytes())
    idx = np.load(root / "showcases_gemma2.npz")
    records = []
    for owner in np.unique(idx["owners"]):
        row = data[owner]
        slot = np.where(idx["owners"] == owner)[0][0]
        media = row["media"][idx["asset_indices"][slot]]
        if media["kind"] != "video":
            continue
        family = row.get("category")
        split = (
            "test"
            if family in {"3D & Spatial", "Ecommerce", "Fashion", "Loyalty App"}
            or "coffee" in row["id"]
            else "train"
        )
        records.append(
            dict(
                id=row["id"],
                family=family,
                split=split,
                path=str(Path(config["media-root"]) / media["path"]),
                sha=media["sha256"],
            )
        )
    seen = set()
    ordered = []
    for r in sorted(records, key=lambda r: r["split"] != "test"):
        if r["sha"] in seen:
            continue
        seen.add(r["sha"])
        ordered.append(r)
    out = Path(".slop-cache/v6")
    out.mkdir(parents=True,exist_ok=True)
    (out / "split.json").write_text(json.dumps(ordered, indent=2))
    with ThreadPoolExecutor(4) as pool:
        for i, video in enumerate(pool.map(sample, ordered)):
            if len(video) >= 8:
                np.save(out / f"{i}.npy", video)
            if i % 30 == 0:
                print(i, len(ordered), flush=True)
