#!/usr/bin/env python3
"""Evaluate the search modes against the showcase benchmark."""
import argparse
import hashlib
import json
from pathlib import Path
import os
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import search_design_showcases as catalog
from semantic_index import (
    DIM, Index, document_text, index_digest, load_encoder, model_key, open_index, query_vectors, verified_media_path,
)
from source_bundle import sha256_file

LEXICAL_SYSTEMS = {"lexical", "lexical-payload"}


def metrics(order, relevant):
    relevant = set(relevant)
    recall = len(relevant.intersection(order[:5])) / len(relevant)
    reciprocal_rank = next((1 / rank for rank, idx in enumerate(order, 1) if idx in relevant), 0.0)
    dcg = sum(1 / np.log2(rank + 1) for rank, idx in enumerate(order[:5], 1)
              if idx in relevant)
    ideal_dcg = sum(1 / np.log2(rank + 1) for rank in range(1, min(len(relevant), 5) + 1))
    return {"P@1": float(bool(len(order) and order[0] in relevant)),
            "R@5": recall, "MRR": reciprocal_rank,
            "MRR@10": reciprocal_rank if reciprocal_rank >= 0.1 else 0.0, "nDCG@5": dcg / ideal_dcg}


def evaluate(system, meta, queries, pool, index, vectors, reference_vectors):
    positions = {row["id"]: i for i, row in enumerate(meta)}
    orders = []
    for case in queries:
        vector = vectors.get(case["id"])
        if system in {"current", "visual"} and case["id"] in reference_vectors:
            vector = reference_vectors[case["id"]]
        if system in {"metadata", "gemma2"}:
            scores = index.text @ vector if system == "metadata" else index.rank_text(range(len(meta)), vector)
            orders.append(np.argsort(-scores, kind="stable"))
            continue
        backend = (None, None) if system in LEXICAL_SYSTEMS else (query_vectors, index)
        hits = catalog.rank_catalog(case["query"], len(meta), meta, lambda: backend,
                                    components=pool == "components", allow_broad=True,
                                    query_vector=vector, visual_only=system == "visual",
                                    include_visual=system != "hybrid-text", payload_fallback=system == "lexical-payload",
                                    has_visual_query=system in {"current", "visual"} and case["id"] in reference_vectors)
        orders.append([positions[row["id"]] for row in hits])
    cases = [{"id": case["id"], "split": case["split"],
              "query_input": "text_and_image" if system in {"current", "visual"}
              and case["id"] in reference_vectors else "text",
              "ranked_candidates": len(order),
              "relevant_ranked": len(set(order).intersection(positions[reference] for reference in case["relevant"])),
              "top": [meta[idx]["id"] for idx in order[:5]],
              **metrics(order, [positions[reference] for reference in case["relevant"]])}
             for case, order in zip(queries, orders)]
    results = {}
    for split in ("dev", "test", "all"):
        group = [row for row in cases if split == "all" or row["split"] == split]
        if group:
            results[split] = {key: round(float(np.mean([row[key] for row in group])), 4)
                              for key in ("P@1", "R@5", "MRR", "MRR@10", "nDCG@5")}
            results[split]["queries"] = len(group)
    return {"aggregate": results, "cases": cases}


def validate_holdout(queries, coverage_files):
    if not coverage_files:
        raise ValueError("Held-out evaluation requires at least one training coverage file")
    trained = set()
    for file in coverage_files:
        coverage = json.loads(file.read_text(encoding="utf-8"))["covered"]
        if not coverage.get("text"):
            raise ValueError(f"Checkpoint has no auditable training IDs: {file}")
        trained.update(coverage["text"])
        trained.update(coverage.get("negative_text", []))
        for kind in ("image", "video"):
            trained.update(unit.partition(":")[0] for unit in coverage.get(kind, []))
    splits = {}
    for case in queries:
        family = set(case.get("family", []))
        if not set(case["relevant"]) <= family:
            raise ValueError(f"Case {case['id']} needs its complete manually reviewed reference family")
        if overlap := family & trained:
            raise ValueError(f"Training overlap for {case['id']}: {', '.join(sorted(overlap))}")
        for member in family:
            if splits.setdefault(member, case["split"]) != case["split"]:
                raise ValueError(f"Reference family crosses dev/test for {member}")
    return len(trained)


def validate_screenshot_pixels(queries, references, meta):
    from PIL import Image

    def pixel_fingerprint(path):
        with Image.open(path) as image:
            rgb = image.convert("RGB")
        checksum = hashlib.sha256(f"{rgb.width}x{rgb.height}:".encode())
        checksum.update(rgb.tobytes())
        return checksum.hexdigest()

    reference_pixels = {}
    for case in queries:
        if reference := references.get(case["id"]):
            fingerprint = pixel_fingerprint(reference)
            earlier = reference_pixels.setdefault(fingerprint, case)
            if earlier["split"] != case["split"]:
                raise ValueError(f"Held-out screenshots {earlier['id']} and {case['id']} share pixels across dev/test")

    assets = [asset for row in meta for asset in row.get("media", []) if asset["kind"] == "image"]
    catalog_stills = {asset["sha256"] for asset in assets}
    checked = set()
    for asset in assets:
        if asset["sha256"] in checked:
            continue
        try:
            path = verified_media_path(asset)
        except FileNotFoundError:
            continue
        if duplicate := reference_pixels.get(pixel_fingerprint(path)):
            raise ValueError(f"Held-out screenshot {duplicate['id']} duplicates the pixels of a catalog still")
        checked.add(asset["sha256"])
    return {"checked_catalog_stills": len(checked), "declared_catalog_stills": len(catalog_stills)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--systems", nargs="+",
                        choices=("current", "lexical", "lexical-payload", "metadata", "gemma2", "hybrid-text", "visual"),
                        default=("current", "lexical", "metadata", "gemma2", "hybrid-text"))
    parser.add_argument("--benchmark", type=Path, default=ROOT / "eval/benchmark.json")
    parser.add_argument("--pool", choices=("showcases", "components"), default="showcases")
    parser.add_argument("--encode-metadata", action="store_true",
                        help="Encode all metadata directly for the metadata and lexical ablations")
    parser.add_argument("--held-out", action="store_true", help="Require known families and adapter training coverage")
    parser.add_argument("--training-coverage", type=Path, action="append", default=[],
                        help="Additional prior adapter coverage to exclude, including on a matching base run")
    parser.add_argument("--out", type=Path, help="Write results to a JSON file")
    args = parser.parse_args()
    if args.pool == "components" and "lexical-payload" in args.systems:
        parser.error("lexical-payload is available for the showcase pool")
    benchmark = args.benchmark.read_bytes()
    queries = json.loads(benchmark)["queries"]
    meta = catalog.load_components() if args.pool == "components" else catalog.load_data()
    ids = {row["id"] for row in meta}
    if len({case["id"] for case in queries}) != len(queries) or not queries:
        parser.error("benchmark requires distinct query IDs")
    for case in queries:
        if not case["relevant"] or case["split"] not in {"dev", "test"}:
            parser.error(f"case {case['id']} requires relevant IDs and a dev/test split")
        missing = (set(case["relevant"]) | set(case.get("family", []))) - ids
        if missing:
            parser.error(f"benchmark reference IDs missing: {', '.join(sorted(missing))}")
    references, reference_digests = {}, {}
    catalog_media_digests = {media["sha256"] for row in meta for media in row.get("media", [])}
    for case in queries:
        if reference := case.get("reference"):
            path = args.benchmark.parent / reference
            try:
                digest = sha256_file(path)
            except OSError as exc:
                parser.error(str(exc))
            if args.held_out and digest in catalog_media_digests:
                parser.error(f"Held-out screenshot {case['id']} duplicates an indexed catalog asset")
            references[case["id"]] = path
            reference_digests[case["id"]] = digest
    excluded, coverage_digests, screenshot_pixel_check = None, [], None
    adapter = os.environ.get("UNFSLOP_ADAPTER")
    if args.held_out:
        coverage = args.training_coverage + ([Path(adapter) / "coverage.json"] if adapter else [])
        try:
            excluded = validate_holdout(queries, coverage)
            coverage_digests = sorted({sha256_file(path) for path in coverage})
            if references:
                screenshot_pixel_check = validate_screenshot_pixels(queries, references, meta)
        except (OSError, KeyError, ValueError) as exc:
            parser.error(str(exc))
    use_model = bool(set(args.systems) - LEXICAL_SYSTEMS)
    if args.encode_metadata and ("metadata" not in args.systems or set(args.systems) - (LEXICAL_SYSTEMS | {"metadata"})):
        parser.error("direct metadata encoding supports only metadata and lexical evaluation")
    if args.encode_metadata:
        text = load_encoder().encode_document([document_text(row) for row in meta],
                                               normalize_embeddings=True, show_progress_bar=True)
        empty = np.empty(0)
        index = Index(text, empty.reshape(0, DIM), empty, empty, empty)
    else:
        index = open_index(args.pool) if use_model else None
    if use_model and index is None:
        parser.error(f"build the EmbeddingGemma 2 {args.pool} index first")
    if index is not None and len(index.text) != len(meta):
        parser.error(f"index has {len(index.text)} text rows for {len(meta)} catalog candidates")
    if {"gemma2", "hybrid-text"}.intersection(args.systems) and index.chunks is None:
        parser.error("payload and text hybrid ablations require a v2 index")
    if "visual" in args.systems and (not index.visual.size or not any(case.get("reference") for case in queries)):
        parser.error("visual evaluation requires indexed visual windows and screenshot queries")
    vectors, reference_vectors = {}, {}
    if use_model:
        if set(args.systems) - (LEXICAL_SYSTEMS | {"visual"}):
            vectors = dict(zip((case["id"] for case in queries), query_vectors([case["query"] for case in queries])))
        if {"current", "visual"}.intersection(args.systems):
            for case in queries:
                if reference := references.get(case["id"]):
                    reference_vectors[case["id"]] = query_vectors([case["query"]], reference)[0]
    payload_candidates = set(index.chunk_owners) if index is not None and index.chunk_owners is not None else set()
    visual_assets = set(zip(index.owners, index.asset_indices)) if index is not None else set()
    catalog_payloads = {position for position, row in enumerate(meta) if (row.get("full_prompt") or "").strip()}
    catalog_assets = {(position, asset) for position, row in enumerate(meta) for asset in range(len(row.get("media", [])))}
    results = {"pool": args.pool, "candidates": len(meta), "catalog_fingerprint": index_digest(meta),
               "benchmark_sha256": hashlib.sha256(benchmark).hexdigest(),
               "training_coverage_sha256": coverage_digests, "screenshot_sha256": reference_digests,
               "screenshot_pixel_check": screenshot_pixel_check,
               "model_fingerprint": model_key() if use_model else None, "adapter": bool(adapter and use_model),
               "metadata_encoded_for_evaluation": args.encode_metadata,
               "payload_chunks": len(index.chunks) if index is not None and index.chunks is not None else 0,
               "payload_candidates": len(payload_candidates), "catalog_payload_candidates": len(catalog_payloads),
               "payload_coverage_complete": index is not None and index.chunks is not None and payload_candidates == catalog_payloads,
               "visual_windows": len(index.visual) if index is not None else 0,
               "visual_candidates": len(set(index.owners)) if index is not None else 0,
               "catalog_visual_candidates": len({position for position, _ in catalog_assets}),
               "visual_assets": len(visual_assets), "catalog_visual_assets": len(catalog_assets),
               "visual_coverage_complete": bool(visual_assets) and visual_assets == catalog_assets,
               "visual_queries": sum(bool(case.get("reference")) for case in queries),
               "held_out": args.held_out, "excluded_training_ids": excluded,
               "systems": {name: evaluate(name, meta, [case for case in queries if case.get("reference")]
                                          if name == "visual" else queries, args.pool, index, vectors,
                                          reference_vectors)
                           for name in args.systems}}
    output = json.dumps(results, indent=2) + "\n"
    if args.out:
        args.out.write_text(output, encoding="utf-8")
    else:
        print(output, end="")


if __name__ == "__main__":
    main()
