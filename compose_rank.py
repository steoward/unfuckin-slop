"""Rank each requested UI element with the same pinned catalog encoder."""

from functools import cache
import os
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

import semantic_index as semantic
from source_bundle import sha256_file


def lexical_scores(rows, queries):
    documents = [f"{row['title']} {semantic.document_text(row)}" for row in rows]
    try:
        vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))
        index = vectorizer.fit_transform(documents)
    except ValueError:
        return np.zeros((len(rows), len(queries)))
    return (index @ vectorizer.transform(queries).T).toarray()


def pinned_base():
    source = os.environ.get("UNFSLOP_MODEL") or semantic.MODEL_ID
    if source != semantic.MODEL_ID:
        if sha256_file(Path(source) / "model.safetensors") != semantic.OFFICIAL_MODEL_SHA256:
            raise ValueError("The configured base is not the pinned EmbeddingGemma 2")
    return source


@cache
def base_encoder():
    pinned_base()
    model = semantic.load_encoder(vision=False, adapter=False)
    if model[0].model.config.model_type != "embedding_gemma2":
        raise ValueError("The loaded type is not EmbeddingGemma 2")
    return model


@cache
def query_vectors(queries):
    vectors = base_encoder().encode_query(list(queries), normalize_embeddings=True, show_progress_bar=False)
    return np.asarray(vectors)


@cache
def indexed_catalog(pool):
    try:
        index = semantic.open_index(pool, adapter=False, allow_appended=True)
        if index is not None:
            rows = semantic.canonical_rows(pool)[:len(index.text)]
            return index, {row["id"]: i for i, row in enumerate(rows)}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None, {}


def semantic_scores(pool, records, queries, limit):
    label = "showcases" if pool == "designs" else pool
    index, positions = indexed_catalog(label)
    indexed = [row for row in records if row["id"] in positions]
    candidates = [row for row in records if row["id"] not in positions]
    vectors = query_vectors(tuple(queries))
    indexed_scores = np.empty((0, len(queries)), dtype=np.float32)
    if indexed:
        indices = [positions[row["id"]] for row in indexed]
        indexed_scores = np.column_stack([index.rank_text(indices, vector) for vector in vectors])
    if not candidates:
        return indexed, indexed_scores, False

    # Without a compatible index, encode all small pools and bound work on large ones.
    narrowed = len(candidates) > 256
    if narrowed:
        lexical = lexical_scores(candidates, queries)
        per_query = max(32, limit * 4)
        indices = np.argsort(-lexical, axis=0, kind="stable")[:per_query, :]
        candidates = [candidates[i] for i in sorted(set(indices.ravel()))]
    model = base_encoder()
    documents = [semantic.document_text(row) for row in candidates]
    encoded = model.encode_document(documents, normalize_embeddings=True, show_progress_bar=False)
    scores = np.asarray(encoded) @ vectors.T
    return indexed + candidates, np.concatenate((indexed_scores, scores), axis=0), narrowed


def rank_slots(catalogs, queries, limit):
    ranked = [[] for _ in queries]
    backends = set()
    for pool, records in catalogs.items():
        if not records:
            continue
        try:
            candidates, scores, narrowed = semantic_scores(pool, records, queries, limit)
            if scores.shape != (len(candidates), len(queries)) or not np.isfinite(scores).all():
                raise ValueError("Invalid similarity scores")
            backend = "gemma2_rerank" if narrowed else "gemma2_base"
        except (ImportError, OSError, ValueError, KeyError, TypeError, RuntimeError):
            candidates, scores = records, lexical_scores(records, queries)
            backend = "lexical"
        backends.add(backend)
        for slot, scores_for_slot in zip(ranked, scores.T):
            # Semantic cosine and lexical overlap have different scales.
            slot.extend((row, pool, float(score), backend != "lexical")
                        for row, score in zip(candidates, scores_for_slot)
                        if backend != "lexical" or score > 0)
    for candidates in ranked:
        candidates.sort(key=lambda item: (not item[3], -item[2], item[0]["id"]))
    if backends == {"lexical"} or not backends:
        backend = "lexical"
    elif "lexical" in backends:
        backend = "gemma2_with_lexical"
    else:
        backend = "gemma2_rerank" if "gemma2_rerank" in backends else "gemma2_base"
    return backend, [[item[:3] for item in candidates[:limit]] for candidates in ranked]
