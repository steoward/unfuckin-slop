"""EmbeddingGemma 2 retrieval over private text and visual catalog assets."""
from functools import cache, lru_cache
import hashlib
from itertools import islice
import json
import os
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import NamedTuple
from zipfile import BadZipFile

import numpy as np

from visual_annotations import annotation_text

MODEL_ID = "google/embeddinggemma-2"
REVISION = "f9972ac22e696a105c482202646979e33e4b5a1e"
OFFICIAL_MODEL_SHA256 = "197a32965d4b1105faf060417baa899e193fb73cd401f42ec9295234d5553d79"
# Git blob IDs and LFS SHA-256 IDs from the pinned Hub revision. Local copies
# can use indexes produced on a different machine after these files match.
OFFICIAL_MODEL_FILES = {
    "1_Pooling/config.json": "2730fc1de168630e474c4066987f46d091de2189",
    "2_Normalize/config.json": "8babba92405167e8718211dc51f44fb117e423e4",
    "chat_template.jinja": "8df4ab8961aa08b66b470c5adbdc51374aabb63b",
    "config.json": "dc524b2cbef566d66d8533c67dc68a6a8f5d340a",
    "config_sentence_transformers.json": "ba7dd4d5481cbaf271d5e8d1ad4271c5a45d2fd7",
    "model.safetensors": OFFICIAL_MODEL_SHA256,
    "modules.json": "1ab20c8ab29b8338488b415e5c09af14b742fe3d",
    "preprocessor_config.json": "4adff307a29874c969eda7edb5d3f07faaef879d",
    "processor_config.json": "63043a5a2fd2e25a2fc5336fcdaf24e515d12289",
    "sentence_bert_config.json": "b3b98f8308641875fca1e4ddbfae5f38996bb54f",
    "tokenizer.json": "4d777ef5bdc1aa36227abdfb77c3e49e7b9c892d16e1b6bda41c393504828be4",
    "tokenizer.model": "e594c8a90eb08d8bda498ff4747977dc827ae0c3c56b5c0d41a605a22d02ef03",
    "tokenizer_config.json": "a9afd12fb3ca2c418fd405320ace85ad46748d03",
}
DIM = 768
INDEX_VERSION = 2
PAYLOAD_WINDOW_TOKENS = 384
VISUAL_WINDOW_SECONDS = 8
VISUAL_CACHE_VERSION = 2
DATA_DIR = Path(__file__).resolve().parent / "design_showcases"


def data_dir():
    return Path(os.environ.get("UNFSLOP_LIBRARY_DATA") or DATA_DIR)


def media_dir():
    return Path(os.environ.get("UNFSLOP_MEDIA_ROOT") or data_dir() / "media")


def file_identity(path):
    path = path.resolve()
    stat = path.stat()
    return path, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size


@lru_cache(maxsize=128)
def file_sha256(identity):
    with identity[0].open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checkpoint_files(root, files):
    entries = [(path.relative_to(root).as_posix(), file_sha256(file_identity(path))) for path in sorted(files)]
    return hashlib.sha256(json.dumps(entries).encode()).hexdigest()


@cache
def pinned_files_match(root, file_state):
    for name, size, _, _ in file_state:
        expected = OFFICIAL_MODEL_FILES[name]
        path = root / name
        if len(expected) == 64:
            actual = file_sha256(file_identity(path))
        else:
            digest = hashlib.sha1(f"blob {size}\0".encode())
            with path.open("rb") as stream:
                actual = hashlib.file_digest(stream, lambda: digest).hexdigest()
        if actual != expected:
            return False
    return True


def is_pinned_snapshot(root):
    allowed = OFFICIAL_MODEL_FILES.keys() | {"README.md", "LICENSE", ".gitattributes"}
    if any(path.relative_to(root).as_posix() not in allowed
           for path in checkpoint_paths(root)):
        return False
    try:
        state = [(name, (root / name).stat()) for name in OFFICIAL_MODEL_FILES]
    except FileNotFoundError:
        return False
    return pinned_files_match(root, tuple((name, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                                          for name, info in state))


def checkpoint_paths(root):
    return [path for path in root.rglob("*") if path.is_file()
            and not {".git", ".cache"}.intersection(path.relative_to(root).parts)]


def model_key(adapter=True, *, legacy=False):
    source = os.environ.get("UNFSLOP_MODEL") or MODEL_ID
    base = REVISION
    if source != MODEL_ID:
        root = Path(source).resolve()
        if legacy or not is_pinned_snapshot(root):
            files = checkpoint_paths(root)
            if not files:
                raise FileNotFoundError(f"No local model checkpoint files in {root}")
            base = checkpoint_files(root, files)
    if not adapter or not (location := os.environ.get("UNFSLOP_ADAPTER")):
        return base
    root = Path(location).resolve()
    return hashlib.sha256(f"{base}:{checkpoint_files(root, adapter_files(root))}".encode()).hexdigest()


def adapter_files(root):
    weights = [root / name for name in ("adapter_model.safetensors", "adapter_model.bin")
               if (root / name).is_file()]
    config = root / "adapter_config.json"
    if not config.is_file() or not weights:
        raise FileNotFoundError(f"Missing adapter configuration or weights in {root}")
    head = root / "design_head.npz"
    return [config, *weights, *([head] if head.is_file() else [])]


class DesignEncoder:
    """Gemma Design projects metadata only. Payload chunks keep the LoRA text space."""

    def __init__(self, encoder, path):
        self.encoder = encoder
        with np.load(path, allow_pickle=False) as head:
            self.mix = head["mix"]
            self.projection = head["projection"]
        if (self.mix.shape != (2, 4) or self.projection.shape != (DIM, DIM)
                or not np.isfinite(self.projection).all() or not np.isfinite(self.mix).all()
                or np.any(self.mix < 0) or not np.allclose(self.mix.sum(axis=1), 1)):
            raise ValueError("Invalid Gemma Design projection")

    def __getattr__(self, name):
        return getattr(self.encoder, name)

    def __getitem__(self, key):
        return self.encoder[key]

    @staticmethod
    def fields(text):
        lines = text.splitlines()
        if len(lines) < 3:
            return text, text, 0
        words = lines[2].split()
        long = len(words) > 32
        summary = " ".join(words[:16]) if long else lines[0].split(" · ")[0] + ". " + lines[2]
        return " ".join(words[:32]), summary, int(long)

    def project(self, long, doc, lead, full, summary):
        weights = self.mix[np.asarray(long, dtype=np.intp)]
        vectors = sum(x * weights[:, i:i+1] for i, x in enumerate((doc, lead, full, summary)))
        vectors += vectors @ self.projection
        vectors /= np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)
        return validate_embeddings(vectors, len(long))

    def encode_document(self, texts, *, batch_size=32, normalize_embeddings=True,
                        show_progress_bar=False, convert_to_tensor=False):
        single = isinstance(texts, str)
        texts = [texts] if single else list(texts)
        if texts:
            leads, summaries, lengths = zip(*(self.fields(text) for text in texts))
            options = dict(batch_size=batch_size, normalize_embeddings=True, show_progress_bar=show_progress_bar)
            doc = self.encoder.encode_document(texts, **options)
            others = [self.encoder.encode_query(list(values), **options) for values in (leads, texts, summaries)]
            vectors = self.project(lengths, doc, *others)
        else:
            vectors = np.empty((0, DIM), dtype=np.float32)
        if convert_to_tensor:
            import torch
            vectors = torch.from_numpy(vectors).to(self.encoder.device)
        return vectors[0] if single else vectors


def load_encoder(vision=False, adapter=True, *, fresh=False):
    source = os.environ.get("UNFSLOP_MODEL") or MODEL_ID
    if source != MODEL_ID:
        source = str(Path(source).resolve())
    device = os.environ.get("UNFSLOP_DEVICE") or "auto"
    location = os.environ.get("UNFSLOP_ADAPTER") if adapter else None
    adapter_path = str(Path(location).resolve()) if location else None
    offline = os.environ.get("UNFSLOP_OFFLINE") == "1"
    if fresh:
        return create_encoder(source, device, adapter_path, vision, offline)
    return cached_encoder(source, device, adapter_path, vision, offline, model_key(adapter=adapter))


def create_encoder(source, device, adapter_path, vision, offline):
    from sentence_transformers import SentenceTransformer
    import torch

    if source != MODEL_ID and not Path(source).is_dir():
        raise FileNotFoundError(f"Local model directory not found: {source}")
    if adapter_path:
        adapter_files(Path(adapter_path))
    config = {"audio_config": None}
    if not vision:
        config["vision_config"] = None
    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    if device.startswith("cuda") and not torch.cuda.is_available():
        raise ValueError("CUDA is unavailable in this PyTorch installation. Select cpu or install CUDA-enabled PyTorch.")
    if device == "mps" and not torch.backends.mps.is_available():
        raise ValueError("MPS is unavailable in this PyTorch installation. Select cpu.")
    if device == "cpu":
        torch.set_num_threads(min(6, os.cpu_count() or 1))
    bf16 = device.startswith("cuda") and torch.cuda.is_bf16_supported(including_emulation=False)
    model = SentenceTransformer(
        source, revision=REVISION if source == MODEL_ID else None, device=device,
        local_files_only=offline or source != MODEL_ID,
        config_kwargs=config, model_kwargs={"dtype": "bfloat16" if bf16 else "float32"},
    )
    if model[0].model.config.model_type != "embedding_gemma2":
        raise ValueError("The loaded model is not EmbeddingGemma 2")
    if adapter_path:
        head = Path(adapter_path) / "design_head.npz"
        # This text-only specialization keeps the original multimodal encoder
        # for both visual windows and screenshot queries.
        if not (vision and head.is_file()):
            model.load_adapter(adapter_path)
            if head.is_file():
                model = DesignEncoder(model, head)
    return model


@lru_cache(maxsize=2)
def cached_encoder(source, device, adapter_path, vision, offline, fingerprint):
    # Fingerprint is part of the cache key so replacing weights reloads the model.
    return create_encoder(source, device, adapter_path, vision, offline)


def validate_embeddings(vectors, size):
    if (vectors.shape != (size, DIM) or not np.isfinite(vectors).all()
            or not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-3)):
        raise ValueError("EmbeddingGemma 2 returned invalid or unnormalized vectors")
    return vectors


def query_vectors(queries, reference=None, *, batch_size=16):
    model = load_encoder(vision=reference is not None)
    if reference is None:
        return model.encode_query(queries, batch_size=batch_size, normalize_embeddings=True, show_progress_bar=False)
    from PIL import Image

    with Image.open(reference) as image:
        pixels = image.convert("RGB")
    return model.encode(
        [{"text": model.prompts["query"] + query, "image": pixels} for query in queries],
        batch_size=batch_size, normalize_embeddings=True, show_progress_bar=False,
    )


def canonical_rows(pool):
    return json.loads((data_dir() / f"{pool}_meta.json").read_text(encoding="utf-8"))


def document_text(row):
    tags = ", ".join(row.get("tags") or [])
    return "\n".join(filter(None, (row["title"], row.get("category"), row.get("description"), tags, annotation_text(row))))


def row_digest(rows):
    values = [(row["id"], document_text(row),
               [(asset["kind"], asset["path"], asset["sha256"]) for asset in row.get("media", [])])
              for row in rows]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def payload_chunks(tokenizer, payload):
    tokens = tokenizer.encode(payload, add_special_tokens=False, truncation=False, verbose=False)
    for offset in range(0, len(tokens), PAYLOAD_WINDOW_TOKENS):
        yield tokenizer.decode(tokens[offset:offset + PAYLOAD_WINDOW_TOKENS], skip_special_tokens=True)


def index_digest(rows):
    checksum = hashlib.sha256(f"{INDEX_VERSION}:{PAYLOAD_WINDOW_TOKENS}:{row_digest(rows)}".encode())
    for row in rows:
        checksum.update(hashlib.sha256((row.get("full_prompt") or "").encode()).digest())
    return checksum.hexdigest()


class Index(NamedTuple):
    text: np.ndarray
    visual: np.ndarray
    owners: np.ndarray
    asset_indices: np.ndarray
    starts: np.ndarray
    chunks: np.ndarray | None = None
    chunk_owners: np.ndarray | None = None

    def rank_text(self, indices, vector):
        text = self.text[indices] @ vector
        if self.chunks is not None and self.chunks.size:
            best_chunks = np.full(len(self.text), -np.inf, dtype=text.dtype)
            np.maximum.at(best_chunks, self.chunk_owners, self.chunks @ vector)
            text = np.maximum(text, best_chunks[indices])
        return text

    def rank_text_blended(self, indices, vector, *, meta_weight=0.55):
        """Combine whole-record metadata fit with best payload chunk fit."""
        text = self.text[indices] @ vector
        if self.chunks is not None and self.chunks.size:
            best_chunks = np.full(len(self.text), -np.inf, dtype=text.dtype)
            np.maximum.at(best_chunks, self.chunk_owners, self.chunks @ vector)
            chunk = best_chunks[indices]
            return np.where(np.isfinite(chunk), meta_weight * text + (1.0 - meta_weight) * np.maximum(chunk, text * 0.5), text)
        return text

    def rank(self, indices, vector, *, asset_available=None):
        text = self.rank_text(indices, vector)
        best = {}
        if self.visual.size:
            candidates = set(indices)
            for slot, score in enumerate(self.visual @ vector):
                owner = int(self.owners[slot])
                if owner not in candidates or (owner in best and score <= best[owner][0]):
                    continue
                asset = int(self.asset_indices[slot])
                if asset_available is None or asset_available(owner, asset):
                    best[owner] = (float(score), asset, float(self.starts[slot]))
        return text, best


def index_path(pool):
    return Path(os.environ.get("UNFSLOP_INDEX_ROOT") or data_dir()) / f"{pool}_gemma2.npz"


def open_index(pool, *, adapter=True, allow_appended=False):
    try:
        index_file = file_identity(index_path(pool))
    except FileNotFoundError:
        return None
    catalog_file = file_identity(data_dir() / f"{pool}_meta.json")
    return read_index(index_file, catalog_file, model_key(adapter=adapter), adapter, allow_appended)


@lru_cache(maxsize=4)
def read_index(index_file, catalog_file, checkpoint, adapter, allow_appended):
    path = index_file[0]
    try:
        with np.load(path, allow_pickle=False) as value:
            version = value["version"].item() if "version" in value else 1
            if version not in (1, INDEX_VERSION):
                raise ValueError(f"{path.name} has an unsupported index version; rebuild it")
            rows = json.loads(catalog_file[0].read_text(encoding="utf-8"))
            if allow_appended and len(value["text"]) < len(rows):
                rows = rows[:len(value["text"])]
            corpus = row_digest(rows) if version == 1 else index_digest(rows)
            fingerprint = value["model"].item()
            if fingerprint != checkpoint and fingerprint != model_key(adapter=adapter, legacy=True):
                raise ValueError(f"{path.name} does not match the configured checkpoint; rebuild it")
            if value["corpus"].item() != corpus:
                raise ValueError(f"{path.name} does not match the configured catalog; rebuild it")
            fields = Index._fields[:5] if version == 1 else Index._fields
            index = Index(*(value[name] for name in fields))
    except (BadZipFile, EOFError, KeyError) as exc:
        raise ValueError(f"{path.name} contains an unreadable index; rebuild it") from exc
    validate_index(path, rows, index)
    return index


def validate_index(path, rows, index):
    def fail():
        raise ValueError(f"{path.name} contains invalid embedding data; rebuild it")

    for vectors in (index.text, index.visual, index.chunks):
        if vectors is not None and (vectors.ndim != 2 or vectors.shape[1] != DIM
                                    or vectors.dtype.kind != "f" or not np.isfinite(vectors).all()):
            fail()
    if len(index.text) != len(rows):
        fail()
    for keys, length, maximum in (
        (index.owners, len(index.visual), len(rows)),
        (index.asset_indices, len(index.visual), max((len(row.get("media", [])) for row in rows), default=0)),
        (index.chunk_owners, 0 if index.chunks is None else len(index.chunks), len(rows)),
    ):
        if keys is None and length == 0:
            continue
        if keys is None or keys.shape != (length,) or (length and (keys.dtype.kind not in "iu" or keys.min() < 0
                                                  or keys.max() >= maximum)):
            fail()
    if index.starts.shape != (len(index.visual),) or index.starts.dtype.kind not in "fiu" or (
        not np.isfinite(index.starts).all() or np.any(index.starts < 0)
    ):
        fail()
    if any(asset >= len(rows[owner].get("media", []))
           for owner, asset in zip(index.owners, index.asset_indices)):
        fail()


def configured_index(pool):
    index = open_index(pool, allow_appended=True)
    if index is None and (os.environ.get("UNFSLOP_ADAPTER") or os.environ.get("UNFSLOP_INDEX_ROOT")):
        if canonical_rows(pool):
            reason = "adapter index" if os.environ.get("UNFSLOP_ADAPTER") else "index"
            raise FileNotFoundError(f"Missing {reason} {index_path(pool)}; rebuild it with the configured model")
    return index


def retrieval_index(pool):
    index = configured_index(pool)
    if index is None:
        return None
    rows = canonical_rows(pool)[len(index.text):]
    if not rows:
        return index
    model = load_encoder()
    text = model.encode_document([document_text(row) for row in rows], normalize_embeddings=True,
                                 show_progress_bar=False)
    chunks, owners = encode_payloads(model, rows, 16)
    if index.chunks is not None:
        chunks = np.concatenate((index.chunks, chunks))
        owners = np.concatenate((index.chunk_owners, owners + len(index.text)))
    else:
        owners += len(index.text)
    return index._replace(text=np.concatenate((index.text, text)), chunks=chunks, chunk_owners=owners)


def media_path(asset):
    root = media_dir().resolve()
    path = (root / asset["path"]).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise FileNotFoundError(f"Media file missing from {root}: {asset['path']}")
    return path


def media_windows(asset):
    """Yield a still image or consecutive windows at one sampled frame per second."""
    yield from decode_media_windows(asset["kind"], verified_media_path(asset))


def verified_media_path(asset):
    path = media_path(asset)
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != asset["sha256"]:
        raise ValueError(f"Media changed since catalog import: {path}")
    return path


def decode_media_windows(kind, path):
    from PIL import Image

    if kind == "image":
        with Image.open(path) as image:
            yield 0.0, {"image": image.convert("RGB")}
        return
    with TemporaryDirectory(prefix="unfslop-frames-") as folder:
        directory = Path(folder)
        subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(path), "-an",
             "-vf", "fps=1:round=up,scale=w=768:h=768:force_original_aspect_ratio=decrease",
             "-start_number", "0", str(directory / "%09d.jpg")],
            check=True, capture_output=True,
        )
        frames = sorted(directory.glob("*.jpg"))
        if not frames:
            raise ValueError(f"No frames decoded: {path}")
        for start in range(0, len(frames), VISUAL_WINDOW_SECONDS):
            images = []
            for frame in frames[start:start + VISUAL_WINDOW_SECONDS]:
                with Image.open(frame) as image:
                    images.append(image.convert("RGB"))
            yield float(start), {"video": images}


def save_index(path, **arrays):
    with NamedTemporaryFile(dir=path.parent, suffix=".npz", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        np.savez(temporary, **arrays)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def encode_asset(model, asset, checkpoint, cache_dir):
    path = verified_media_path(asset)
    cached = None
    if cache_dir is not None:
        cache_key = f"{VISUAL_CACHE_VERSION}-{checkpoint}-{asset['kind']}-{asset['sha256']}"
        cached = cache_dir / f"{cache_key}.npz"
        if cached.is_file():
            with np.load(cached, allow_pickle=False) as arrays:
                return arrays["starts"], arrays["visual"]
    starts, visual = [], []
    for start, inputs in decode_media_windows(asset["kind"], path):
        starts.append(start)
        visual.append(model.encode(inputs, normalize_embeddings=True, show_progress_bar=False))
    starts, visual = np.asarray(starts), np.asarray(visual, dtype=np.float32)
    if cached is not None:
        save_index(cached, starts=starts, visual=visual)
    return starts, visual


def encode_payloads(model, rows, batch_size):
    if isinstance(model, DesignEncoder):
        model = model.encoder
    entries = ((owner, chunk) for owner, row in enumerate(rows)
               if (payload := row.get("full_prompt"))
               for chunk in payload_chunks(model.tokenizer, payload))
    embeddings, owners = [], []
    while batch := list(islice(entries, batch_size)):
        batch_owners, texts = zip(*batch)
        vectors = model.encode_document(list(texts), normalize_embeddings=True,
                                        batch_size=batch_size, show_progress_bar=False)
        embeddings.append(np.asarray(vectors, dtype=np.float32))
        owners.extend(batch_owners)
    chunks = np.concatenate(embeddings) if embeddings else np.empty((0, DIM), dtype=np.float32)
    return chunks, np.asarray(owners, dtype=np.intp)


def build_index(pool, batch_size, visual_cache=None, *, text_only=False, text_cache=None):
    if batch_size < 1:
        raise ValueError("Batch size must be positive")
    rows = canonical_rows(pool)
    media = [(owner, index, asset) for owner, row in enumerate(rows)
             for index, asset in enumerate(row.get("media", []))]
    if text_only:
        media = []
    checkpoint = model_key()
    if not rows:
        raise ValueError(f"Cannot build an index for the empty {pool} catalog")
    # Use the same text encoder for text-only and multimodal builds so either
    # run can resume the other's shards without repeating the text work.
    model = load_encoder()
    if text_cache is None:
        text = model.encode_document(
            [document_text(row) for row in rows], normalize_embeddings=True,
            batch_size=batch_size, show_progress_bar=True,
        )
        chunks, chunk_owners = encode_payloads(model, rows, batch_size)
    else:
        # Persist bounded, content-addressed shards. A cancelled run can restart
        # without re-encoding completed rows; changing any input invalidates it.
        text_cache.mkdir(parents=True, exist_ok=True)
        texts, payloads, payload_owners = [], [], []
        shard_rows = 32
        for start in range(0, len(rows), shard_rows):
            batch = rows[start:start + shard_rows]
            key = hashlib.sha256(f"{checkpoint}:False:{index_digest(batch)}".encode()).hexdigest()
            shard = text_cache / f"{pool}-{key}.npz"
            if not shard.exists():
                t = model.encode_document([document_text(row) for row in batch], normalize_embeddings=True,
                                          batch_size=batch_size, show_progress_bar=False)
                c, o = encode_payloads(model, batch, batch_size)
                save_index(shard, text=t, chunks=c, chunk_owners=o)
            with np.load(shard, allow_pickle=False) as saved:
                texts.append(saved["text"])
                payloads.append(saved["chunks"])
                payload_owners.append(saved["chunk_owners"] + start)
            print(f"{pool} text records: {min(start + shard_rows, len(rows))}/{len(rows)}", flush=True)
        text = np.concatenate(texts)
        chunks = np.concatenate(payloads)
        chunk_owners = np.concatenate(payload_owners)

    if visual_cache is not None:
        visual_cache.mkdir(parents=True, exist_ok=True)
    visual, owners, asset_indices, starts = [], [], [], []
    failures = []
    if media:
        model = load_encoder(vision=True)
    for completed, (owner, index, asset) in enumerate(media, 1):
        try:
            times, vectors = encode_asset(model, asset, checkpoint, visual_cache)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            message = f"{rows[owner]['id']} ({asset['path']}): {exc}"
            failures.append(message)
            print(f"Visual asset failed: {message}", flush=True)
        else:
            visual.extend(vectors)
            starts.extend(times)
            owners.extend([owner] * len(times))
            asset_indices.extend([index] * len(times))
        if completed % 25 == 0 or completed == len(media):
            print(f"Visual assets: {completed}/{len(media)} ({len(visual)} windows; {len(failures)} failures)", flush=True)
    if failures:
        raise RuntimeError(f"{len(failures)}/{len(media)} media assets failed; the existing index was preserved")
    path = index_path(pool)
    path.parent.mkdir(parents=True, exist_ok=True)
    save_index(path, version=INDEX_VERSION, model=checkpoint, corpus=index_digest(rows), text=text,
               visual_coverage="text_only" if text_only else "all_local_media",
               chunks=chunks, chunk_owners=chunk_owners,
               visual=np.asarray(visual, dtype=np.float32).reshape(-1, DIM),
               owners=owners, asset_indices=asset_indices, starts=starts)
    print(f"{path}: {len(rows)} text records, {len(chunks)} payload chunks, "
          f"{len(visual)} visual windows", flush=True)


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("rebuild", "rebuild-components"))
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--visual-cache", type=Path, help="Reuse previously encoded assets during a rebuild")
    parser.add_argument("--text-cache", type=Path, help="Save resumable content-addressed text shards")
    parser.add_argument("--text-only", action="store_true", help="Index all text but explicitly omit local visual windows")
    args = parser.parse_args()
    build_index("components" if args.operation == "rebuild-components" else "showcases",
                args.batch_size, args.visual_cache, text_only=args.text_only, text_cache=args.text_cache)


if __name__ == "__main__":
    main()
