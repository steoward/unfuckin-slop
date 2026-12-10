"""Plan and export builds from verified sources used by the same model checkpoint."""

import hashlib
import json
import os
from pathlib import Path

import numpy as np

import semantic_index as semantic
from delivery_packet import export_packet
from palette_overlay import palette_overlay
from search_design_showcases import SOURCE_MATERIAL, exact_references
from source_bundle import sha256_file
from source_material import material_contract
from training_archive import covered_records, record_export_key, row_fingerprint


BACKEND = "gemma2_trained"
ADAPTER_FILES = {"adapter_config.json", "adapter_model.safetensors"}


def verified_checkpoint(checkpoint):
    coverage_bytes = (checkpoint / "coverage.json").read_bytes()
    report = json.loads(coverage_bytes)
    if not isinstance(report, dict):
        raise ValueError("Invalid checkpoint coverage document")
    file_hashes = report.get("adapter_sha256")
    if not isinstance(file_hashes, dict) or set(file_hashes) != ADAPTER_FILES:
        raise ValueError("The checkpoint must record hashes for its LoRA config and safetensors weights")
    if (checkpoint / "adapter_model.bin").exists():
        raise ValueError("The checkpoint has an ambiguous second adapter weight file")
    for name, expected in file_hashes.items():
        if sha256_file(checkpoint / name) != expected:
            raise ValueError(f"Checkpoint adapter differs from its recorded hash: {name}")

    snapshot = (checkpoint.parent / "training-archive" / "catalog.json").read_bytes()
    if hashlib.sha256(snapshot).hexdigest() != report.get("catalog_sha256"):
        raise ValueError("Archived catalog does not match the checkpoint hash")
    rows = json.loads(snapshot)
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("Invalid archived catalog records")
    if len({record_export_key(row["id"]) for row in rows}) != len(rows):
        raise ValueError("The archive contains duplicate or nonportable record IDs")
    coverage = covered_records(report.get("covered"))
    fingerprints = report.get("record_fingerprints")
    if not isinstance(fingerprints, dict) or set(fingerprints) != coverage.keys():
        raise ValueError("Checkpoint record fingerprints disagree with training coverage")
    verified = {row["id"] for row in rows
                if row["id"] in fingerprints and row_fingerprint(row) == fingerprints[row["id"]]}
    if verified != coverage.keys():
        raise ValueError("Checkpoint records disagree with the archived catalog")
    training = {"checkpoint_step": report["step"],
                "training_signature": report["training_signature"],
                "provenance": "checkpoint_record_fingerprints",
                "catalog_sha256": report["catalog_sha256"],
                "coverage_sha256": hashlib.sha256(coverage_bytes).hexdigest()}
    return rows, coverage, report, training


def verified_base(checkpoint, report=None):
    """Resolve and check the base model bound to this checkpoint."""
    config = json.loads((checkpoint / "adapter_config.json").read_bytes())
    if report is None:
        report = json.loads((checkpoint / "coverage.json").read_bytes())
    if not isinstance(config, dict) or config.get("peft_type") != "LORA":
        raise ValueError("The checkpoint adapter is not a LoRA")
    base = os.environ.get("UNFSLOP_MODEL") or semantic.MODEL_ID
    if base != semantic.MODEL_ID:
        weight = Path(base) / "model.safetensors"
        if sha256_file(weight) != semantic.OFFICIAL_MODEL_SHA256:
            raise ValueError("UNFSLOP_MODEL does not contain the official EmbeddingGemma 2 weights")
    if "base_model_key" in report:
        if report.get("base_model_revision") != semantic.REVISION:
            raise ValueError("The checkpoint does not bind the official EmbeddingGemma 2 revision")
        key = report["base_model_key"]
        if key != semantic.model_key(adapter=False) and key != semantic.model_key(adapter=False, legacy=True):
            raise ValueError("The configured base differs from the base recorded during training")
    else:
        original_base = config.get("base_model_name_or_path")
        same_base = (base == original_base or original_base and base != semantic.MODEL_ID
                     and original_base != semantic.MODEL_ID and Path(base).resolve() == Path(original_base).resolve())
        if not same_base:
            raise ValueError("Configure the original EmbeddingGemma 2 model directory for this older checkpoint")
    return base


def load_checkpoint_encoder(checkpoint):
    """Load one pinned EmbeddingGemma 2 base and this verified LoRA, privately."""
    verified_base(checkpoint)
    model = semantic.load_encoder(vision=False, adapter=False, fresh=True)
    if model[0].model.config.model_type != "embedding_gemma2":
        raise ValueError("The loaded base is not EmbeddingGemma 2")
    model.load_adapter(str(checkpoint))
    if not model[0].model.active_adapters():
        raise ValueError("Checkpoint adapter did not activate")
    model.eval()
    return model


def rendered_sources(row, delivery, coverage, report, tokenizer):
    """Check all actual chunks of each source file against positive training units."""
    record_id = row["id"]
    source_units = set(coverage.get("source_chunks", ()))
    payload_units = set(coverage.get("payload_chunks", ()))
    files = delivery["files"]
    matches = set()
    payload_path = row.get("source_training_file")
    payload_digest = delivery["payload_sha256"]
    # Older complete checkpoints record text IDs only. Accept the original file
    # only when the archived catalog explicitly maps its complete payload to it.
    legacy_complete = ("base_model_key" not in report and "payload_chunks" not in report["covered"]
                       and report.get("epoch", 0) >= 1 and report.get("next_batch") == 0
                       and record_id in coverage.get("text", ()))
    if payload_path and payload_digest:
        for file in files:
            if file["path"] != payload_path or file["sha256"] != payload_digest:
                continue
            units = {f"{record_id}:{payload_digest}:{offset}"
                     for offset, _ in enumerate(semantic.payload_chunks(tokenizer, file["content"]))}
            if units and (legacy_complete or units <= payload_units):
                matches.add(file["path"])
    if source_units:
        for file in files:
            units = {f"{record_id}:{file['sha256']}:{offset}:{file['path']}"
                     for offset, _ in enumerate(semantic.payload_chunks(tokenizer, file["content"]))}
            if units and units <= source_units:
                matches.add(file["path"])
    return matches


def eligible_source(row, coverage, report, model, scope):
    kind = SOURCE_MATERIAL.get(row.get("source_site"), "catalog_text")
    delivery = material_contract(row, kind, full=True)
    if delivery.get("bundle_status") != "verified":
        if delivery.get("bundle_error"):
            raise ValueError(delivery["bundle_error"])
        return None
    files = delivery["files"]
    composition = delivery.get("composition")
    if bool(composition) != (scope == "page"):
        return None
    text_paths = {file["path"] for file in files}
    if composition:
        entrypoint = composition["entrypoint"]
        region_sources = [text_paths.intersection(region["files"]) for region in composition["regions"]]
        if entrypoint not in text_paths or not all(region_sources):
            return None
        required = {entrypoint}.union(*region_sources)
    elif row.get("source_training_file"):
        required = {row["source_training_file"]}
    else:
        required = {file["path"] for file in files if file.get("build_input", True)}
    if not required:
        return None
    trained = rendered_sources(row, delivery, coverage, report, model.tokenizer)
    if not required <= trained:
        return None
    return {"row": row, "delivery": delivery, "source_paths": sorted(trained)}


def ranked(queries, candidates, model):
    """Use one model for both sides of the match. Raw cosine is not a fit guarantee."""
    documents = [semantic.document_text(candidate["row"]) for candidate in candidates]
    options = {"normalize_embeddings": True, "show_progress_bar": False}
    query_vectors = np.asarray(model.encode_query(queries, **options))
    document_vectors = np.asarray(model.encode_document(documents, **options))
    if (query_vectors.ndim != 2 or document_vectors.ndim != 2 or len(query_vectors) != len(queries)
            or len(document_vectors) != len(documents) or query_vectors.shape[1] != document_vectors.shape[1]
            or query_vectors.shape[1] != semantic.DIM or not np.isfinite(query_vectors).all()
            or not np.isfinite(document_vectors).all()
            or not np.linalg.norm(query_vectors, axis=1).all()
            or not np.linalg.norm(document_vectors, axis=1).all()):
        raise ValueError("EmbeddingGemma 2 returned invalid ranking vectors")
    scores = query_vectors @ document_vectors.T
    if not np.isfinite(scores).all():
        raise ValueError("EmbeddingGemma 2 returned non-finite ranking scores")
    return [sorted(zip(candidates, vector), key=lambda item: (-item[1], item[0]["row"]["id"]))
            for vector in scores]


def slot_matches(query, rows, options):
    exact = {row["id"] for row in exact_references(query, rows)}
    if exact or query.startswith(("http://", "https://")):
        return [(candidate, score) for candidate, score in options if candidate["row"]["id"] in exact]
    return options


def select_entry(candidate, score, query, coverage, report):
    row = candidate["row"]
    record_id = row["id"]
    return {"id": record_id, "title": row["title"], "source": row.get("source_site"),
            "url": row.get("source_url"), "score": float(score),
            "retrieval": {"backend": BACKEND, "query": query},
            "training": {"coverage": coverage[record_id], "source_paths": candidate["source_paths"],
                         "record_fingerprint": report["record_fingerprints"][record_id]},
            "delivery": candidate["delivery"], "record": {"media": []}}


def apply_palettes(entries, overrides):
    colors = {}
    for override in overrides:
        record_id, separator, assignment = override.partition(":")
        token, equal, color = assignment.partition("=")
        if not separator or not equal or record_id not in entries:
            raise ValueError("Palette override must be SELECTED_ID:--token=#hex")
        tokens = colors.setdefault(record_id, {})
        if token in tokens:
            raise ValueError(f"Repeated palette token {token} for {record_id}")
        tokens[token] = color
    for record_id, tokens in colors.items():
        delivery = entries[record_id]["delivery"]
        delivery["palette_overlay"] = palette_overlay(record_id, delivery["files"], tokens)


def build(args, brief, checkpoint, scope):
    rows, coverage, report, training = verified_checkpoint(checkpoint)
    if getattr(args, "require_exact", False) and not any(
        brief in (row["id"], row.get("source_url")) for row in rows
    ):
        raise ValueError("Plan requires an exact checkpoint record ID or source URL. Use unfslop compose for a new brief.")
    requests = getattr(args, "section", None) or []
    if scope == "component" and requests:
        raise ValueError("Supplementary sections require a page with explicitly declared extension slots")
    if len({name.casefold() for name, _ in requests}) != len(requests):
        raise ValueError("Section names must be unique")
    requested_slots = {name for name, _ in requests}
    model = load_checkpoint_encoder(checkpoint)
    candidates, unreadable = [], []
    for row in rows:
        units = coverage.get(row["id"], {})
        bundle = row.get("source_bundle")
        if not bundle or not (units.get("source_chunks") or units.get("payload_chunks") or units.get("text")):
            continue
        candidate_scope = "page" if bundle.get("composition") else "component"
        if candidate_scope != scope and not (requested_slots and candidate_scope == "component"):
            continue
        try:
            candidate = eligible_source(row, units, report, model, candidate_scope)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            unreadable.append(f"{row['id']}: {exc}")
            continue
        if candidate:
            candidate["scope"] = candidate_scope
            candidates.append(candidate)
    if not any(candidate["scope"] == scope for candidate in candidates):
        details = f" First source check: {unreadable[0]}" if unreadable else ""
        raise ValueError(f"No verified {scope} implementation was positively trained by this checkpoint.{details}")
    queries = [brief, *(query for _, query in requests)]
    primary_options, *section_options = ranked(queries, candidates, model)
    matching = slot_matches(brief, rows, primary_options)
    for candidate, score in matching:
        if candidate["scope"] != scope:
            continue
        composition = candidate["delivery"].get("composition") or {}
        if requested_slots <= set(composition.get("extension_slots", ())):
            anchor = select_entry(candidate, score, brief, coverage, report)
            break
    else:
        raise ValueError("No trained implementation matches the requested record and declared extension slots")

    options_by_slot = [
        (name, query, [(candidate, score) for candidate, score in slot_matches(query, rows, options)
                       if candidate["scope"] == "component" and candidate["row"]["id"] != anchor["id"]])
        for (name, query), options in zip(requests, section_options)
    ]
    assigned, used = {}, set()
    for name, query, options in sorted(options_by_slot, key=lambda slot: len(slot[2])):
        for candidate, score in options:
            if candidate["row"]["id"] not in used:
                selected = select_entry(candidate, score, query, coverage, report)
                assigned[name] = selected
                used.add(selected["id"])
                break
        else:
            raise ValueError(f"No distinct trained component was found for section {name}")
    sections = [{"name": name, "selected": assigned[name]} for name, _ in requests]
    entries = {entry["id"]: entry for entry in [anchor, *(section["selected"] for section in sections)]}

    apply_palettes(entries, getattr(args, "palette", None) or [])
    inference = {"backend": BACKEND, "model": semantic.MODEL_ID, "revision": semantic.REVISION,
                 "checkpoint": str(checkpoint), "record_ids": list(entries),
                 "adapter_sha256": report["adapter_sha256"], "candidate_count": len(candidates),
                 "brief_fit": "review_required"}
    packet = {"status": "ok", "build_allowed": True, "mode_scope": scope, "brief": brief,
              "inference": inference, "training": training, "backends": {scope: BACKEND},
              "blueprint": {"name": "page-blueprint" if scope == "page" else "component", "selected": anchor},
              "sections": sections}
    if sha256_file(checkpoint / "coverage.json") != training["coverage_sha256"] or any(
        sha256_file(checkpoint / name) != checksum for name, checksum in report["adapter_sha256"].items()
    ):
        raise ValueError("The checkpoint changed during inference")
    packet["export"] = export_packet(packet, args.export_dir)
    # The manifest contains full paths and hashes. Keep command output focused on selection.
    for entry in entries.values():
        entry.pop("record")
        entry["delivery"] = {key: value for key, value in entry["delivery"].items()
                             if key in {"tier", "bundle_status", "source_bundle", "composition", "source_file_count"}}
    return packet


def run(args, brief):
    """Return a build packet or a blocker. A failure never produces an export."""
    scope = getattr(args, "mode_scope", None) or "page"
    try:
        if not brief.strip() or scope not in {"page", "component"}:
            raise ValueError("Provide a brief and a page or component scope")
        if getattr(args, "reference", None):
            raise ValueError("Strict planning uses a text brief. Checkpoint-bound screenshot ranking is unavailable")
        if not getattr(args, "export_dir", None):
            raise ValueError("Pass --export-dir with a new private directory")
        destination = Path(args.export_dir)
        if destination.exists() or destination.is_symlink():
            raise ValueError(f"Export destination already exists: {destination}")
        location = getattr(args, "checkpoint", None) or os.environ.get("UNFSLOP_CHECKPOINT")
        if not location:
            raise ValueError("Connect a full training checkpoint with unfslop setup --checkpoint STEP, or pass --checkpoint STEP")
        return build(args, brief, Path(location).resolve(), scope)
    except (OSError, ValueError, KeyError, TypeError, ImportError, RuntimeError) as exc:
        return {"status": "blocked", "build_allowed": False, "mode_scope": scope, "reason": str(exc)}
