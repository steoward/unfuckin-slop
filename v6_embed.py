import json, os
from pathlib import Path
import numpy as np
import semantic_index as s

root = Path(".slop-cache/v6")
cfg = json.loads((Path.home() / ".unfuckin-slop/config.json").read_bytes())
os.environ["UNFSLOP_MODEL"] = cfg["model"]
os.environ["UNFSLOP_LIBRARY_DATA"] = cfg["catalog"]
rows = s.canonical_rows("showcases")
ix = {r["id"]: i for i, r in enumerate(rows)}
ids = [ix[r["id"]] for r in json.loads((root / "split.json").read_bytes())]
z = np.load(Path(cfg["catalog"]) / "showcases_gemma2.npz")
vis = z["visual"]
vectors = np.stack([vis[z["owners"] == i].mean(0) for i in ids])
np.save(root / "v.npy", vectors / np.linalg.norm(vectors, axis=1, keepdims=True))
encoder = s.load_encoder(adapter=False)
qs = [
    " ".join((rows[i].get("description") or rows[i]["title"]).split()[:26]) for i in ids
]
x = encoder.encode_query(
    qs, batch_size=12, normalize_embeddings=True, show_progress_bar=True
)
np.save(root / "x.npy", x)
