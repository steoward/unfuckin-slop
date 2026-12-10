"""Train EmbeddingGemma 2 on Modal and export matching private catalog indexes."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory

import modal

PROJECT = Path(__file__).resolve().parent
VOLUME_NAME = "unfslop-gemma2-training"
ROOT = Path("/training")
POOLS = ("showcases", "components")
GPU = os.environ.get("UNFSLOP_MODAL_GPU", "L40S")

app = modal.App("unfslop-embeddinggemma2")
volume = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True, version=2)
image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("ffmpeg")
    .uv_pip_install(
        "torch==2.15.0", "torchvision==0.29.2", "transformers==5.27.0",
        "sentence-transformers==6.3.0", "peft==0.22.0", "sentencepiece==0.2.3",
        "numpy>=2", "scikit-learn>=1.3", "pillow>=10",
    )
    .env({"HF_HOME": (ROOT / "huggingface").as_posix(), "PYTHONUNBUFFERED": "1"})
    .add_local_python_source(
        "train_gemma2", "semantic_index", "training_archive", "source_bundle",
        "source_material", "delivery_packet", "palette_overlay", "search_design_showcases",
        "visual_annotations", "prompt_archive",
    )
    .add_local_file(PROJECT / "eval/evaluate.py", "/root/eval/evaluate.py")
)


def upload_inputs(run_name, catalog, media_root, source_root, use_media, use_source, holdout):
    from source_bundle import resolve_file, sha256_file

    files = {}
    input_path = Path("inputs") / run_name
    for pool in POOLS:
        meta = catalog / f"{pool}_meta.json"
        files[input_path / "catalog" / meta.name] = meta
        for row in json.loads(meta.read_text(encoding="utf-8")):
            assets = []
            if use_media:
                assets.extend((media_root, "media", asset) for asset in row.get("media", []))
            if use_source and row.get("source_bundle"):
                assets.extend((source_root, "sources", file) for file in row["source_bundle"]["files"])
            for root, directory, asset in assets:
                path = resolve_file(root, asset["path"])
                target = input_path / directory / asset["path"]
                if target in files:
                    if files[target] != path:
                        raise ValueError(f"Conflicting input files: {target}")
                    continue
                if sha256_file(path) != asset["sha256"]:
                    raise ValueError(f"Input digest differs from catalog: {path}")
                files[target] = path
    if holdout:
        split_file = catalog / "training-splits.json"
        if not split_file.is_file():
            raise FileNotFoundError(f"Missing data split file: {split_file}")
        files[input_path / "catalog" / split_file.name] = split_file
    print(f"Uploading {len(files)} verified catalog files to {VOLUME_NAME}/{input_path.as_posix()}", flush=True)
    with volume.batch_upload() as batch:
        for target, path in files.items():
            batch.put_file(path, "/" + target.as_posix())
    print(f"Catalog upload complete: {VOLUME_NAME}/{input_path.as_posix()}", flush=True)


def write_json(path, value):
    with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as stream:
        temporary = Path(stream.name)
        json.dump(value, stream, indent=2)
        stream.write("\n")
    temporary.replace(path)


def newest_checkpoint(directory):
    paths = sorted(directory.glob("step-*/coverage.json"))
    return paths[-1].parent if paths else None


def validate_name(name):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", name):
        raise ValueError("Run names must contain 1–64 letters, digits, hyphens or underscores")


def evaluate_benchmarks(output, checkpoint, benchmarks):
    coverage = checkpoint / "coverage.json"
    evaluator = Path("/root/eval/evaluate.py")
    result = {}
    for pool, benchmark in benchmarks.items():
        result[pool] = {}
        for name, adapter in (("base", None), ("adapter", checkpoint)):
            env = dict(os.environ)
            if adapter:
                env["UNFSLOP_ADAPTER"] = str(adapter)
            else:
                env.pop("UNFSLOP_ADAPTER", None)
            path = output / f"{pool}-{name}-evaluation.json"
            subprocess.run(
                [sys.executable, str(evaluator), "--pool", pool, "--benchmark", str(benchmark),
                 "--training-coverage", str(coverage), "--held-out", "--encode-metadata",
                 "--systems", "metadata", "--out", str(path)],
                env=env, check=True,
            )
            result[pool][name] = json.loads(path.read_text(encoding="utf-8"))["systems"]["metadata"]["aggregate"]
    return result


def catalog_benchmarks(catalog, output):
    from training_archive import reference_query

    splits_file = catalog / "training-splits.json"
    splits = json.loads(splits_file.read_text(encoding="utf-8"))["splits"]
    benchmarks = {}
    for pool in POOLS:
        rows = {row["id"]: row for row in json.loads((catalog / f"{pool}_meta.json").read_text(encoding="utf-8"))}
        queries = []
        for split in ("dev", "test"):
            for key in splits[split]:
                if key not in rows:
                    continue
                row = rows[key]
                # Drop the title when there is enough description to formulate a query.
                words = (row.get("description") or "").split()
                query = " ".join(words[:22]) if len(words) >= 6 else reference_query(row)
                queries.append({"id": key, "query": query, "split": split, "relevant": [key], "family": [key]})
        if not queries:
            continue
        benchmark = output / f"{pool}-holdout.json"
        benchmark.write_text(json.dumps({"queries": queries}, ensure_ascii=False) + "\n", encoding="utf-8")
        benchmarks[pool] = benchmark
    return benchmarks


def evaluate_holdout(catalog, output, checkpoint):
    result = evaluate_benchmarks(output, checkpoint, catalog_benchmarks(catalog, output))

    def average(model):
        dev = [pool[model]["dev"] for pool in result.values() if "dev" in pool[model]]
        return sum(metrics["MRR"] * metrics["queries"] for metrics in dev) / sum(metrics["queries"] for metrics in dev)

    if not any("dev" in pool["base"] for pool in result.values()):
        raise ValueError("A held-out comparison requires development queries")
    return {"method": "metadata retrieval on catalog-derived queries from held-out record IDs",
            "pools": result, "selected": "adapter" if average("adapter") > average("base") else "base"}


def export_indexes(catalog, output, adapter, text_only):
    indexes = output / "indexes"
    indexes.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, UNFSLOP_INDEX_ROOT=str(indexes))
    if adapter is None:
        env.pop("UNFSLOP_ADAPTER", None)
    else:
        env["UNFSLOP_ADAPTER"] = str(adapter)
    for pool, operation in zip(POOLS, ("rebuild", "rebuild-components")):
        rows = json.loads((catalog / f"{pool}_meta.json").read_text(encoding="utf-8"))
        if not rows:
            continue
        argv = [sys.executable, "-m", "semantic_index", operation, "--batch-size", "32",
                "--text-cache", str(output / "text-shards"), "--visual-cache", str(output / "visual-shards")]
        if text_only:
            argv.append("--text-only")
        subprocess.run(argv, env=env, check=True)
        volume.commit()
    return indexes.relative_to(ROOT).as_posix()


@app.function(image=image, gpu=GPU, volumes={ROOT.as_posix(): volume}, timeout=12 * 60 * 60,
              cpu=8, memory=32768, max_containers=1)
def train(run_name: str, epochs: int, batch_size: int, save_every: int, steps: int,
          text_only: bool, use_source: bool, holdout: bool, resume: bool, build_indexes: bool):
    validate_name(run_name)
    volume.reload()
    print(f"GPU container started for {run_name}; loading the trainer", flush=True)
    os.environ["UNFSLOP_DEVICE"] = "cuda"
    inputs = ROOT / "inputs" / run_name
    catalog = inputs / "catalog"
    os.environ["UNFSLOP_LIBRARY_DATA"] = str(catalog)
    os.environ["UNFSLOP_MEDIA_ROOT"] = str(inputs / "media")
    os.environ["UNFSLOP_SOURCE_ROOT"] = str(inputs / "sources")

    import train_gemma2
    from semantic_index import cached_encoder

    output = ROOT / "runs" / run_name
    checkpoints = output / "checkpoints"
    checkpoint = newest_checkpoint(checkpoints)
    invocation = modal.current_function_call_id()
    owner_path = output / "invocation.txt"
    previous_invocation = owner_path.read_text(encoding="utf-8") if owner_path.is_file() else None
    retry = previous_invocation == invocation
    result_path = output / "result.json"
    if retry and result_path.is_file():
        result = json.loads(result_path.read_text(encoding="utf-8"))
        if result.get("invocation") == invocation:
            return result
    if (checkpoint is not None or previous_invocation is not None) and not (resume or retry):
        raise ValueError(f"Run {run_name!r} already has checkpoints. Choose another name or resume it.")
    if resume and checkpoint is None and previous_invocation is None:
        raise ValueError(f"Run {run_name!r} has no prior invocation or checkpoint to resume")
    config = {"batch_size": batch_size, "text_only": text_only, "use_source": use_source, "holdout": holdout}
    config_path = output / "training-options.json"
    if config_path.is_file() and json.loads(config_path.read_text(encoding="utf-8")) != config:
        raise ValueError(f"Training options changed for {run_name!r}; start a new run or restore those options")
    output.mkdir(parents=True, exist_ok=True)
    write_json(config_path, config)
    owner_path.write_text(invocation, encoding="utf-8")
    volume.commit()
    previous = json.loads((checkpoint / "coverage.json").read_text(encoding="utf-8")) if checkpoint else {}
    if previous.get("epoch", -1) != epochs and not (retry and steps and previous.get("step", 0) >= steps):
        args = ["--output", str(checkpoints), "--epochs", str(epochs), "--balanced-batches",
                "--batch-size", str(batch_size), "--save-every", str(save_every)]
        if steps:
            args.extend(["--steps", str(steps)])
        if text_only:
            args.append("--text-only")
        if use_source:
            args.append("--train-available-source")
        if holdout:
            args.extend(["--training-splits", str(catalog / "training-splits.json")])
        if checkpoint:
            args.extend(["--resume", str(checkpoint)])
        train_gemma2.main(args, on_checkpoint=volume.commit)
        checkpoint = newest_checkpoint(checkpoints)
    if checkpoint is None:
        raise RuntimeError("The trainer did not produce a checkpoint")
    cached_encoder.cache_clear()
    completed = json.loads((checkpoint / "coverage.json").read_text(encoding="utf-8"))["epoch"] == epochs
    evaluation = evaluate_holdout(catalog, output, checkpoint) if holdout and completed else None
    if evaluation:
        (output / "evaluation.json").write_text(json.dumps(evaluation, indent=2) + "\n", encoding="utf-8")
        volume.commit()

    selected = evaluation["selected"] if evaluation else "adapter"
    adapter = checkpoint if selected == "adapter" else None
    indexes = export_indexes(catalog, output, adapter, text_only) if build_indexes else None

    result = {
        "volume": VOLUME_NAME,
        "invocation": invocation,
        "checkpoint": checkpoint.relative_to(ROOT).as_posix(),
        "training_archive": (checkpoints / "training-archive").relative_to(ROOT).as_posix(),
        "indexes": indexes,
        "epochs_requested": epochs,
        "completed": completed,
        "evaluation": evaluation,
        "indexed_model": selected if build_indexes else None,
    }
    write_json(result_path, result)
    volume.commit()
    return result


@app.local_entrypoint()
def main(run_name: str, catalog: str = "", media_root: str = "", source_root: str = "", epochs: int = 1,
         batch_size: int = 8, save_every: int = 100, steps: int = 0, text_only: bool = False,
         use_source: bool = False, holdout: bool = False, resume: bool = False, skip_indexes: bool = False,
         reuse_inputs: bool = False, upload_only: bool = False):
    validate_name(run_name)
    if min(epochs, batch_size, save_every) < 1 or steps < 0:
        raise ValueError("Epochs, batch size and checkpoint interval must be positive; steps cannot be negative")
    if upload_only and (resume or reuse_inputs):
        raise ValueError("Upload-only requires a local catalog to upload")
    if resume or reuse_inputs:
        if catalog or media_root or source_root:
            raise ValueError("This mode uses the catalog and assets already uploaded for this run name")
    else:
        if not catalog:
            raise ValueError("Specify --catalog with the prepared private catalog directory")
        folder = Path(catalog).resolve()
        upload_inputs(run_name, folder, Path(media_root or folder / "media"),
                      Path(source_root or folder / "sources"), not text_only, use_source, holdout)
    if upload_only:
        return
    print(f"Submitting {run_name} to Modal GPU {GPU}", flush=True)
    call = train.spawn(run_name, epochs, batch_size, save_every, steps, text_only,
                       use_source, holdout, resume, not skip_indexes)
    print(f"Submitted Modal call {call.object_id}", flush=True)
    result = call.get()
    print(json.dumps(result, indent=2))


def write_scaled_adapter(checkpoint, target, scale):
    from safetensors.torch import load_file, save_file

    config = checkpoint / "adapter_config.json"
    parameters = json.loads(config.read_text(encoding="utf-8"))
    if parameters.get("peft_type") != "LORA" or parameters.get("use_dora"):
        raise ValueError("Scaling requires a LoRA adapter without DoRA")
    path = checkpoint / "adapter_model.safetensors"
    state = load_file(path)
    b_weights = [name for name in state if ".lora_B." in name and name.endswith(".weight")]
    if not b_weights:
        raise ValueError("No LoRA B weights to scale")
    for name in b_weights:
        state[name] = state[name] * scale
    target.mkdir()
    shutil.copyfile(config, target / config.name)
    save_file(state, target / path.name, metadata={"format": "pt"})


def choose_scale(candidates):
    baseline = candidates[0]
    eligible = []
    for candidate in candidates:
        deltas = {label: {pool: round(candidate[label][pool]["dev"]["MRR"] -
                                      baseline[label][pool]["dev"]["MRR"], 4) for pool in POOLS}
                  for label in ("independent", "catalog_derived")}
        candidate["dev_MRR_delta_from_base"] = deltas
        candidate["eligible"] = (min(deltas["independent"].values()) >= 0 and
                                 min(deltas["catalog_derived"].values()) >= -0.005)
        if candidate["eligible"]:
            eligible.append(candidate)
    return max(eligible, key=lambda item: (item["independent_macro"]["dev_MRR"],
                                           item["catalog_derived_macro"]["dev_MRR"], -item["scale"]))


def calibrate_adapter(catalog, output, checkpoint, benchmarks):
    import numpy as np
    from eval.evaluate import evaluate, validate_holdout
    from semantic_index import DIM, Index, cached_encoder, canonical_rows, document_text, load_encoder
    from source_bundle import sha256_file

    coverage = checkpoint / "coverage.json"
    fingerprint = json.loads(coverage.read_text(encoding="utf-8"))["adapter_sha256"]
    for name in ("adapter_config.json", "adapter_model.safetensors"):
        if sha256_file(checkpoint / name) != fingerprint.get(name):
            raise ValueError(f"Training checkpoint digest mismatch: {name}")

    benchmark_sets = {"independent": benchmarks, "catalog_derived": catalog_benchmarks(catalog, output)}
    rows = {pool: canonical_rows(pool) for pool in POOLS}
    documents = {pool: [document_text(row) for row in pool_rows] for pool, pool_rows in rows.items()}
    queries = {}
    for label, paths in benchmark_sets.items():
        for pool in POOLS:
            cases = json.loads(paths[pool].read_bytes())["queries"]
            ids = {row["id"] for row in rows[pool]}
            if len({case["id"] for case in cases}) != len(cases) or any(
                    not case["relevant"] or not set(case["family"]) <= ids for case in cases):
                raise ValueError(f"Invalid query or catalog labels in {paths[pool]}")
            validate_holdout(cases, [coverage])
            queries[label, pool] = cases

    model = load_encoder(adapter=False)
    candidates = []
    with TemporaryDirectory() as folder:
        paths = {0.0: None, 1.0: checkpoint}
        for scale in (0.25, 0.5, 0.75):
            paths[scale] = Path(folder) / str(scale)
            write_scaled_adapter(checkpoint, paths[scale], scale)
        for scale, adapter in sorted(paths.items()):
            print(f"Evaluating LoRA scale {scale:g}", flush=True)
            if adapter:
                model.load_adapter(str(adapter), adapter_name="calibration")
            empty = np.empty(0)
            scores = {"scale": scale, **{label: {} for label in benchmark_sets}}
            for pool in POOLS:
                embeddings = model.encode_document(documents[pool], normalize_embeddings=True, batch_size=64)
                index = Index(embeddings, empty.reshape(0, DIM), empty, empty, empty)
                for label in benchmark_sets:
                    cases = queries[label, pool]
                    vectors = model.encode_query([case["query"] for case in cases], normalize_embeddings=True)
                    result = evaluate("metadata", rows[pool], cases, pool, index,
                                      dict(zip((case["id"] for case in cases), vectors)), {})
                    scores[label][pool] = result["aggregate"]
                    (output / f"{label}-{pool}-{scale:g}.json").write_text(
                        json.dumps(result, indent=2) + "\n", encoding="utf-8",
                    )
            if adapter:
                model.delete_adapter("calibration")
            for label in benchmark_sets:
                scores[f"{label}_macro"] = {f"{split}_MRR": round(sum(
                    scores[label][pool][split]["MRR"] for pool in POOLS
                ) / len(POOLS), 6) for split in ("dev", "test")}
            candidates.append(scores)
        selected = choose_scale(candidates)
        saved = paths[selected["scale"]]
        if 0 < selected["scale"] < 1:
            saved = output / "calibrated-adapter"
            shutil.copytree(paths[selected["scale"]], saved, dirs_exist_ok=True)
    cached_encoder.cache_clear()
    baseline = candidates[0]["independent"]["showcases"]
    gains = {}
    for split in ("dev", "test"):
        gains[split] = [{"scale": item["scale"], "MRR": item["independent"]["showcases"][split]["MRR"],
                         "delta_from_base": round(item["independent"]["showcases"][split]["MRR"] - baseline[split]["MRR"], 4)}
                        for item in candidates if item["independent"]["showcases"][split]["MRR"] > baseline[split]["MRR"]]
    return {"candidates": candidates, "selected_scale": selected["scale"],
            "selected_adapter": saved.relative_to(ROOT).as_posix() if saved else None,
            "independent_showcase_gains": gains,
            "selection": "per-pool independent dev MRR at least base and per-pool catalog-derived dev MRR "
                         "within 0.005 of base, then highest independent macro dev MRR, "
                         "then catalog-derived macro dev MRR, then smallest scale"}


@app.function(image=image, gpu=GPU, volumes={ROOT.as_posix(): volume}, timeout=2 * 60 * 60,
              cpu=8, memory=32768, max_containers=1)
def compare_models(run_name: str, comparison: str, checkpoint_name: str, expected_epochs: int, calibrate: bool):
    validate_name(run_name)
    validate_name(comparison)
    if not re.fullmatch(r"step-[0-9]+(?:-final)?", checkpoint_name):
        raise ValueError(f"Invalid checkpoint name: {checkpoint_name}")
    volume.reload()
    checkpoint = ROOT / "runs" / run_name / "checkpoints" / checkpoint_name
    coverage = json.loads((checkpoint / "coverage.json").read_text(encoding="utf-8"))
    if coverage.get("epoch") != expected_epochs or coverage.get("next_batch") != 0:
        raise ValueError(f"Training run {run_name!r} has no terminal checkpoint for {expected_epochs} epoch(s)")
    inputs_root = ROOT / "inputs" / run_name
    catalog = inputs_root / "catalog"
    media = inputs_root / "media"
    os.environ["UNFSLOP_LIBRARY_DATA"] = str(catalog)
    os.environ["UNFSLOP_MEDIA_ROOT"] = str(media)
    os.environ["UNFSLOP_DEVICE"] = "cuda"

    output = ROOT / "comparisons" / run_name / comparison
    output.mkdir(parents=True, exist_ok=True)
    summary_path = output / "summary.json"
    inputs = ROOT / "benchmarks" / run_name / comparison
    benchmarks = {pool: inputs / f"{pool}.json" for pool in POOLS}
    summary = {"method": "metadata retrieval on independently supplied development and test briefs",
               "checkpoint": checkpoint.relative_to(ROOT).as_posix()}
    if summary_path.is_file():
        prior = json.loads(summary_path.read_text(encoding="utf-8"))
        if (prior.get("checkpoint") != summary["checkpoint"]
                or ("calibration" in prior) != calibrate):
            raise ValueError("Comparison output belongs to a different checkpoint or mode")
        summary = prior
    if calibrate:
        if "calibration" not in summary:
            summary["calibration"] = calibrate_adapter(catalog, output, checkpoint, benchmarks)
        if selected := summary["calibration"]["selected_adapter"]:
            import torch

            torch.cuda.empty_cache()
            if "indexes" not in summary:
                write_json(summary_path, summary)
                volume.commit()
                summary["indexes"] = export_indexes(catalog, output, ROOT / selected, text_only=not media.is_dir())
    elif "pools" not in summary:
        summary["pools"] = evaluate_benchmarks(output, checkpoint, benchmarks)
    write_json(summary_path, summary)
    volume.commit()
    return {"volume": VOLUME_NAME, "results": output.relative_to(ROOT).as_posix(), **summary}


@app.local_entrypoint()
def benchmark(run_name: str, comparison: str, showcases: str, components: str, expected_epochs: int = 1,
              calibrate: bool = False):
    validate_name(run_name)
    validate_name(comparison)
    if expected_epochs < 1:
        raise ValueError("Expected epochs must be positive")
    inputs = {pool: Path(path) for pool, path in zip(POOLS, (showcases, components))}
    for pool, path in inputs.items():
        cases = json.loads(path.read_text(encoding="utf-8-sig"))["queries"]
        if {case["split"] for case in cases} != {"dev", "test"}:
            raise ValueError(f"The {pool} benchmark must contain development and test queries")
        if any(case.get("reference") for case in cases):
            raise ValueError("This comparison accepts text queries")
    checkpoints = f"/runs/{run_name}/checkpoints"
    names = sorted(Path(entry.path).name for entry in volume.listdir(checkpoints)
                   if re.fullmatch(r"step-[0-9]+(?:-final)?", Path(entry.path).name))
    if not names:
        raise ValueError(f"Training run {run_name!r} has no committed checkpoint yet")
    checkpoint = names[-1]
    coverage = json.loads(b"".join(volume.read_file(f"{checkpoints}/{checkpoint}/coverage.json")))
    if coverage.get("epoch") != expected_epochs or coverage.get("next_batch") != 0:
        raise ValueError(f"Training run {run_name!r} has no terminal checkpoint for {expected_epochs} epoch(s)")
    print(f"Comparing committed checkpoint {checkpoint}", flush=True)
    with volume.batch_upload() as batch:
        for pool, path in inputs.items():
            batch.put_file(path, f"/benchmarks/{run_name}/{comparison}/{pool}.json")
    call = compare_models.spawn(run_name, comparison, checkpoint, expected_epochs, calibrate)
    print(f"Submitted Modal comparison {call.object_id}", flush=True)
    print(json.dumps(call.get(), indent=2))
