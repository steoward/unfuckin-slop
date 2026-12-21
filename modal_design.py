"""Continue the private Unfuckin-Slop LoRA and export a versioned Gemma Design catalog."""

import hashlib
import json
import os
import random
from pathlib import Path
from tempfile import TemporaryDirectory

import modal

from modal_gemma2 import GPU, ROOT, image, validate_name, volume, write_scaled_adapter

app = modal.App("gemma-design")
image = image.add_local_python_source("modal_gemma2")
PARENT = "eg2-full-dec10"
CHECKPOINT = "step-00001242"
SEED = 735


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def catalog_row(row):
    return {k: v for k, v in row.items() if k not in {"queries", "excerpt", "origin"}}


def split(rows):
    # Keep resource tasks in training. Hold out whole component records by stable id.
    train, held = [], []
    for row in rows:
        unseen = (
            row["category"] != "Design resource" and int(row["id"][-6:], 16) % 10 == 0
        )
        (held if unseen else train).append(row)
    return train, held


def evaluate(model, rows, cases):
    import numpy as np

    from semantic_index import document_text

    model.eval()
    docs = model.encode_document(
        [document_text(r) for r in rows],
        batch_size=64,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    labels = {r["id"]: i for i, r in enumerate(rows)}
    scores = {}
    for name, pairs in cases.items():
        vec = model.encode_query(
            [q for _, q in pairs],
            batch_size=64,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        order = np.argsort(-(vec @ docs.T), axis=1, kind="stable")
        targets = np.array([labels[key] for key, _ in pairs])
        rank = 1 + (order == targets[:, None]).argmax(axis=1)
        scores[name] = {
            "n": len(pairs),
            "top1": float(np.mean(rank == 1)),
            "top5": float(np.mean(rank <= 5)),
            "mrr": float(np.mean(1 / rank)),
        }
    print(scores, flush=True)
    return scores


@app.function(
    image=image,
    gpu=GPU,
    volumes={str(ROOT): volume},
    timeout=1800,
    cpu=6,
    memory=32768,
    max_containers=1,
)
def fit(run: str, corpus: bytes, questions: dict):
    import torch

    from semantic_index import REVISION, document_text, load_encoder
    from train_gemma2 import encode

    validate_name(run)
    volume.reload()
    os.environ.update(UNFSLOP_DEVICE="cuda", HF_HUB_OFFLINE="1")
    out = ROOT / "runs" / run
    parent = ROOT / "runs" / PARENT / "checkpoints" / CHECKPOINT
    proof = json.loads((parent / "coverage.json").read_text())
    assert proof["base_model_revision"] == REVISION
    for file, sha in proof["adapter_sha256"].items():
        if digest(parent / file) != sha:
            raise ValueError("Parent weights do not match training record")
    rows = json.loads(corpus)
    train, held = split(rows)
    cases = {
        lang: [(key, pair[lang]) for key, pair in questions.items()]
        for lang in ("ar", "en")
    }
    cases["unseen"] = [(r["id"], r["queries"][0]) for r in held]
    if set(q for pairs in cases.values() for _, q in pairs) & set(
        q for r in train for q in r["queries"]
    ):
        raise ValueError("Repeated evaluation query")
    torch.manual_seed(SEED)
    rng = random.Random(SEED)
    model = load_encoder(adapter=False, fresh=True)
    print("base", flush=True)
    scores = {"base": evaluate(model, rows, cases)}
    pairs = []
    for row in train:
        doc = document_text(row)
        repeat = 4 if row["category"] == "Design resource" else 1
        pairs.extend([(row["id"], q, doc, None) for q in row["queries"]] * repeat)
        if row["excerpt"]:
            pairs.append((row["id"], row["queries"][0], row["excerpt"], None))
    # Fix the pre-training geometry as a teacher. Only train-split docs are distractors.
    source = ROOT / "inputs" / PARENT / "catalog"
    ids = set(
        json.loads((source / "training-splits.json").read_text())["splits"]["train"]
    )
    prior = json.loads((source / "components_meta.json").read_text())
    negatives = rng.sample([document_text(r) for r in prior if r["id"] in ids], 768)

    def cache_vectors(values, encoder):
        texts = list(dict.fromkeys(values))
        vectors = encoder(
            texts,
            batch_size=64,
            normalize_embeddings=True,
            show_progress_bar=False,
            convert_to_tensor=True,
        ).float()
        return dict(zip(texts, vectors))

    targets = cache_vectors([p[2] for p in pairs] + negatives, model.encode_document)
    anchors = cache_vectors([p[1] for p in pairs], model.encode_query)
    memory = torch.stack([targets[t] for t in negatives])
    model.load_adapter(str(parent), adapter_name="previous")
    print("parent", flush=True)
    scores["parent"] = evaluate(model, rows, cases)
    model.delete_adapter("previous")
    with TemporaryDirectory() as temp:
        scaled = Path(temp) / "start"
        write_scaled_adapter(parent, scaled, 0.03)
        model.load_adapter(str(scaled), is_trainable=True)
    model.train()
    weights = {k: p for k, p in model.named_parameters() if p.requires_grad}
    if not weights or any("lora_" not in k for k in weights):
        raise ValueError("Unexpected trainable parameters")
    initial = {k: p.detach().float().clone() for k, p in weights.items()}
    optimizer = torch.optim.AdamW(weights.values(), lr=0.00006)
    rng.shuffle(pairs)
    losses = []
    for start in range(0, len(pairs), 24):
        batch = pairs[start : start + 24]
        optimizer.zero_grad(set_to_none=True)
        keys, queries, docs, _ = zip(*batch)
        query = encode(model, list(queries), model.prompts["query"])
        doc = encode(model, list(docs), model.prompts["document"])
        same = torch.tensor(
            [
                [i != j and a == b for i, a in enumerate(keys)]
                for j, b in enumerate(keys)
            ],
            device=model.device,
        )
        similarities = (query @ doc.T).masked_fill(same, -torch.inf)
        # Mix in prior catalog examples without backpropagating into the teacher.
        logits = torch.cat([similarities, query @ memory.T], dim=1) * 25
        loss = torch.nn.functional.cross_entropy(
            logits, torch.arange(len(batch), device=model.device)
        )
        anchor = torch.stack([anchors[q] for q in queries])
        target = torch.stack([targets[d] for d in docs])
        loss = (
            loss
            + 1.5 * (query - anchor).square().sum(1).mean()
            + 3 * (doc - target).square().sum(1).mean()
        )
        loss.backward()
        torch.nn.utils.clip_grad_norm_(weights.values(), 1.0, error_if_nonfinite=True)
        optimizer.step()
        losses.append(loss.item())
        if len(losses) % 10 == 1:
            print(len(losses), losses[-1], flush=True)
    delta = (
        sum(
            (p.detach().float() - initial[k]).square().sum().item()
            for k, p in weights.items()
        )
        ** 0.5
    )
    if not delta > 0:
        raise ValueError("No weight change")
    out.mkdir(parents=True, exist_ok=False)
    model[0].model.save_pretrained(out / "adapter")
    (out / "train.json").write_bytes(corpus)
    volume.commit()
    final = load_encoder(adapter=False, fresh=True)
    final.load_adapter(str(out / "adapter"))
    scores["Gemma Design"] = evaluate(final, rows, cases)
    report = dict(
        name="Gemma Design",
        parent=str(parent),
        revision=REVISION,
        seed=SEED,
        parent_scale=0.03,
        lr=0.00006,
        steps=len(losses),
        pairs=len(pairs),
        losses=losses,
        train_records=len(train),
        held_records=len(held),
        code_pairs=sum(bool(r["excerpt"]) for r in train),
        parameters=sum(p.numel() for p in weights.values()),
        tensors=len(weights),
        delta_l2=delta,
        corpus_sha256=digest(out / "train.json"),
        scores=scores,
        adapter_sha256={
            p.name: digest(p) for p in (out / "adapter").iterdir() if p.is_file()
        },
    )
    (out / "report.json").write_text(json.dumps(report, indent=2))
    volume.commit()
    return report


@app.local_entrypoint()
def main(run: str, data: str = ".slop-cache/balanced.json"):
    validate_name(run)
    tests = json.loads(Path("gemma_design/test.json").read_text("utf8"))
    print(fit.remote(run, Path(data).read_bytes(), tests))


@app.function(
    image=image,
    gpu=GPU,
    volumes={str(ROOT): volume},
    timeout=2400,
    cpu=8,
    memory=32768,
    max_containers=1,
)
def export(run: str, unseen: list, tasks: dict):
    from semantic_index import build_index, load_encoder, model_key, open_index

    validate_name(run)
    volume.reload()
    out = ROOT / "runs" / run
    report = json.loads((out / "report.json").read_text())
    rows = json.loads((out / "train.json").read_text())
    if digest(out / "train.json") != report["corpus_sha256"]:
        raise ValueError("Corpus changed")
    held_ids = {r["id"] for r in split(rows)[1]}
    if not all(i in held_ids for i, ar, en in unseen):
        raise ValueError("Expected held out IDs")
    source = ROOT / "inputs" / PARENT
    catalog = out / "catalog"
    catalog.mkdir(exist_ok=True)
    os.environ.update(
        UNFSLOP_DEVICE="cuda",
        UNFSLOP_LIBRARY_DATA=str(catalog),
        UNFSLOP_MEDIA_ROOT=str(source / "media"),
        HF_HUB_OFFLINE="1",
    )
    # Transformers can collapse the language-only target list to q_proj/v_proj.
    # Restore the exact trained layers so the vision tower remains untouched.
    import shutil

    parent = Path(report["parent"])
    deployed = out / "inference"
    deployed.mkdir(exist_ok=True)
    for file, sha in report["adapter_sha256"].items():
        path = out / "adapter" / file
        if digest(path) != sha:
            raise ValueError("Unexpected adapter change")
        shutil.copyfile(path, deployed / file)
    config = deployed / "adapter_config.json"
    params = json.loads(config.read_text())
    src = json.loads((parent / config.name).read_text())
    targets = src["target_modules"]
    if len(targets) * 2 != report["tensors"] or not all(
        t.startswith("language_model.") for t in targets
    ):
        raise ValueError("Unexpected parent targets")
    params["target_modules"] = sorted(targets)
    config.write_text(json.dumps(params, indent=2))
    volume.commit()
    models = {"base": None, "parent": Path(report["parent"]), "Gemma Design": deployed}
    results = {"adapter_sha256": {p.name: digest(p) for p in deployed.iterdir()}}
    for pool in ("components", "showcases"):
        file = pool + "_meta.json"
        old = json.loads((source / "catalog" / file).read_text())
        legacy = json.loads(
            (ROOT / "runs" / PARENT / (pool + "-holdout.json")).read_text()
        )
        cases = {
            "legacy_test": [
                (q["id"], q["query"]) for q in legacy["queries"] if q["split"] == "test"
            ]
        }
        full = old.copy()
        if pool == "components":
            full.extend(catalog_row(r) for r in rows)
            for n, lang in enumerate(("ar", "en"), 1):
                cases["unseen_" + lang] = [(r[0], r[n]) for r in unseen]
                cases["resources_" + lang] = [
                    (key, item[lang]) for key, item in tasks.items()
                ]
        (catalog / file).write_text(json.dumps(full, ensure_ascii=False))
        results[pool] = {"records": len(full)}
        for name, path in models.items():
            if path:
                os.environ["UNFSLOP_ADAPTER"] = str(path)
            else:
                os.environ.pop("UNFSLOP_ADAPTER", None)
            print("Evaluating", pool, name, flush=True)
            model = load_encoder()
            results[pool][name] = evaluate(model, full, cases)
        (out / "evaluation.json").write_text(json.dumps(results, indent=2))
        volume.commit()
        build_index(pool, 32)
        index = open_index(pool)
        print("Index verified", pool, len(index.text), len(index.visual), flush=True)
        volume.commit()
    results["fingerprint"] = model_key()
    results["files"] = {p.name: digest(p) for p in catalog.iterdir() if p.is_file()}
    (out / "evaluation.json").write_text(json.dumps(results, indent=2))
    volume.commit()
    return results


@app.local_entrypoint()
def publish_local(run: str):
    tests = json.loads(Path("gemma_design/test.json").read_text("utf8"))
    unseen = [
        line.split("|")
        for line in Path("gemma_design/unseen.txt").read_text("utf8").splitlines()
    ]
    print(export.remote(run, unseen, tests))
