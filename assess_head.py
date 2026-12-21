import json
import sys
from pathlib import Path

import numpy as np

from semantic_index import document_text

parent = Path("design_showcases/Gemma Design")
features = Path(".slop-cache/design-head-features")
folder = Path(".slop-cache") / sys.argv[1]
w = np.load(folder / "design_head.npz")
result = {}
for pool in ("components", "showcases"):
    docs = json.loads((parent / "catalog" / (pool + "_meta.json")).read_bytes())
    b = np.load(features / (pool + ".npz"))
    views = [b[t] for t in ("doc", "lead", "full")]
    views.append(np.load(features / (pool + "-summary.npy")))
    lines = [document_text(r).splitlines() for r in docs]
    length = np.array([int(len(t) >= 3 and len(t[2].split()) > 32) for t in lines])
    weights = w["mix"][length]
    d = sum(x * weights[:, j : j + 1] for j, x in enumerate(views))
    d += d @ w["projection"]
    d /= np.linalg.norm(d, axis=1, keepdims=True)
    np.save(folder / (pool + ".npy"), d)
    result[pool] = {}
    baseline = json.loads((parent / "evaluation.json").read_bytes())[pool]["base"]
    for k in b.files:
        if not k.startswith("test_") or k.endswith("_ids"):
            continue
        key = "legacy_test" if k == "test_legacy" else k[5:]
        order = np.argsort(-(b[k] @ d.T), axis=1, kind="stable")
        rank = 1 + (order == b[k + "_ids"][:, None]).argmax(1)
        scores = {
            "n": len(rank),
            "top1": float((rank == 1).mean()),
            "top5": float((rank <= 5).mean()),
            "mrr": float(np.mean(1 / rank)),
        }
        result[pool][key] = scores
        print(
            pool,
            key,
            scores,
            "failed",
            [m for m in ("top1", "top5", "mrr") if scores[m] <= baseline[key][m]],
        )
(folder / "evaluation.json").write_text(json.dumps(result, indent=2))
