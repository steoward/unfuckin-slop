"""Validate a local Unfuckin-Slop setup without rewriting its library."""

import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace


def configured_directory(variable, label):
    if not (value := os.environ.get(variable)):
        raise ValueError(f"No {label} configured. Run unfslop setup --catalog DIRECTORY or set {variable}.")
    directory = Path(value).resolve()
    if not directory.is_dir():
        raise ValueError(f"{label.capitalize()} directory was not found: {directory}")
    return directory


def catalog_counts(catalog):
    counts = {}
    seen = set()
    for pool in ("showcases", "components"):
        path = catalog / f"{pool}_meta.json"
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"Cannot read the catalog at {path}: {exc}") from exc
        if not isinstance(rows, list):
            raise ValueError(f"Expected a list of catalog entries in {path}")
        for row in rows:
            if not isinstance(row, dict) or not all(
                isinstance(row.get(key), str) and row[key].strip() for key in ("id", "title")
            ):
                raise ValueError(f"An entry in {path} has no ID or title")
            if row["id"] in seen:
                raise ValueError(f"Duplicate catalog ID in {path}: {row['id']}")
            seen.add(row["id"])
        counts[pool] = len(rows)
    if not seen:
        raise ValueError("The catalog is empty")
    return counts


def check_model(checkpoint, report):
    from compose_rank import pinned_base
    from semantic_index import load_encoder, validate_embeddings
    from trained_plan import load_checkpoint_encoder, verified_base

    pinned_base()
    if checkpoint is not None:
        verified_base(checkpoint, report)
    model = load_encoder() if checkpoint is None else load_checkpoint_encoder(checkpoint)
    vectors = model.encode_query(["accessible navigation with a collapsible menu"],
                                 normalize_embeddings=True, show_progress_bar=False)
    validate_embeddings(vectors, 1)
    return model.tokenizer


def retrieval_status(counts):
    from semantic_index import configured_index

    adapter = os.environ.get("UNFSLOP_ADAPTER")
    pools = {}
    for pool, rows in counts.items():
        index = configured_index(pool) if rows else None
        indexed = len(index.text) if index is not None else 0
        pools[pool] = {
            "status": ("empty" if not rows else "lexical" if index is None
                       else "indexed_with_live_append" if indexed < rows else "indexed"),
            "indexed_records": indexed,
            "payload_chunks": len(index.chunks) if index is not None and index.chunks is not None else 0,
            "visual_windows": len(index.visual) if index is not None else 0,
        }
    return {"adapter": adapter, "pools": pools}


def validate_setup():
    from semantic_index import MODEL_ID, REVISION
    from trained_plan import eligible_source, verified_checkpoint

    catalog = configured_directory("UNFSLOP_LIBRARY_DATA", "catalog")
    if os.environ.get("UNFSLOP_SOURCE_ROOT"):
        configured_directory("UNFSLOP_SOURCE_ROOT", "source")
    counts = catalog_counts(catalog)
    model_check = {"id": MODEL_ID, "revision": REVISION, "check": "query_embedding"}
    adapter = os.environ.get("UNFSLOP_ADAPTER")
    if adapter and (Path(adapter) / "design_head.npz").is_file():
        from semantic_index import model_key
        model_check.update(name="Gemma Design", fingerprint=model_key())
    if not os.environ.get("UNFSLOP_CHECKPOINT"):
        check_model(None, None)
        return {"status": "ready", "catalog": counts, "trained": {"component": 0, "page": 0},
                "checkpoint_step": None, "model": model_check, "retrieval": retrieval_status(counts)}
    checkpoint = configured_directory("UNFSLOP_CHECKPOINT", "training checkpoint")
    try:
        rows, coverage, report, _ = verified_checkpoint(checkpoint)
    except FileNotFoundError as exc:
        raise ValueError(
            f"A full checkpoint is required, including coverage.json, verified adapter files "
            f"and the sibling training-archive/catalog.json. Missing: {exc.filename}"
        ) from exc
    tokenizer = check_model(checkpoint, report)
    model = SimpleNamespace(tokenizer=tokenizer)
    trained = {"component": 0, "page": 0}
    for row in rows:
        units = coverage.get(row["id"], {})
        bundle = row.get("source_bundle")
        if not bundle or not any(units.get(key) for key in ("source_chunks", "payload_chunks", "text")):
            continue
        scope = "page" if bundle.get("composition") else "component"
        try:
            candidate = eligible_source(row, units, report, model, scope)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"Cannot verify checkpoint source {row['id']}: {exc}") from exc
        if candidate:
            origin = candidate["delivery"].get("original_prompt_entry")
            if origin and origin.get("status") != "verified":
                raise ValueError(f"Cannot verify original prompt for {row['id']}: {origin['error']}")
            trained[scope] += 1
    if not any(trained.values()):
        raise ValueError("The checkpoint does not cover a verified original page or component implementation")
    if os.environ.get("UNFSLOP_ADAPTER"):
        check_model(None, None)
    return {
        "status": "ready",
        "catalog": counts,
        "trained": trained,
        "checkpoint_step": report["step"],
        "model": model_check,
        "retrieval": retrieval_status(counts),
    }


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        result = validate_setup()
    except (ImportError, OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        message = " ".join(str(exc).split())
        if isinstance(exc, ImportError):
            message += ". Install the project requirements in the configured Python environment"
        print(f"error: {message}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
