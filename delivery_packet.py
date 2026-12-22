"""Materialize a selected reference as immutable, inspectable local files."""
import hashlib
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from source_bundle import resolve_file, safe_relative, sha256_file
from semantic_index import MODEL_ID, REVISION, verified_media_path

COMPOSED_INFERENCE_BACKENDS = {"gemma2_base", "gemma2_adapter", "lexical"}


def reusable_source(delivery):
    """Verified reusable original bytes: a verified bundle or an archive-verified snapshot.

    A bundle is verified by its own digests and declared revision. A named-file
    snapshot is only reusable when the original prompt archive still matches it.
    """
    if not delivery.get("files"):
        return False
    tier = delivery.get("tier")
    if tier == "source_bundle":
        return delivery.get("bundle_status") == "verified"
    if tier == "source_snapshot":
        return (delivery.get("snapshot_verified") is True
                or (delivery.get("original_prompt_entry") or {}).get("status") == "verified")
    return False


def composed_selection(selection):
    """Validate reusable-only composition: unique items, slots covering exactly those IDs.

    A composed build assembles verified original elements from separate source sites.
    It never claims positive checkpoint coverage, so no training evidence is allowed.
    """
    slots = selection.get("composition_slots")
    if not isinstance(slots, list) or not slots:
        raise ValueError("A composed packet requires at least one composition slot")
    names, selected = set(), []
    for slot in slots:
        if not isinstance(slot, dict):
            raise ValueError("Composition slots must be records")
        name, reference_id = slot.get("name"), slot.get("reference_id")
        if not isinstance(name, str) or not name.strip() or name.casefold() in names:
            raise ValueError("Composition slots require unique names")
        if not isinstance(reference_id, str) or not reference_id.strip():
            raise ValueError(f"Composition slot {name} requires a selected reference ID")
        names.add(name.casefold())
        selected.append(reference_id)
    items = selection.get("items")
    if not isinstance(items, list) or not items or not all(isinstance(item, dict) for item in items):
        raise ValueError("A composed packet requires one item per selected reference")
    ids = [item.get("id") for item in items]
    if not all(isinstance(record_id, str) and record_id.strip() for record_id in ids) or len(set(ids)) != len(ids):
        raise ValueError("Composed items require one entry per unique selected reference ID")
    if set(ids) != set(selected):
        missing = sorted(set(selected) - set(ids))
        extra = sorted(set(ids) - set(selected))
        raise ValueError(f"Composed items must cover every slot exactly: missing {missing}, extra {extra}")
    if "training" in selection or any("training" in item for item in items):
        raise ValueError("A composed packet cannot assert checkpoint training evidence")
    uncovered = selection.get("uncovered_slots", [])
    if (not isinstance(uncovered, list) or not all(isinstance(name, str) and name.strip() for name in uncovered)
            or set(name.casefold() for name in uncovered) & names):
        raise ValueError("Uncovered slots must be named once and must not also be composed")
    inference = selection.get("inference")
    if not isinstance(inference, dict) or inference.get("backend") not in COMPOSED_INFERENCE_BACKENDS:
        raise ValueError(f"Composed inference backend must be one of {sorted(COMPOSED_INFERENCE_BACKENDS)}")
    model = inference.get("model") if inference.get("model") is not None else ""
    if not isinstance(model, str) or (inference["backend"] != "lexical" and not model.strip()):
        raise ValueError("A model-backed composed packet requires its retrieval model")
    if "record_ids" in inference and inference["record_ids"] != ids:
        raise ValueError("Composed inference record IDs must list the selected items in order")
    return [{"name": slot["name"], "reference_id": slot["reference_id"]} for slot in slots]


def dependency_list(value):
    """Normalize declared dependencies so a receipt can echo them exactly."""
    if value is None:
        return None
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    if isinstance(value, list) and all(isinstance(item, str) and item.strip() for item in value):
        return list(value)
    raise ValueError("Declared dependencies must be a list or comma-separated package names")


def _export_principal(staging, principal):
    """Export the governing whole-page Design System & provenance materials cleanly."""
    principal_id = str(safe_relative(principal["id"]))
    if "/" in principal_id:
        raise ValueError("Principal ID must be a single path segment")
    root = staging / "principal" / principal_id
    root.mkdir(parents=True, exist_ok=True)
    exported_files = []
    targets = set()

    def write_checked(target, content, checksum, role):
        relative = safe_relative(target)
        key = str(relative).casefold()
        if key in targets:
            raise ValueError(f"Repeated export target: {target}")
        targets.add(key)
        if hashlib.sha256(content).hexdigest() != checksum:
            raise ValueError(f"Principal source changed: {target}")
        path = root.joinpath(*relative.parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        exported_files.append({"path": f"principal/{principal_id}/{relative.as_posix()}",
                               "sha256": checksum, "bytes": len(content), "role": role})

    design_system = principal.get("design_system") or {}
    contract_bytes = json.dumps(design_system, ensure_ascii=False, indent=2).encode("utf-8")
    contract_sha = hashlib.sha256(contract_bytes).hexdigest()
    write_checked("design_contract.json", contract_bytes, contract_sha, "design_contract")
    (staging / "design_contract.json").write_bytes(contract_bytes)

    delivery = principal.get("delivery") or {}
    if delivery.get("payload") is not None:
        write_checked("payload.txt", delivery["payload"].encode("utf-8"),
                      delivery["payload_sha256"], "specification_payload")
    for file in delivery.get("files", []):
        write_checked("source/" + file["path"], file["content"].encode("utf-8"),
                      file["sha256"], "source")
    for asset in delivery.get("assets", []):
        write_checked("source/" + asset["path"], Path(asset["original_path"]).read_bytes(),
                      asset["sha256"], "source_asset")
    ext_map = {"tsx": "tsx", "jsx": "jsx", "ts": "ts", "js": "js", "css": "css", "html": "html", "glsl": "glsl"}
    for idx, block in enumerate(principal.get("code_blocks") or []):
        lang = str(block.get("lang") or "txt").lower()
        ext = ext_map.get(lang, "txt")
        code_bytes = (block.get("content") or "").encode("utf-8")
        checksum = block.get("sha256") or hashlib.sha256(code_bytes).hexdigest()
        write_checked(f"code_blocks/block_{idx:02d}.{ext}", code_bytes, checksum, "specification_code_block")

    missing_media = []
    for asset in (principal.get("record") or {}).get("media") or []:
        target = None
        try:
            original = verified_media_path(asset)
            target = root / "reference" / safe_relative(asset["path"])
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original, target)
            if sha256_file(target) != asset["sha256"]:
                raise ValueError("Media changed during copy")
            exported_files.append({
                "path": f"principal/{principal_id}/reference/{safe_relative(asset['path']).as_posix()}",
                "sha256": asset["sha256"], "bytes": target.stat().st_size, "role": "reference_only",
            })
        except (OSError, ValueError) as exc:
            missing_media.append({"path": asset.get("path"), "reason": str(exc)})
            if target is not None and target.is_relative_to(root) and target.is_file():
                target.unlink()

    if preview := (principal.get("inspection") or {}).get("preview"):
        src_preview = Path(preview["path"])
        if src_preview.is_file():
            preview_bytes = src_preview.read_bytes()
            write_checked(f"reference/{src_preview.name}", preview_bytes,
                          hashlib.sha256(preview_bytes).hexdigest(), "visual_evidence_preview")

    return {
        "id": principal_id,
        "title": principal.get("title"),
        "source": principal.get("source"),
        "url": principal.get("url"),
        "score": principal.get("score"),
        "tier": delivery.get("tier"),
        "provenance_tier": design_system.get("provenance_tier"),
        "requires_reconstruction": delivery.get("requires_reconstruction", True),
        "design_contract_path": "design_contract.json",
        "design_system": design_system,
        "files": exported_files,
        "missing_media": missing_media,
    }


def _visual_evidence(staging, hits):
    """Sample private review frames. Never place them among reusable source files."""
    import subprocess
    evidence = []
    for i, hit in enumerate(hits):
        asset = hit["asset"]
        entry = {k: hit[k] for k in ("id", "source", "similarity", "start")}
        entry.update(role="reference_only", asset_sha256=asset["sha256"],
                     rights=asset.get("rights"), frames=[])
        evidence.append(entry)
        try:
            path = verified_media_path(asset)
            offsets = (0, 2, 5) if asset["kind"] == "video" else (0,)
            for offset in offsets:
                stamp = hit["start"] + offset
                cmd = ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe"]
                if stamp:
                    cmd.extend(["-ss", str(stamp)])
                cmd.extend(["-i", str(path), "-frames:v", "1", "-vf",
                            "scale=720:720:force_original_aspect_ratio=decrease",
                            "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"])
                frame = subprocess.run(cmd, capture_output=True, check=True, timeout=20).stdout
                if not frame:
                    break
                name = f"visual_review/{i+1}-{offset}.jpg"
                (staging / name).parent.mkdir(exist_ok=True)
                (staging / name).write_bytes(frame)
                entry["frames"].append(dict(path=name, seconds=stamp,
                                            sha256=hashlib.sha256(frame).hexdigest()))
            if not entry["frames"]:
                entry["error"] = "No frame decoded"
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            entry["error"] = type(exc).__name__
    return evidence


def export_packet(packet, destination):
    """Export verified sources and local review frames without executing catalog code."""
    destination = Path(destination).resolve()
    if destination.exists():
        raise FileExistsError(f"Export destination already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    composed_slots = None
    principal = packet.get("principal")
    if "composition_slots" in packet:
        composed_slots = composed_selection(packet)
        entries = packet["items"]
        for entry in entries:
            if not reusable_source(entry.get("delivery") or {}):
                raise ValueError(f"A composed selection requires verified reusable source: {entry.get('id')}")
    else:
        entries = packet.get("items", [])
        if "blueprint" in packet:
            entries = [slot["selected"] for slot in [packet["blueprint"], *packet["sections"]]
                       if slot.get("selected") and not slot.get("uses_blueprint")]
    if not entries and not principal:
        raise ValueError("No selected references to export")
    records = []
    with TemporaryDirectory(prefix=".delivery-", dir=destination.parent) as temp:
        staging = Path(temp) / "packet"
        staging.mkdir()
        for entry in entries:
            reference = str(safe_relative(entry["id"]))
            if "/" in reference:
                raise ValueError("Record ID must be a single path segment")
            root = staging / reference
            if root.exists():
                if "training" in packet:
                    raise ValueError(f"Training record resolves to an existing export path: {reference}")
                continue
            root.mkdir()
            delivery = entry["delivery"]
            comparison_assets = {state["evidence"] for state in (delivery.get("composition") or {}).get("states", [])}
            files = []
            targets = set()
            def write_checked(target, content, checksum, role, build_input=None):
                relative = safe_relative(target)
                key = str(relative).casefold()
                if key in targets:
                    raise ValueError(f"Repeated export target: {target}")
                targets.add(key)
                if hashlib.sha256(content).hexdigest() != checksum:
                    raise ValueError(f"Source changed: {target}")
                path = root.joinpath(*relative.parts)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
                file = {"path": str(relative), "sha256": checksum, "bytes": len(content), "role": role}
                if build_input is not None:
                    file["build_input"] = build_input
                files.append(file)
            if delivery.get("payload") is not None:
                write_checked("payload.txt", delivery["payload"].encode("utf-8"), delivery["payload_sha256"], "payload")
            if prompt := delivery.get("original_prompt_entry"):
                if prompt["status"] != "verified":
                    raise ValueError(f"Original prompt archive unavailable for {reference}: {prompt['error']}")
                write_checked("archive/original-entry.txt", prompt["content"].encode(), prompt["sha256"], "original_prompt_entry")
            for name, text in delivery.get("training_files", {}).items():
                contents = text.encode("utf-8")
                write_checked("training/" + name, contents, hashlib.sha256(contents).hexdigest(), "training_archive")
            if palette := delivery.get("palette_overlay"):
                contents = palette.encode("utf-8")
                write_checked("adaptation/palette.css", contents, hashlib.sha256(contents).hexdigest(), "palette_overlay")
            for file in delivery.get("files", []):
                write_checked("source/" + file["path"], file["content"].encode("utf-8"), file["sha256"],
                              "source", file.get("build_input"))
            for asset in delivery.get("assets", []):
                role = "page_comparison" if asset["path"] in comparison_assets else "source_asset"
                write_checked("source/" + asset["path"], Path(asset["original_path"]).read_bytes(), asset["sha256"],
                              role, asset.get("build_input"))
            # Visual media are reference-only unless the caller has independent reuse rights.
            missing_media = []
            for asset in entry.get("record", {}).get("media", []):
                target = None
                try:
                    original = verified_media_path(asset)
                    target = root / "reference" / safe_relative(asset["path"])
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(original, target)
                    if sha256_file(target) != asset["sha256"]:
                        raise ValueError("Media changed during copy")
                    files.append({"path": target.relative_to(root).as_posix(), "sha256": asset["sha256"],
                                  "bytes": target.stat().st_size, "role": "reference_only",
                                  **{key: asset[key] for key in ("drive_id", "visual_review") if key in asset}})
                except (OSError, ValueError) as exc:
                    if "training" in packet:
                        raise ValueError(f"Cannot export exact media for {reference}: {asset['path']}: {exc}") from exc
                    missing_media.append({"path": asset["path"], "reason": str(exc)})
                    if target is not None and target.is_relative_to(root) and target.is_file():
                        target.unlink()
            bundle = delivery.get("source_bundle") or {}
            dependencies = dependency_list(bundle.get("dependencies", entry.get("material", {}).get("npm_deps")))
            records.append({"id": reference, "source": entry["source"], "url": entry["url"],
                            "retrieval": entry.get("retrieval"), "score": entry.get("score"),
                            "tier": delivery["tier"], "license": delivery.get("license"),
                            "dependencies": dependencies,
                            "source_bundle": delivery.get("source_bundle"),
                            "composition": delivery.get("composition"),
                            "reference_contract": entry.get("reference_contract"),
                            "files": files, "missing_media": missing_media})
            if "training" in entry:
                records[-1]["training"] = entry["training"]
            if license_url := delivery.get("license_url"):
                records[-1]["license_url"] = license_url
            if prompt:
                records[-1]["prompt_archive"] = {key: value for key, value in prompt.items() if key != "content"}
        manifest = {"version": 1, "query": packet.get("query", packet.get("brief")),
                    "backends": packet.get("backends"), "records": records,
                    "complete_build_verified": False}
        if principal is not None:
            manifest["principal_reference"] = _export_principal(staging, principal)
        if "visual_candidates" in packet:
            manifest["visual_references"] = _visual_evidence(staging, packet["visual_candidates"])
        if composed_slots is not None:
            manifest["composition_slots"] = composed_slots
            manifest["inference"] = packet["inference"]
            manifest["uncovered_slots"] = list(packet.get("uncovered_slots") or [])
        if "training" in packet:
            manifest["training"] = packet["training"]
        if "mode_scope" in packet:
            manifest["mode_scope"] = packet["mode_scope"]
            manifest["inference"] = packet["inference"]
        if "blueprint" in packet:
            manifest["blueprint_id"] = (packet["blueprint"].get("selected") or {}).get("id")
            manifest["sections"] = [{"name": slot["name"], "reference_id": (slot.get("selected") or {}).get("id")}
                                    for slot in packet["sections"] if not slot.get("uses_blueprint")]
        (staging / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        staging.rename(destination)
    return {"path": str(destination), "records": len(records), "manifest": str(destination / "manifest.json")}


def exported_inputs(record, packet_root, *, allow_palette=True):
    originals, required = {}, set()
    for item in record["files"]:
        source = item["path"]
        role = item.get("role")
        if role != "palette_overlay" and not source.startswith("source/"):
            continue
        if role == "palette_overlay" and not allow_palette:
            raise ValueError("A packet with a palette overlay requires an adaptation receipt")
        exported = resolve_file(packet_root, f"{record['id']}/{source}")
        if sha256_file(exported) != item["sha256"]:
            kind = "palette" if role == "palette_overlay" else "source"
            raise ValueError(f"Exported {kind} differs from the manifest: {source}")
        if source in originals:
            raise ValueError(f"Duplicate exported input: {source}")
        originals[source] = item["sha256"]
        build_input = item.get("build_input", role != "page_comparison")
        if type(build_input) is not bool:
            raise ValueError(f"build_input must be a boolean: {source}")
        if build_input or role == "palette_overlay":
            required.add(source)
    return originals, required


def verify_trained_inputs(manifest, receipt, build_root, packet_root):
    scope = manifest["mode_scope"]
    inference = manifest["inference"]
    blueprint = manifest["blueprint_id"]
    record_ids = [blueprint, *(section["reference_id"] for section in manifest["sections"])]
    records = manifest["records"]
    if (scope not in {"page", "component"} or inference["backend"] != "gemma2_trained"
            or inference["model"] != MODEL_ID or inference["revision"] != REVISION
            or inference["record_ids"] != record_ids or [record["id"] for record in records] != record_ids
            or len(set(record_ids)) != len(record_ids) or (scope == "component" and len(records) != 1)):
        raise ValueError("Manifest is missing a consistent trained selection")
    declared = {record["reference_id"]: record["files"] for record in receipt["records"]}
    if len(declared) != len(receipt["records"]) or set(declared) != set(record_ids):
        raise ValueError("The receipt must map every selected record exactly once")

    verified, destinations = {}, {}
    for record in records:
        record_id = record["id"]
        originals, required = exported_inputs(record, packet_root)
        trained_paths = record["training"]["source_paths"]
        if not trained_paths or record["tier"] != "source_bundle":
            raise ValueError(f"No trained source bundle for {record_id}")
        required.update(f"source/{source}" for source in trained_paths)
        if scope == "page" and record_id == blueprint:
            if not (contract := record.get("composition")):
                raise ValueError(f"No verified page contract for {record_id}")
            required.add(f"source/{contract['entrypoint']}")
            required.update(f"source/{source}" for region in contract["regions"] for source in region["files"])

        inputs = {}
        for item in declared[record_id]:
            source = item["source"]
            target = str(safe_relative(item["path"]))
            if source not in originals or source in inputs:
                raise ValueError(f"Unknown source or duplicate integration mapping: {record_id}/{source}")
            expected = originals[source]
            destination = resolve_file(build_root, target)
            destination_key = str(destination).casefold()
            if destinations.get(destination_key, (source, expected)) != (source, expected):
                raise ValueError(f"Conflicting integration mapping: {target}")
            actual = sha256_file(destination)
            if actual != expected or item.get("sha256", expected) != expected:
                raise ValueError(f"Build input differs from the packet: {target}")
            inputs[source] = {"path": target, "sha256": actual}
            destinations[destination_key] = (source, expected)
        if missing := required - inputs.keys():
            raise ValueError(f"Missing original inputs for {record_id}: {', '.join(sorted(missing))}")
        verified[record_id] = inputs
    result = {"mode_scope": scope, "records": verified, "original_inputs_verified": True, "quality_verified": False}
    if scope == "page":
        entrypoint = f"source/{records[0]['composition']['entrypoint']}"
        result["entrypoint"] = verified[blueprint][entrypoint]["path"]
    return result


def verify_composed_inputs(manifest, receipt, build_root, packet_root):
    """Check a composed build against its reusable selection and exported originals.

    Every selected reference must be integrated from its exported original bytes, with
    the declared dependencies preserved. The receipt cannot add, drop or reselect one.
    """
    slots = composed_selection({"composition_slots": manifest.get("composition_slots"),
                                "uncovered_slots": manifest.get("uncovered_slots", []),
                                "items": manifest.get("records"),
                                "inference": manifest.get("inference")})
    record_ids = [record["id"] for record in manifest["records"]]
    if "record_ids" in manifest["inference"] and manifest["inference"]["record_ids"] != record_ids:
        raise ValueError("Composed inference record IDs disagree with the manifest selections")
    receipt_records = receipt.get("records")
    if not isinstance(receipt_records, list) or not all(isinstance(item, dict) for item in receipt_records):
        raise ValueError("A composed receipt requires a records list")
    declared = {}
    for item in receipt_records:
        record_id = item.get("reference_id")
        if record_id in declared:
            raise ValueError("The receipt must map every composition reference exactly once")
        declared[record_id] = item
    if set(declared) != set(record_ids):
        raise ValueError("The receipt must map every composition reference exactly once")

    verified, destinations = {}, {}
    for record in manifest["records"]:
        record_id = record["id"]
        if record.get("tier") not in {"source_bundle", "source_snapshot"}:
            raise ValueError(f"No verified reusable source for {record_id}")
        originals, required = exported_inputs(record, packet_root)
        if not originals or not required:
            raise ValueError(f"No exported original source for {record_id}")
        mapping = declared[record_id]
        dependencies = mapping.get("dependencies", [])
        if not isinstance(dependencies, list) or not all(isinstance(name, str) and name.strip()
                                                         for name in dependencies):
            raise ValueError(f"Composition dependencies must be package names for {record_id}")
        declared_dependencies = record.get("dependencies") or []
        if sorted(dependencies) != sorted(declared_dependencies):
            raise ValueError(f"The receipt must preserve every declared dependency for {record_id}")
        files = mapping.get("files")
        if not isinstance(files, list):
            raise ValueError(f"Composition mappings require a files list for {record_id}")
        inputs = {}
        for item in files:
            source = item.get("source")
            target = str(safe_relative(item.get("path")))
            if source not in originals or source in inputs:
                raise ValueError(f"Unknown source or duplicate integration mapping: {record_id}/{source}")
            expected = originals[source]
            destination = resolve_file(build_root, target)
            destination_key = str(destination).casefold()
            if destinations.get(destination_key, (record_id, source, expected)) != (record_id, source, expected):
                raise ValueError(f"Conflicting integration mapping: {target}")
            actual = sha256_file(destination)
            if actual != expected or item.get("sha256", expected) != expected:
                raise ValueError(f"Build input differs from the packet: {target}")
            inputs[source] = {"path": target, "sha256": actual}
            destinations[destination_key] = (record_id, source, expected)
        if missing := required - inputs.keys():
            raise ValueError(f"Missing original inputs for {record_id}: {', '.join(sorted(missing))}")
        verified[record_id] = inputs
    return {"mode": "composed", "composition_slots": slots, "uncovered_slots": list(manifest.get("uncovered_slots") or []),
            "records": verified, "original_inputs_verified": True, "quality_verified": False}


def verify_build_inputs(manifest, receipt, build_root, *, packet_root):
    """Check a build's declared source integration against its export and local files."""
    if "composition_slots" in manifest:
        return verify_composed_inputs(manifest, receipt, build_root, packet_root)
    if "mode_scope" in manifest or "inference" in manifest:
        return verify_trained_inputs(manifest, receipt, build_root, packet_root)
    record_id = receipt["reference_id"]
    mode = receipt.get("mode", "adaptation")
    if mode not in {"adaptation", "reproduction"}:
        raise ValueError("Receipt mode must be adaptation or reproduction")
    if "blueprint_id" in manifest and record_id != manifest["blueprint_id"]:
        raise ValueError(f"Receipt reference differs from the exported page blueprint: {record_id}")
    record = next((item for item in manifest["records"] if item["id"] == record_id), None)
    if not record or not record.get("composition"):
        raise ValueError(f"No verified page contract for {record_id}")
    contract = record["composition"]
    required = {contract["entrypoint"], *(path for region in contract["regions"] for path in region["files"])}
    file_hashes, required_paths = exported_inputs(record, packet_root, allow_palette=mode != "reproduction")
    originals = {path.removeprefix("source/"): digest for path, digest in file_hashes.items()
                 if path.startswith("source/")}
    required.update(path.removeprefix("source/") for path in required_paths if path.startswith("source/"))
    integrated, destinations = {}, set()
    for item in receipt["files"]:
        source = item["source"]
        target = str(safe_relative(item["path"]))
        if source not in originals or source in integrated or target.casefold() in destinations:
            raise ValueError(f"Unknown source or duplicate integration mapping: {source} -> {target}")
        actual = sha256_file(resolve_file(build_root, target))
        if actual != item["sha256"]:
            raise ValueError(f"Build input changed since recording: {target}")
        original = actual == originals[source]
        if not original and mode == "reproduction":
            raise ValueError(f"Reproduction input differs from the original: {target}")
        if not original and not (isinstance(item.get("change"), str) and item["change"].strip()):
            raise ValueError(f"Adapted input requires a change description: {target}")
        integrated[source] = {"path": target, "sha256": actual, "original": original}
        destinations.add(target.casefold())
    if missing := required - integrated.keys():
        raise ValueError(f"Missing composition inputs: {', '.join(sorted(missing))}")
    return {"reference_id": record_id, "entrypoint": integrated[contract["entrypoint"]]["path"],
            "mode": mode, "files": integrated,
            "original_inputs_verified": all(item["original"] for item in integrated.values()),
            "unverified_sections": manifest.get("sections", []), "quality_verified": False}


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Verify original source files declared in a build receipt")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("build_root", type=Path)
    # The installed CLI always passes this flag. It requires a verified plan, which a
    # composed reusable-only packet satisfies without a checkpoint-coverage claim.
    parser.add_argument("--trained-only", dest="require_verified_plan", action="store_true",
                        help="Require a model-backed strict or composed plan manifest")
    args = parser.parse_args()
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        if args.require_verified_plan and not {"mode_scope", "composition_slots"} & manifest.keys():
            raise ValueError("A strict model-backed or composed plan is required for this receipt")
        result = verify_build_inputs(manifest, json.loads(args.receipt.read_text(encoding="utf-8")), args.build_root,
                                     packet_root=args.manifest.parent)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
