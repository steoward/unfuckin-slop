"""Rank each requested UI element with the same pinned catalog encoder."""

from functools import lru_cache
import os
from pathlib import Path
import re

import numpy as np
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer

import semantic_index as semantic

_GENERIC_BOOST_STOPWORDS = frozenset({
    "creative", "landing", "hero", "showcase", "portfolio", "homepage", "website",
    "web", "site", "page", "app", "application", "ui", "ux", "design", "build",
    "modern", "cool", "best", "great", "stunning", "brand", "product", "interactive",
    "company", "platform", "experience", "system", "components", "component",
    "dark", "light", "mode", "precision", "specialty", "custom", "luxury",
    "flagship", "animated", "clean", "minimal", "minimalist", "section", "layout",
    "responsive",
})


def _minmax(values):
    arr = np.asarray(values, dtype=np.float32)
    if arr.size == 0:
        return arr
    lo, hi = float(np.min(arr)), float(np.max(arr))
    if hi - lo <= 1e-9:
        return np.zeros_like(arr)
    return (arr - lo) / (hi - lo)


def lexical_scores(rows, queries):
    titles = [str(row.get("title") or "") for row in rows]
    documents = [f"{title} {semantic.document_text(row)}" for title, row in zip(titles, rows)]
    try:
        vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))
        index = vectorizer.fit_transform(documents)
        base = (index @ vectorizer.transform(queries).T).toarray()
    except ValueError:
        base = np.zeros((len(rows), len(queries)), dtype=np.float32)

    lower_fields = [
        (
            title.lower(),
            str(row.get("category") or "").lower(),
            f"{row.get('description') or ''} {row.get('id', '').replace('-', ' ')}".lower(),
        )
        for title, row in zip(titles, rows)
    ]
    boosts = np.zeros_like(base, dtype=np.float32)
    for col_idx, query in enumerate(queries):
        terms = set(re.findall(r"\b\w{2,}\b", str(query).lower())) - ENGLISH_STOP_WORDS - _GENERIC_BOOST_STOPWORDS
        if not terms:
            continue
        for row_idx, (title_l, cat_l, desc_l) in enumerate(lower_fields):
            boost = 0.0
            for weight, field in ((0.35, title_l), (0.20, cat_l), (0.12, desc_l)):
                if field:
                    boost += weight * len(terms.intersection(re.findall(r"\b\w{2,}\b", field)))
            boosts[row_idx, col_idx] = boost
    return np.asarray(base, dtype=np.float32) + boosts


def pinned_base():
    source = os.environ.get("UNFSLOP_MODEL") or semantic.MODEL_ID
    if source != semantic.MODEL_ID:
        weights = semantic.file_identity(Path(source) / "model.safetensors")
        if semantic.file_sha256(weights) != semantic.OFFICIAL_MODEL_SHA256:
            raise ValueError("The configured base is not the pinned EmbeddingGemma 2")
    return source


def retrieval_encoder():
    pinned_base()
    return semantic.load_encoder(vision=False)


def query_vectors(queries):
    return encode_queries(retrieval_encoder(), queries)


@lru_cache(maxsize=1)
def encode_queries(model, queries):
    vectors = model.encode_query(list(queries), normalize_embeddings=True, show_progress_bar=False)
    return np.asarray(vectors)


def indexed_catalog(pool):
    try:
        index = semantic.open_index(pool, allow_appended=True)
        if index is not None:
            rows = semantic.canonical_rows(pool)[:len(index.text)]
            return index, {row["id"]: i for i, row in enumerate(rows)}
    except (OSError, ValueError, KeyError, TypeError):
        if os.environ.get("UNFSLOP_ADAPTER"):
            raise
    return None, {}


def principal_head():
    root = os.environ.get("UNFSLOP_ADAPTER")
    path = Path(root) / "principal_head.npz" if root else None
    return path if path and path.is_file() else None


def project_principal(vectors, path):
    # Only adapt briefs near the training distribution. Never mutate cached query vectors.
    with np.load(path, allow_pickle=False) as head:
        keys, values = head["keys"], head["values"]
    if (keys.ndim != 2 or keys.shape != values.shape or not len(keys)
            or keys.shape[1] != semantic.DIM or not np.isfinite(keys).all()
            or not np.isfinite(values).all()):
        raise ValueError("Invalid principal retrieval weights")
    scores = vectors @ keys.T
    strength = np.clip((scores.max(axis=1, keepdims=True) - 0.57) / 0.06, 0, 1)
    adapted = vectors + strength * (scores @ values)
    norm = np.linalg.norm(adapted, axis=1, keepdims=True)
    if np.any(norm < 1e-8) or not np.isfinite(norm).all():
        raise ValueError("Invalid projected query")
    return np.where(strength > 0, adapted / norm, vectors)


def semantic_scores(pool, records, queries, limit, *, head=None):
    label = "showcases" if pool == "designs" else pool
    index, positions = indexed_catalog(label)
    indexed = [row for row in records if row["id"] in positions]
    candidates = [row for row in records if row["id"] not in positions]
    vectors = query_vectors(tuple(queries))
    if head is not None:
        vectors = project_principal(vectors, head)
    indexed_scores = np.empty((0, len(queries)), dtype=np.float32)
    if indexed:
        indices = [positions[row["id"]] for row in indexed]
        rank_fn = index.rank_text_blended if hasattr(index, "rank_text_blended") else index.rank_text
        indexed_scores = np.column_stack([rank_fn(indices, vector) for vector in vectors])
    if not candidates:
        return indexed, indexed_scores, False

    # Without a compatible index, encode all small pools and bound work on large ones.
    narrowed = len(candidates) > 256
    if narrowed:
        lexical = lexical_scores(candidates, queries)
        per_query = max(32, limit * 4)
        indices = np.argsort(-lexical, axis=0, kind="stable")[:per_query, :]
        candidates = [candidates[i] for i in sorted(set(indices.ravel()))]
    model = retrieval_encoder()
    documents = [semantic.document_text(row) for row in candidates]
    encoded = model.encode_document(documents, normalize_embeddings=True, show_progress_bar=False)
    scores = np.asarray(encoded) @ vectors.T
    return indexed + candidates, np.concatenate((indexed_scores, scores), axis=0), narrowed


def visual_head():
    parent = os.environ.get("UNFSLOP_ADAPTER")
    file = Path(parent) / "gemma_design_v6.npz" if parent else None
    return file if file and file.is_file() else None


def visual_scores(index, vector, path):
    with np.load(path, allow_pickle=False) as weights:
        residual = weights["projection"]
        q = vector - weights["qmean"]
        q = q + q @ residual
        if q.shape != (semantic.DIM,) or not np.isfinite(q).all():
            raise ValueError("Invalid V6 query projection")
        gallery = np.zeros((len(index.text), semantic.DIM), dtype=np.float32)
        np.add.at(gallery, index.owners, index.visual)
        gallery /= np.maximum(np.linalg.norm(gallery, axis=1, keepdims=True), 1e-8)
        per_design = (gallery - weights["vmean"]) @ q
        # Keep the most relevant moment within each video.
        moments = index.visual @ q
        order = np.lexsort((-moments, -per_design[index.owners]))
        return per_design[index.owners], order


def visual_candidates(brief, designs, limit=3):
    """Rank actual media independently of which records have implementation specs."""
    index, positions = indexed_catalog("showcases")
    if index is None or not index.visual.size:
        return []
    # V5 video windows were embedded without the text-only adapter.
    use_adapter = not (Path(os.environ.get("UNFSLOP_ADAPTER", "")) / "design_head.npz").is_file()
    encoder = semantic.load_encoder(adapter=use_adapter)
    vector = encode_queries(encoder, (brief,))[0]
    path = visual_head()
    if path:
        scores, order = visual_scores(index, vector, path)
    else:
        scores = index.visual @ vector
        order = np.argsort(-scores, kind="stable")
    available = {positions[r["id"]]: r for r in designs if r["id"] in positions}
    seen, results = set(), []
    for slot in order:
        owner = int(index.owners[slot])
        if owner in seen or owner not in available:
            continue
        row = available[owner]
        assets = row.get("media") or []
        asset_index = int(index.asset_indices[slot])
        if not 0 <= asset_index < len(assets):
            continue
        asset = assets[asset_index]
        try:
            semantic.verified_media_path(asset)
        except (OSError, ValueError):
            continue
        seen.add(owner)
        results.append(dict(id=row["id"], source=row.get("source_url"), asset=asset,
                            start=float(index.starts[slot]), similarity=float(scores[slot])))
        if len(results) == limit:
            break
    return results


def semantic_backend(narrowed=False):
    if os.environ.get("UNFSLOP_ADAPTER"):
        return "gemma2_adapter_rerank" if narrowed else "gemma2_adapter"
    return "gemma2_rerank" if narrowed else "gemma2_base"


def rank_slots(catalogs, queries, limit, *, head=None):
    ranked = [[] for _ in queries]
    backends = set()
    for pool, records in catalogs.items():
        if not records:
            continue
        lex_matrix = lexical_scores(records, queries)
        lex_by_id = {row["id"]: lex_matrix[i] for i, row in enumerate(records)}
        try:
            candidates, scores, narrowed = semantic_scores(pool, records, queries, limit, **({"head": head} if head else {}))
            if scores.shape != (len(candidates), len(queries)) or not np.isfinite(scores).all():
                raise ValueError("Invalid similarity scores")
            backend = semantic_backend(narrowed)
        except (ImportError, OSError, ValueError, KeyError, TypeError, RuntimeError):
            if os.environ.get("UNFSLOP_ADAPTER"):
                raise
            candidates, scores = records, lex_matrix
            backend = "lexical"
        backends.add(backend)
        for q_idx, (slot, scores_for_slot) in enumerate(zip(ranked, scores.T)):
            is_sem = backend != "lexical"
            for row, score in zip(candidates, scores_for_slot):
                lex_val = float(lex_by_id[row["id"]][q_idx])
                if is_sem or score > 0:
                    slot.append((row, pool, float(score), lex_val, is_sem))

    final_ranked = []
    for slot in ranked:
        sem_entries = [item for item in slot if item[4]]
        if len(sem_entries) > 1:
            sem_norm = _minmax([item[2] for item in sem_entries])
            lex_norm = _minmax([item[3] for item in sem_entries])
            has_lex = bool(np.any(lex_norm > 0))
            rescored_sem = []
            for item, sn, ln in zip(sem_entries, sem_norm, lex_norm):
                row, pool, raw_sem, _, _ = item
                blended = float(0.88 * sn + 0.12 * ln) if has_lex else float(sn)
                rescored_sem.append((row, pool, blended, True, raw_sem))
            lex_only = [(item[0], item[1], item[2], False, 0.0) for item in slot if not item[4]]
            combined = rescored_sem + lex_only
            combined.sort(key=lambda item: (not item[3], -item[2], -item[4], item[0]["id"]))
            final_ranked.append([item[:3] for item in combined[:limit]])
        else:
            slot.sort(key=lambda item: (not item[4], -item[2], item[0]["id"]))
            final_ranked.append([item[:3] for item in slot[:limit]])

    if backends == {"lexical"} or not backends:
        backend = "lexical"
    elif "lexical" in backends:
        backend = "gemma2_with_lexical"
    else:
        backend = semantic_backend(any(name.endswith("_rerank") for name in backends))
    return backend, final_ranked
