"""Return checkpoint-bound catalog material without running the model."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from delivery_packet import export_packet
from palette_overlay import palette_overlay
from semantic_index import (
    VISUAL_CACHE_VERSION, VISUAL_WINDOW_SECONDS, canonical_rows, document_text, model_key, row_digest,
)
from search_design_showcases import SOURCE_MATERIAL
from source_bundle import safe_relative, sha256_file
from source_material import material_contract


def record_export_key(record_id):
    target = safe_relative(record_id)
    if len(target.parts) != 1 or target.name != record_id or record_id.endswith((" ", ".")):
        raise ValueError(f"Training record must have a portable export ID: {record_id}")
    return record_id.casefold()


def reference_query(row):
    return " | ".join(filter(None, (row["title"], row.get("category"), ", ".join(row.get("tags") or []))))


def legacy_document(row):
    return "\n".join(filter(None, (row["title"], row.get("category"), row.get("description"),
                                    ", ".join(row.get("tags") or []))))


def training_signature(rows, batch_size, use_media, *, legacy=False):
    if legacy:
        values = [(row["id"], legacy_document(row),
                   [(asset["kind"], asset["path"], asset["sha256"]) for asset in row.get("media", [])]) for row in rows]
        corpus = hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()
        key = f"coverage-v1:{corpus}:{batch_size}:{use_media}"
    else:
        key = (f"coverage-v2:{model_key(adapter=False)}:{row_digest(rows)}:"
               f"{batch_size}:{use_media}:{VISUAL_CACHE_VERSION}:{VISUAL_WINDOW_SECONDS}")
    checksum = hashlib.sha256(key.encode())
    for row in rows:
        checksum.update(hashlib.sha256((row.get("full_prompt") or "").encode()).digest())
    return checksum.hexdigest()


def row_fingerprint(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def save_catalog_snapshot(output, rows):
    snapshot = output / "training-archive"
    contents = json.dumps(rows, ensure_ascii=False).encode()
    digest = hashlib.sha256(contents).hexdigest()
    output.mkdir(parents=True, exist_ok=True)
    if not snapshot.exists():
        with TemporaryDirectory(prefix=".archive-", dir=output) as temporary:
            stage = Path(temporary) / "archive"
            stage.mkdir()
            (stage / "catalog.json").write_bytes(contents)
            stage.rename(snapshot)
    if sha256_file(snapshot / "catalog.json") != digest:
        raise ValueError(f"Existing training archive contains a different catalog: {snapshot}")
    return digest


def covered_records(coverage):
    if not isinstance(coverage, dict):
        raise ValueError("This checkpoint did not record the IDs it trained on")
    records = {}
    for kind in ("text", "negative_text", "source_chunks", "payload_chunks", "image", "video", "image_windows", "video_windows"):
        for item in coverage.get(kind, []):
            record_id = item if kind in {"text", "negative_text"} else item.partition(":")[0]
            records.setdefault(record_id, {}).setdefault(kind, []).append(item)
    if not records:
        raise ValueError("The checkpoint has no recorded training IDs")
    return records


def extract(args):
    path = args.checkpoint / "coverage.json"
    coverage_bytes = path.read_bytes()
    report = json.loads(coverage_bytes)
    for file, digest in report.get("adapter_sha256", {}).items():
        if file not in {"adapter_config.json", "adapter_model.safetensors", "adapter_model.bin"}:
            raise ValueError(f"Unexpected adapter file in coverage: {file}")
        if sha256_file(args.checkpoint / file) != digest:
            raise ValueError(f"Checkpoint adapter differs from its training record: {file}")
    tracked = covered_records(report.get("covered"))
    positives = {record_id for record_id, coverage in tracked.items() if coverage.keys() - {"negative_text"}}
    if not positives:
        raise ValueError("The checkpoint has no positively trained records")
    record_ids = sorted(positives) if args.all else args.record
    if len(set(record_ids)) != len(record_ids):
        raise ValueError("Choose each record ID only once")
    selected_ids = record_ids or sorted(positives)
    if len({record_export_key(record_id) for record_id in selected_ids}) != len(selected_ids):
        raise ValueError("Record IDs collide when exported to a case-insensitive filesystem")
    unknown = set(selected_ids) - tracked.keys()
    if unknown:
        raise ValueError(f"IDs absent from checkpoint coverage: {', '.join(sorted(unknown))}")
    if negative_only := set(selected_ids) - positives:
        raise ValueError(f"IDs used only as training negatives: {', '.join(sorted(negative_only))}")
    palettes = {}
    for override in args.palette:
        record_id, sep, assignment = override.partition(":")
        token, equal, color = assignment.partition("=")
        if not sep or not equal or record_id not in record_ids:
            raise ValueError("Palette override must be SELECTED_ID:--token=#hex")
        colors = palettes.setdefault(record_id, {})
        if token in colors:
            raise ValueError(f"Repeated palette token {token} for {record_id}")
        colors[token] = color
    snapshot = args.checkpoint.parent / "training-archive" / "catalog.json"
    fingerprints = report.get("record_fingerprints")
    if fingerprints is not None and snapshot.is_file():
        contents = snapshot.read_bytes()
        if hashlib.sha256(contents).hexdigest() != report.get("catalog_sha256"):
            raise ValueError("Archived catalog does not match the checkpoint hash")
        rows = json.loads(contents)
    else:
        rows = canonical_rows("showcases")
        if fingerprints is not None or args.legacy_limit is None or len(rows) < args.legacy_limit:
            rows += canonical_rows("components")
    catalog = {row["id"]: row for row in rows}
    if len(catalog) != len(rows):
        raise ValueError("The catalog contains duplicate reference IDs")
    use_v1_text = False
    if fingerprints is None:
        if args.legacy_batch_size is None:
            raise ValueError("Legacy checkpoint: pass its original --legacy-batch-size, --legacy-limit and --legacy-text-only settings")
        original_rows = rows[:args.legacy_limit]
        use_media = not args.legacy_text_only and any(row.get("media") for row in original_rows)
        signature = report["training_signature"]
        use_v1_text = training_signature(original_rows, args.legacy_batch_size, use_media, legacy=True) == signature
        if not use_v1_text and training_signature(original_rows, args.legacy_batch_size, use_media) != signature:
            raise ValueError("The catalog and legacy training settings do not match the checkpoint signature")
        allowed = {row["id"] for row in original_rows}
        archive = "legacy_corpus_signature"
    else:
        if not isinstance(fingerprints, dict) or set(fingerprints) != set(tracked):
            raise ValueError("Checkpoint record fingerprints disagree with training coverage")
        allowed = catalog.keys()
        archive = "checkpoint_record_fingerprints"

    training = {"checkpoint_step": report["step"], "coverage_sha256": hashlib.sha256(coverage_bytes).hexdigest(),
                "training_signature": report["training_signature"],
                "provenance": archive, "covered_count": len(positives)}
    if fingerprints is not None:
        training["catalog_sha256"] = report.get("catalog_sha256")
    items, summaries = [], []
    for record_id in selected_ids:
        if record_id not in catalog or record_id not in allowed:
            raise ValueError(f"Training record unavailable from this catalog: {record_id}")
        row = catalog[record_id]
        if fingerprints is not None and row_fingerprint(row) != fingerprints[record_id]:
            raise ValueError(f"Training record differs from the checkpoint: {record_id}")
        coverage = tracked[record_id]
        media = []
        for kind in ("image", "video"):
            for unit in coverage.get(kind, []):
                asset = next((a for a in row.get("media", []) if a["kind"] == kind
                              and f"{record_id}:{a['sha256']}" == unit), None)
                if asset is None:
                    raise ValueError(f"Archived training media unavailable for {record_id}: {unit}")
                media.append(asset)

        # Legacy signatures did not bind external source bundles or license fields.
        original = row if fingerprints is not None else {
            k: v for k, v in row.items() if k not in {"source_bundle", "prompt_archive"}
        }
        kind = SOURCE_MATERIAL.get(row.get("source_site"), "catalog_text")
        delivery = material_contract(original, kind, full=True)
        if args.require_source and delivery.get("bundle_status") != "verified":
            raise ValueError(f"No checkpoint-bound, verified implementation bundle for {record_id}")
        if args.export_dir and delivery.get("bundle_status") == "unavailable":
            raise ValueError(f"Source bundle unavailable for {record_id}: {delivery['bundle_error']}")

        summaries.append({"id": record_id, "source_site": row.get("source_site"), "coverage": coverage,
                          "media_files": len(media), "material": delivery["tier"], "bundle_status": delivery.get("bundle_status"),
                          "media": [{k: asset[k] for k in ("kind", "path", "sha256", "rights", "source_asset_url")
                                     if k in asset} for asset in media],
                          "source_bundle_verified": delivery.get("bundle_status") == "verified"})
        if fingerprints is not None:
            summaries[-1]["record_fingerprint"] = fingerprints[record_id]
        if payload_digest := delivery["payload_sha256"]:
            summaries[-1]["payload_matching_source"] = [file["path"] for file in delivery["files"]
                                                          if file["sha256"] == payload_digest]
        if not record_ids:
            continue
        metadata = legacy_document(row) if use_v1_text else document_text(row)
        archived = {"metadata.txt": metadata}
        if "text" in coverage and not use_v1_text and fingerprints is not None:
            archived["reference-query.txt"] = reference_query(row)
        delivery["training_files"] = archived
        if record_id in palettes:
            delivery["palette_overlay"] = palette_overlay(record_id, delivery["files"], palettes[record_id])
            summaries[-1]["palette"] = {"path": "adaptation/palette.css", "tokens": palettes[record_id],
                                       "scope_attribute": "data-unfslop", "scope_value": record_id}
        items.append({"id": record_id, "source": row.get("source_site"), "url": row.get("source_url"),
                      "training": summaries[-1], "delivery": delivery, "record": {"media": media}})

    result = {"training": training, "records": summaries}
    if items:
        result["export"] = export_packet({"items": items, "training": training}, args.export_dir)
    return result


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", default=os.environ.get("UNFSLOP_CHECKPOINT"), type=Path)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--record", action="append", default=[])
    selection.add_argument("--all", action="store_true")
    parser.add_argument("--export-dir", type=Path)
    parser.add_argument("--require-source", action="store_true", help="Require original, checkpoint-bound source bundles")
    parser.add_argument("--palette", action="append", default=[], metavar="ID:--TOKEN=#HEX",
                        help="Write a scoped CSS overlay beside the original files")
    parser.add_argument("--legacy-batch-size", type=int)
    parser.add_argument("--legacy-limit", type=int)
    parser.add_argument("--legacy-text-only", action="store_true")
    args = parser.parse_args()
    if args.checkpoint is None:
        parser.error("Connect a full training checkpoint with unfslop setup --checkpoint STEP, or pass --checkpoint STEP")
    if bool(args.all or args.record) != bool(args.export_dir):
        parser.error("To export, use --all or --record with --export-dir. Omit them to list training coverage.")
    if args.require_source and not args.export_dir:
        parser.error("--require-source requires an export selection")
    if any(n is not None and n < 1 for n in (args.legacy_batch_size, args.legacy_limit)):
        parser.error("Legacy batch size and limit must be positive")
    try:
        result = extract(args)
    except (OSError, TypeError, ValueError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
