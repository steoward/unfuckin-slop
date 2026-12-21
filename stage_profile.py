"""Stage a new profile with the existing visual index and source archives."""

import hashlib
import json
import os
import shutil
from pathlib import Path

import numpy as np

import semantic_index as s


def get(p):
    return json.loads(p.read_bytes())


def write(p, obj):
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8")


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


prior = Path.home() / ".unfuckin-slop/config.json"
settings = get(prior)
if settings.get("adapter"):
    raise ValueError("Stage against the original verified base configuration")
active = Path(settings["catalog"])
parent = Path("design_showcases/Gemma Design")
cache = Path(".slop-cache")
features = cache / "design-head-features"
trained = cache / "gemma-design-v5"
profile = Path("design_showcases/Gemma Design v5").resolve()
catalog = profile / "catalog"
adapter = profile / "inference"
adapter.mkdir(parents=True, exist_ok=True)
catalog.mkdir(exist_ok=True)
for path in (parent / "inference").iterdir():
    shutil.copyfile(path, adapter / path.name)
shutil.copyfile(trained / "design_head.npz", adapter / "design_head.npz")
shutil.copyfile(trained / "development.json", profile / "development.json")
for name in ("sources", "prompts"):
    shutil.copytree(active / name, catalog / name, dirs_exist_ok=True)
os.environ.update(
    UNFSLOP_MODEL=settings["model"],
    UNFSLOP_ADAPTER=str(adapter),
    UNFSLOP_LIBRARY_DATA=str(active),
    UNFSLOP_INDEX_ROOT=settings["index-root"],
)
head = s.DesignEncoder(None, adapter / "design_head.npz")
verification = get(parent / "evaluation.json")
report = dict(
    name="Gemma Design",
    version=5,
    fingerprint=s.model_key(),
    adapter_sha256={p.name: sha(p) for p in adapter.iterdir()},
)
for pool in ["components", "showcases"]:
    old = s.canonical_rows(pool)
    base = s.open_index(pool, adapter=False, allow_appended=True)
    file = pool + "_meta.json"
    docs = get(parent / "catalog" / file)
    target = old + [r for r in docs if r["id"].startswith("gd-")]
    old_index = parent / "catalog" / (pool + "_gemma2.npz")
    if (
        sha(old_index) != verification["files"][old_index.name]
        or sha(parent / "catalog" / file) != verification["files"][file]
    ):
        raise ValueError("Changed parent catalog")
    bench = np.load(trained / (pool + ".npy"))
    by_text = {s.document_text(r): i for i, r in enumerate(docs)}
    by_prompt = {
        r["full_prompt"]: i for i, r in enumerate(docs) if r.get("full_prompt")
    }
    ext = np.load(features / (pool + "-extra.npz"))
    more = get(cache / "catalog-extra.json")[pool]
    by_extra = {t: i for i, t in enumerate(more)}
    vec = head.project(
        [head.fields(t)[2] for t in more],
        ext["doc"],
        ext["lead"],
        ext["full"],
        ext["summary"],
    )
    text = np.stack(
        [
            bench[by_text[t]] if t in by_text else vec[by_extra[t]]
            for t in map(s.document_text, target)
        ]
    )
    s.validate_embeddings(text, len(target))
    with np.load(old_index) as index, np.load(cache / "append-prompts.npz") as add:
        assert (
            str(add["fingerprint"])
            == verification["fingerprint"]
            == str(index["model"])
        )
        chunks = []
        owners = []
        old_owners = index["chunk_owners"]
        old_chunks = index["chunks"]
        for i, row in enumerate(target):
            body = row.get("full_prompt")
            if not body:
                continue
            if body in by_prompt:
                selected = old_chunks[old_owners == by_prompt[body]]
            else:
                pos = add["ids"].tolist().index(row["id"])
                selected = add["chunks"][add["owners"] == pos]
            if not len(selected):
                raise ValueError(row["id"])
            chunks.append(selected)
            owners.extend([i] * len(selected))
    write(catalog / file, target)
    path = catalog / (pool + "_gemma2.npz")
    s.save_index(
        path,
        version=s.INDEX_VERSION,
        model=s.model_key(),
        corpus=s.index_digest(target),
        text=text,
        chunks=np.concatenate(chunks),
        chunk_owners=owners,
        visual=base.visual,
        owners=base.owners,
        starts=base.starts,
        asset_indices=base.asset_indices,
        visual_coverage="all_local_media",
    )
    report[pool] = dict(
        records=len(target),
        visual_windows=len(base.visual),
        chunks=len(owners),
        index_sha256=sha(path),
        catalog_sha256=sha(catalog / file),
    )
    print(pool, report[pool], flush=True)
settings.update(catalog=str(catalog), adapter=str(adapter))
settings["index-root"] = str(catalog)
release = get(trained / "release.json")
if (
    not release["passed"]
    or release["fingerprint"] != s.model_key()
    or release["adapter_sha256"] != report["adapter_sha256"]
):
    raise ValueError("Release check failed")
write(profile / "release.json", release)
write(profile / "config.json", settings)
write(profile / "profile.json", report)
print(report["fingerprint"])
