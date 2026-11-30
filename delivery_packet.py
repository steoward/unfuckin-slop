"""Materialize a selected reference as immutable, inspectable local files."""
import hashlib
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from source_bundle import resolve_file, safe_relative, sha256_file
from semantic_index import MODEL_ID, REVISION, verified_media_path


def export_packet(packet, destination):
    """No execution, network access or overwriting. Export only verified bytes."""
    destination = Path(destination).resolve()
    if destination.exists():
        raise FileExistsError(f"Export destination already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    entries = packet.get("items", [])
    if "blueprint" in packet:
        entries = [slot["selected"] for slot in [packet["blueprint"], *packet["sections"]]
                   if slot.get("selected") and not slot.get("uses_blueprint")]
    if not entries:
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
            dependencies = bundle.get("dependencies", entry.get("material", {}).get("npm_deps"))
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


def verify_build_inputs(manifest, receipt, build_root, *, packet_root):
    """Check a build's declared source integration against its export and local files."""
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
    parser.add_argument("--trained-only", action="store_true")
    args = parser.parse_args()
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        if args.trained_only and "mode_scope" not in manifest:
            raise ValueError("A strict model-backed plan is required for this receipt")
        result = verify_build_inputs(manifest, json.loads(args.receipt.read_text(encoding="utf-8")), args.build_root,
                                     packet_root=args.manifest.parent)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
