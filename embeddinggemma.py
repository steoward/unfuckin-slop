"""Run the pinned EmbeddingGemma 2 model against text or a local design catalog."""

import argparse
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import sys

POOLS = ("showcases", "components")
PROBE = "accessible navigation with a collapsible menu"


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def arguments(argv):
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--model", type=Path, help="Local base weights directory")
    shared.add_argument("--adapter", type=Path, help="Local LoRA directory")
    shared.add_argument("--device", help="cpu, auto, mps, cuda or cuda:N")
    shared.add_argument("--offline", action="store_true", help="Use local or cached weights")
    shared.add_argument("--catalog", type=Path, help="Directory containing the two catalog JSON files")
    shared.add_argument("--index-root", type=Path, help="Directory for the catalog indexes")
    shared.add_argument("--media-root", type=Path, help="Directory for catalog media")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", parents=[shared], help="Load the model and verify a real query embedding")
    check.add_argument("--reference", type=Path, help="Also test the image encoder with this screenshot")
    embed = commands.add_parser("embed", parents=[shared], help="Produce normalized embeddings as JSON")
    embed.add_argument("text", nargs="*", help="One string per argument. Use --stdin for one item per line.")
    embed.add_argument("--stdin", action="store_true", help="Read one text item per UTF-8 line")
    embed.add_argument("--kind", choices=("query", "document"), default="query")
    embed.add_argument("--reference", type=Path, help="Combine query text with this screenshot")
    embed.add_argument("--batch-size", type=positive, default=16)
    index = commands.add_parser("index", parents=[shared], help="Build indexes for a private catalog")
    index.add_argument("--pool", choices=(*POOLS, "both"), default="both")
    index.add_argument("--visual", action="store_true", help="Include local image and video assets")
    index.add_argument("--batch-size", type=positive, default=16)
    search = commands.add_parser("search", parents=[shared], help="Search a local design catalog")
    search.add_argument("query")
    search.add_argument("--pool", choices=POOLS, default="components")
    search.add_argument("--limit", type=positive, default=5)
    search.add_argument("--reference", type=Path, help="Use this screenshot with a visual index")
    args = parser.parse_args(argv)
    if args.command == "embed":
        if args.stdin == bool(args.text):
            embed.error("supply text arguments or --stdin")
        if args.reference and args.kind != "query":
            embed.error("--reference requires --kind query")
    return args


def search_catalog(args, semantic):
    from search_design_showcases import pack_reference, rank_catalog

    rows = semantic.canonical_rows(args.pool)
    if not rows:
        return {"backend": None, "references": []}
    has_index = semantic.index_path(args.pool).is_file()
    if args.reference and not has_index:
        raise ValueError("Screenshot search requires an index built with index --visual")
    if has_index:
        index = semantic.retrieval_index(args.pool)
        if args.reference and not index.visual.size:
            raise ValueError("This index has no visual windows. Rebuild it with index --visual and local media.")
        vector = semantic.query_vectors([args.query], args.reference)[0]
        details = {}
        hits = rank_catalog(args.query, args.limit, rows, lambda: (semantic.query_vectors, index),
                            components=args.pool == "components", diagnostics=details,
                            query_vector=vector, allow_broad=True, visual_only=bool(args.reference),
                            has_visual_query=bool(args.reference))
        return {"backend": details["backend"], "references": [pack_reference(hit) for hit in hits]}

    from compose_rank import semantic_backend, semantic_scores

    candidates, scores, narrowed = semantic_scores(args.pool, rows, [args.query], args.limit)
    ranked = sorted(zip(candidates, scores[:, 0]), key=lambda hit: (-hit[1], hit[0]["id"]))
    return {"backend": semantic_backend(narrowed), "candidates": len(candidates),
            "references": [{**pack_reference(row), "relevance_score": float(score)}
                           for row, score in ranked[:args.limit]]}


def run(args):
    import semantic_index as semantic

    if args.command == "index":
        pools = POOLS if args.pool == "both" else (args.pool,)
        paths = {}
        for pool in pools:
            if semantic.canonical_rows(pool):
                semantic.build_index(pool, args.batch_size, text_only=not args.visual)
                paths[pool] = str(semantic.index_path(pool))
        if not paths:
            raise ValueError("The selected catalog pools are empty")
        return {"indexes": paths}
    if args.command == "search":
        return search_catalog(args, semantic)

    texts = [PROBE] if args.command == "check" else args.text
    if args.command == "embed" and args.stdin:
        texts = [line.strip() for line in sys.stdin if line.strip()]
    if not texts or any(not item.strip() for item in texts):
        raise ValueError("Provide at least one non-empty text item")
    model = semantic.load_encoder(vision=bool(args.reference))
    batch_size = getattr(args, "batch_size", 16)
    if args.reference:
        vectors = semantic.query_vectors(texts, args.reference, batch_size=batch_size)
    else:
        encode = model.encode_document if getattr(args, "kind", "query") == "document" else model.encode_query
        vectors = encode(texts, batch_size=batch_size, normalize_embeddings=True,
                         show_progress_bar=False)
    semantic.validate_embeddings(vectors, len(texts))
    result = {"model": semantic.MODEL_ID, "revision": semantic.REVISION, "device": str(model.device),
              "adapter": bool(os.environ.get("UNFSLOP_ADAPTER")), "dimension": semantic.DIM}
    if isinstance(model, semantic.DesignEncoder):
        result.update(model="Gemma Design", base_model=semantic.MODEL_ID)
    if args.command == "check":
        result.update(status="ready", fingerprint=semantic.model_key())
        if os.environ.get("UNFSLOP_LIBRARY_DATA"):
            from runtime_setup import catalog_counts, retrieval_status

            counts = catalog_counts(semantic.data_dir())
            result.update(catalog=counts, retrieval=retrieval_status(counts))
    else:
        result.update(kind=args.kind, embeddings=vectors.tolist())
    return result


def main(argv=None):
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = arguments(argv)
    for key, option in (("MODEL", args.model), ("ADAPTER", args.adapter), ("DEVICE", args.device),
                        ("LIBRARY_DATA", args.catalog), ("INDEX_ROOT", args.index_root), ("MEDIA_ROOT", args.media_root)):
        if option is not None:
            os.environ[f"UNFSLOP_{key}"] = str(option.resolve() if isinstance(option, Path) else option)
    if args.offline:
        os.environ.update(UNFSLOP_OFFLINE="1", HF_HUB_OFFLINE="1")
    try:
        with redirect_stdout(sys.stderr):
            result = run(args)
    except (ImportError, OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        detail = " ".join(str(exc).split())
        if isinstance(exc, ImportError):
            detail += ". Run this command with uv run --locked embeddinggemma or install this project with pip."
        print(f"error: {detail}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
