"""Train a pooling and projection head on the Gemma Design encoder."""

import json
import os
import random
from pathlib import Path

import modal

from modal_design import digest, split, validate_name
from modal_gemma2 import GPU, ROOT, image, volume

app = modal.App("gemma-design-head")
image = image.add_local_python_source("modal_gemma2", "modal_design")
V2 = ROOT / "runs/gemma-design-dec21-v2"
OLD = ROOT / "runs/eg2-full-dec10"
INPUT = ROOT / "inputs/eg2-full-dec10"
MOUNT = {str(ROOT): volume}


def get(path):
    return json.loads(path.read_bytes())


def read_cases():
    dev = [
        s.split("|")
        for s in Path("gemma_design/dev.txt").read_text("utf8").splitlines()
    ]
    unseen = [
        s.split("|")
        for s in Path("gemma_design/unseen.txt").read_text("utf8").splitlines()
    ]
    resources = get(Path("gemma_design/test.json"))
    return dev, unseen, resources


def inputs(pool, tasks):
    from training_archive import reference_query

    rng = random.Random(64)
    rows = get(V2 / "catalog" / (pool + "_meta.json"))
    ids = {r["id"]: i for i, r in enumerate(rows)}
    train_ids = set(get(INPUT / "catalog/training-splits.json")["splits"]["train"])
    legacy = get(OLD / (pool + "-holdout.json"))["queries"]
    cases = {
        part + "_legacy": [
            (ids[r["id"]], r["query"]) for r in legacy if r["split"] == part
        ]
        for part in ("dev", "test")
    }
    train = []
    for i, r in enumerate(rows):
        if r["id"] in train_ids:
            words = (r.get("description") or "").split()
            q = (
                " ".join(words[: rng.randint(10, 34)])
                if len(words) >= 6
                else reference_query(r)
            )
            train.append((i, q))
    if pool == "components":
        records = get(V2 / "train.json")
        new, held = split(records)
        by_name = {r["title"]: r for r in records}
        dev, unseen, resources = tasks
        for r in new:
            train.extend((ids[r["id"]], q) for q in r["queries"])
        for j, lang in enumerate(["ar", "en"], 1):
            cases["test_resources_" + lang] = [
                (ids[k], r[lang]) for k, r in resources.items()
            ]
            cases["test_unseen_" + lang] = [(ids[r[0]], r[j]) for r in unseen]
            cases["dev_extra_" + lang] = [(ids[by_name[r[0]]["id"]], r[j]) for r in dev]
        assert not {r[1] for r in train}.intersection(
            q for k in cases for _, q in cases[k] if "legacy" not in k
        )
    assert not {i for i, _ in train}.intersection(
        i for k in cases if k.endswith("legacy") or "unseen" in k for i, _ in cases[k]
    )
    return rows, dict(train=train, **cases)


@app.function(image=image, gpu=GPU, volumes=MOUNT, timeout=1500, cpu=6, memory=32768)
def cache_features(tasks):
    import numpy as np

    from semantic_index import document_text, load_encoder, model_key

    volume.reload()
    os.environ.update(
        UNFSLOP_DEVICE="cuda", UNFSLOP_ADAPTER=str(V2 / "inference"), HF_HUB_OFFLINE="1"
    )
    target = ROOT / "runs/design-head-features"
    target.mkdir(exist_ok=True)
    model = load_encoder()
    assert model_key() == get(V2 / "evaluation.json")["fingerprint"]

    def encode(texts):
        return model.encode_query(
            texts, normalize_embeddings=True, show_progress_bar=False, batch_size=64
        )

    for pool in ("showcases", "components"):
        rows, cases = inputs(pool, tasks)
        texts = [document_text(r) for r in rows]
        features = {}
        with np.load(V2 / "catalog" / (pool + "_gemma2.npz")) as data:
            features["doc"] = data["text"]
        for name, values in [
            (
                "lead",
                [
                    " ".join(t.splitlines()[2].split()[:32])
                    if len(t.splitlines()) >= 3
                    else t
                    for t in texts
                ],
            ),
            ("full", texts),
        ]:
            print(pool, name, len(values), flush=True)
            features[name] = encode(values)
        for key, pairs in cases.items():
            print(pool, key, len(pairs), flush=True)
            features[key] = encode([q for i, q in pairs])
            features[key + "_ids"] = np.array([i for i, q in pairs])
        np.savez(target / (pool + ".npz"), **features)
        volume.commit()
    return "Cached"


@app.local_entrypoint()
def cache():
    print(cache_features.remote(read_cases()))


def summary(text):
    lines = text.splitlines()
    if len(lines) < 3:
        return text
    words = lines[2].split()
    if len(words) > 32:
        return " ".join(words[:16])
    return lines[0].split(" · ")[0] + ". " + lines[2]


@app.function(image=image, gpu=GPU, volumes=MOUNT, timeout=1500, cpu=6, memory=32768)
def fit_context(run: str, examples: dict):
    import numpy as np
    import torch
    import torch.nn.functional as F

    from semantic_index import document_text, load_encoder

    volume.reload()
    validate_name(run)
    os.environ.update(
        UNFSLOP_DEVICE="cuda", UNFSLOP_ADAPTER=str(V2 / "inference"), HF_HUB_OFFLINE="1"
    )
    model = load_encoder()
    folder = ROOT / "runs" / run
    folder.mkdir(exist_ok=False)
    bank = {}
    feature_dir = ROOT / "runs/design-head-features"
    for pool in ("components", "showcases"):
        with np.load(feature_dir / (pool + ".npz")) as a:
            b = bank[pool] = {
                k: torch.from_numpy(a[k]).cuda()
                for k in a.files
                if not k.startswith("test")
            }
        texts = [document_text(r) for r in get(V2 / "catalog" / (pool + "_meta.json"))]
        path = feature_dir / (pool + "-summary.npy")
        if not path.exists():
            encoded = model.encode_query(
                [summary(t) for t in texts],
                normalize_embeddings=True,
                show_progress_bar=False,
                batch_size=64,
            )
            np.save(path, encoded)
            volume.commit()
        b["summary"] = torch.from_numpy(np.load(path)).cuda()
        b["long"] = torch.tensor(
            [
                len(t.splitlines()) >= 3 and len(t.splitlines()[2].split()) > 32
                for t in texts
            ],
            device="cuda",
        ).long()
        b["views"] = torch.stack([b["doc"], b["lead"], b["full"], b["summary"]], dim=1)
    b = bank["components"]
    rows = get(V2 / "catalog/components_meta.json")
    labels = {r["title"]: i for i, r in enumerate(rows)}
    indices = [labels[t] for t in examples]
    if not set(indices) <= set(b["train_ids"].tolist()):
        raise ValueError("Paraphrases require a training ID")
    extra = model.encode_query(
        list(examples.values()),
        normalize_embeddings=True,
        show_progress_bar=False,
        batch_size=64,
        convert_to_tensor=True,
    ).float()
    b["train"] = torch.cat([b["train"], extra.repeat(5, 1)])
    b["train_ids"] = torch.cat(
        [b["train_ids"], torch.tensor(indices * 5, device="cuda")]
    )

    def project(views, long, w, res):
        mix = w.softmax(1)[long]
        d = (views * mix[:, :, None]).sum(1)
        return F.normalize(d + d @ res)

    def validate():
        scores = {}
        for pool, b in bank.items():
            docs = project(b["views"], b["long"], w, res)
            for k in b:
                if k.startswith("dev") and not k.endswith("_ids"):
                    order = (b[k] @ docs.T).argsort(descending=True, stable=True)
                    ranks = (order == b[k + "_ids"][:, None]).int().argmax(1) + 1
                    scores[pool + "_" + k] = [
                        round(t.item(), 6)
                        for t in (
                            (ranks == 1).float().mean(),
                            (ranks <= 5).float().mean(),
                            (1 / ranks).mean(),
                        )
                    ]
        return scores

    pieces = []
    offset = 0
    for b in bank.values():
        ids, inv = b["train_ids"].unique(return_inverse=True)
        pieces.append((b["views"][ids], b["long"][ids], b["train"], inv + offset))
        offset += len(ids)
    v, length, q, y = [torch.cat(items) for items in zip(*pieces)]
    best = -1
    trials = []
    for short in (
        (0.36, 0.20, 0.08, 0.36),
        (0.53, 0.16, 0.10, 0.21),
        (0.24, 0.15, 0.11, 0.50),
    ):
        for long in ((0.18, 0.38, 0.06, 0.38), (0.22, 0.32, 0.08, 0.38)):
            for lr in (0.0005, 0.001, 0.002):
                torch.manual_seed(902)
                w = torch.tensor([short, long], device="cuda").log().requires_grad_()
                res = torch.zeros((768, 768), device="cuda", requires_grad=True)
                opt = torch.optim.AdamW(
                    [{"params": [w], "lr": 0.008}, {"params": [res], "lr": lr}]
                )
                for epoch in range(1, 3):
                    for idx in torch.randperm(len(q), device="cuda").split(256):
                        opt.zero_grad()
                        docs = project(v, length, w, res)
                        loss = (
                            F.cross_entropy(48 * q[idx] @ docs.T, y[idx])
                            + 0.25 * res.square().sum() / 768
                        )
                        loss.backward()
                        torch.nn.utils.clip_grad_norm_(
                            [w, res], 1, error_if_nonfinite=True
                        )
                        opt.step()
                    with torch.no_grad():
                        scores = validate()
                        utility = float(
                            np.mean(
                                [
                                    0.25 * a + 0.55 * b + 0.20 * c
                                    for a, b, c in scores.values()
                                ]
                            )
                        )
                        entry = dict(
                            scores=scores,
                            utility=utility,
                            lr=lr,
                            epoch=epoch,
                            norm=res.norm().item(),
                            weights=w.softmax(1).tolist(),
                            loss=loss.item(),
                        )
                        trials.append(entry)
                        if utility > best:
                            selected = entry
                            best = utility
                            np.savez(
                                folder / "design_head.npz",
                                mix=w.softmax(1).cpu().numpy(),
                                projection=res.cpu().numpy(),
                            )
                            print(entry, flush=True)
    report = dict(
        selected=selected,
        trials=trials,
        training_pairs=len(q),
        training_documents=len(v),
    )
    (folder / "development.json").write_text(json.dumps(report, indent=2))
    volume.commit()
    return selected


@app.local_entrypoint()
def context(run: str):
    examples = {}
    for file, site in [("english", "reactbits.dev"), ("english-bencho", "bencho.dev")]:
        for line in (
            Path("gemma_design/" + file + ".txt").read_text("utf8").splitlines()
        ):
            title, q = line.split("|")
            examples[title + " · " + site] = q
    print(fit_context.remote(run, examples))


@app.function(image=image, gpu=GPU, volumes=MOUNT, timeout=600, cpu=4, memory=16384)
def extra_features(extra):
    import numpy as np

    from semantic_index import load_encoder, model_key

    volume.reload()
    os.environ.update(
        UNFSLOP_DEVICE="cuda", UNFSLOP_ADAPTER=str(V2 / "inference"), HF_HUB_OFFLINE="1"
    )
    model = load_encoder()
    assert model_key() == get(V2 / "evaluation.json")["fingerprint"]
    dst = ROOT / "runs/design-head-features"
    for pool, texts in extra.items():
        lead = [
            " ".join(t.splitlines()[2].split()[:32]) if len(t.splitlines()) >= 3 else t
            for t in texts
        ]
        items = {"full": texts, "lead": lead, "summary": [summary(t) for t in texts]}
        feats = {
            k: model.encode_query(
                v, normalize_embeddings=True, show_progress_bar=False, batch_size=48
            )
            for k, v in items.items()
        }
        feats["doc"] = model.encode_document(
            texts, normalize_embeddings=True, show_progress_bar=False, batch_size=48
        )
        np.savez(dst / (pool + "-extra.npz"), **feats)
        volume.commit()


@app.local_entrypoint()
def supplement():
    extra_features.remote(get(Path(".slop-cache/catalog-extra.json")))


@app.function(image=image, gpu=GPU, volumes=MOUNT, timeout=1800, cpu=8, memory=32768)
def verify_release(run: str, tasks):
    import shutil

    from modal_design import evaluate
    from semantic_index import load_encoder, model_key

    validate_name(run)
    volume.reload()
    out = ROOT / "runs" / run
    deployed = out / "inference"
    deployed.mkdir(exist_ok=True)
    for name, sha in get(V2 / "evaluation.json")["adapter_sha256"].items():
        path = V2 / "inference" / name
        if digest(path) != sha:
            raise ValueError("LoRA mismatch")
        shutil.copyfile(path, deployed / name)
    shutil.copyfile(out / "design_head.npz", deployed / "design_head.npz")
    os.environ.update(
        UNFSLOP_DEVICE="cuda", UNFSLOP_ADAPTER=str(deployed), HF_HUB_OFFLINE="1"
    )
    report = {
        "fingerprint": model_key(),
        "adapter_sha256": {f.name: digest(f) for f in deployed.iterdir()},
    }
    volume.commit()
    for pool in ("components", "showcases"):
        rows, allcases = inputs(pool, tasks)
        cases = {
            ("legacy_test" if k == "test_legacy" else k[5:]): [
                (rows[i]["id"], q) for i, q in v
            ]
            for k, v in allcases.items()
            if k.startswith("test_")
        }
        report[pool] = {"records": len(rows)}
        for name in ("base", "Gemma Design"):
            print(pool, name, flush=True)
            model = load_encoder(adapter=name != "base")
            report[pool][name] = evaluate(model, rows, cases)
    report["passed"] = all(
        report[p]["Gemma Design"][k][metric] > ref[metric]
        for p in ("components", "showcases")
        for k, ref in report[p]["base"].items()
        for metric in ("top1", "top5", "mrr")
    )
    (out / "release.json").write_text(json.dumps(report, indent=2))
    volume.commit()
    return report


@app.local_entrypoint()
def verify(run: str):
    print(verify_release.remote(run, read_cases()))
