import json
import os
from pathlib import Path

import numpy as np

import semantic_index as s

c = json.loads((Path.home() / ".unfuckin-slop/config.json").read_bytes())
os.environ.update(
    UNFSLOP_MODEL=c["model"],
    UNFSLOP_ADAPTER=str(Path("design_showcases/Gemma Design/inference").resolve()),
    HF_HUB_OFFLINE="1",
)
orig = json.loads((Path(c["catalog"]) / "components_meta.json").read_bytes())
bench = json.loads(
    Path("design_showcases/Gemma Design/catalog/components_meta.json").read_bytes()
)
known = {r.get("full_prompt") for r in bench}
extra = [r for r in orig if r.get("full_prompt") and r["full_prompt"] not in known]
print("new", len(extra), flush=True)
m = s.load_encoder()
chunks, owners = s.encode_payloads(m, extra, 6)
np.savez(
    ".slop-cache/append-prompts.npz",
    chunks=chunks,
    owners=owners,
    ids=[r["id"] for r in extra],
    fingerprint=s.model_key(),
)
print(chunks.shape)
