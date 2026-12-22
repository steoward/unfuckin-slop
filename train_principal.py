"""Fit a query-only residual for whole-page selection. Run with the configured v5 environment."""

import json
from pathlib import Path
import numpy as np
import compose_rank as rank
import compose_plan as plan


def examples(split):
    path = Path(__file__).parent / "gemma_design" / f"principal_{split}.json"
    return [(key, q) for key, qs in json.loads(path.read_bytes()).items() for q in qs]


def fit(train, vectors, index, positions):
    # Center prototypes to remove shared catalog style, ridge regularize on the query Gram matrix.
    targets = index.text[[positions[key] for key, _ in train]].astype(np.float64)
    targets -= targets.mean(axis=0)
    x = vectors.astype(np.float64)
    dual = np.linalg.solve(x @ x.T + 0.25 * np.eye(len(train)), targets)
    return dict(keys=vectors.copy(), values=(dual * 1.1).astype(np.float32))


def evaluate(catalogs, queries, vectors):
    # Reuse cached embeddings. All eligible records and production bonuses still participate.
    from unittest.mock import patch
    from functools import lru_cache

    cached = lru_cache(None)(lambda key: extract(rows[key], include_code=False))
    rows = {r["id"]: r for pool in catalogs.values() for r in pool}
    extract = plan.design_system.extract_design_system
    with (
        patch.object(
            plan.design_system, "extract_design_system", lambda r, **kw: cached(r["id"])
        ),
        patch.object(rank, "indexed_catalog", lru_cache(None)(rank.indexed_catalog)),
    ):
        results = []
        for (expected, q), v in zip(queries, vectors):
            with patch.object(rank, "query_vectors", return_value=v[None, :]):
                row, _, _, _, _, backend = plan._select_principal(q, catalogs, None, 5)
            if backend not in ("gemma2_adapter", "gemma2_adapter_original_margin"):
                raise RuntimeError(backend)
            results.append(row["id"])
        return results


def benchmark(path, train, tests, vectors):
    cats = dict(
        designs=rank.semantic.canonical_rows("showcases"),
        components=rank.semantic.canonical_rows("components"),
    )
    params = fit(train, vectors[: len(train)], *rank.indexed_catalog("showcases"))
    with path.open("xb") as stream:
        np.savez(stream, **params)
    from unittest.mock import patch

    results = []
    for model in (None, path):
        with patch.object(rank, "principal_head", return_value=model):
            predictions = evaluate(cats, tests, vectors[len(train) :])
            results.append(predictions)
            print(predictions, flush=True)
    return [
        dict(expected=key, query=q, baseline=old, candidate=new)
        for (key, q), old, new in zip(tests, *results)
    ]


if __name__ == "__main__":
    import sys

    train = examples("train") + examples("extra")
    tests = examples("eval") + examples("holdout") + examples("final")
    vectors = rank.query_vectors(tuple(q for _, q in train + tests))
    path = Path(sys.argv[1])
    report = benchmark(path, train, tests, vectors)
    path.with_suffix(".json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), "utf8"
    )
