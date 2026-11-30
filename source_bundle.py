"""Import and verify authorized, privately stored original implementation files."""
import hashlib
import json
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit


def safe_relative(value):
    if not isinstance(value, str) or not value or "\\" in value or ":" in value:
        raise ValueError(f"Expected a portable relative path: {value!r}")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or str(path) == ".":
        raise ValueError(f"Unsafe relative path: {value!r}")
    return path


def resolve_file(root, value):
    root = root.resolve()
    path = root.joinpath(*safe_relative(value).parts).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise FileNotFoundError(f"Missing source file inside source root: {value}")
    return path


def sha256_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def page_composition(composition, files):
    """Validate a whole-page contract against a bundle's actual file targets."""
    targets = {file["target"]: file["kind"] for file in files}
    entrypoint = composition["entrypoint"]
    if targets.get(entrypoint) != "text":
        raise ValueError("Page entrypoint must be a bundled source file")

    def named(items, description):
        if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
            raise ValueError(f"Page composition requires a list of {description} records")
        names = [item["id"] for item in items]
        if not names or not all(isinstance(name, str) and name.strip() for name in names) or len(set(names)) != len(names):
            raise ValueError(f"Page composition requires unique {description} IDs")
        return set(names)

    regions = composition["regions"]
    region_ids = named(regions, "region")
    for region in regions:
        if not isinstance(region.get("selector"), str) or not region["selector"].strip():
            raise ValueError(f"Region {region['id']} requires a selector")
        if not isinstance(region.get("files"), list) or not region["files"] or set(region["files"]) - targets.keys():
            raise ValueError(f"Region {region['id']} requires bundled file targets")

    viewports = composition["viewports"]
    viewport_ids = named(viewports, "viewport")
    for viewport in viewports:
        if not all(type(viewport.get(axis)) is int and viewport[axis] > 0 for axis in ("width", "height")):
            raise ValueError(f"Invalid dimensions for viewport {viewport['id']}")

    states = composition["states"]
    named(states, "state")
    for state in states:
        if (state.get("viewport") not in viewport_ids or not isinstance(state.get("regions"), list)
                or not state["regions"] or set(state["regions"]) - region_ids):
            raise ValueError(f"State {state['id']} must map to a known viewport and regions")
        if not all(isinstance(state.get(key), str) and state[key].strip() for key in ("action", "expected")):
            raise ValueError(f"State {state['id']} requires an action and expected result")
        if targets.get(state.get("evidence")) != "asset":
            raise ValueError(f"State {state['id']} requires a bundled comparison asset")
    if {state["viewport"] for state in states} != viewport_ids:
        raise ValueError("Each viewport requires a comparison state")
    if {region for state in states for region in state["regions"]} != region_ids:
        raise ValueError("Each region requires a comparison state")

    slots = composition.get("extension_slots", [])
    if not isinstance(slots, list) or not all(isinstance(slot, str) and slot in region_ids for slot in slots):
        raise ValueError("Extension slots must refer to regions of the page")
    return {"entrypoint": entrypoint, "regions": regions, "viewports": viewports,
            "states": states, "extension_slots": slots}


def attach_source_bundles(manifest, root, rows):
    """A manifest declares the user's rights and immutable source revision.

    This verifies the supplied bytes and path boundaries, not legal permission.
    No registry calls, downloads or executable installation happen here.
    """
    seen = set()
    for line in manifest.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        record_id = item["id"]
        if record_id not in rows or record_id in seen:
            raise ValueError(f"Unknown or repeated source bundle ID: {record_id}")
        seen.add(record_id)
        _, row = rows[record_id]
        for key in ("revision", "license", "rights"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise ValueError(f"Source bundle {record_id} requires {key}")
        if item.get("source_url") != row["source_url"]:
            raise ValueError(f"Source URL differs from catalog for {record_id}")
        dependencies = item.get("dependencies", [])
        if not isinstance(dependencies, list) or not all(isinstance(x, str) and x.strip() for x in dependencies):
            raise ValueError(f"Invalid dependency list for {record_id}")
        files, targets = [], set()
        for asset in item.get("files", []):
            target = str(safe_relative(asset["target"]))
            path = resolve_file(root, asset["path"])
            kind = asset.get("kind", "text")
            if kind not in {"text", "asset"} or target.casefold() in targets:
                raise ValueError(f"Invalid or repeated source target: {target}")
            flags = {}
            if "build_input" in asset:
                if type(asset["build_input"]) is not bool:
                    raise ValueError(f"build_input must be a boolean: {target}")
                flags["build_input"] = asset["build_input"]
            if kind == "text":
                path.read_bytes().decode("utf-8")
            targets.add(target.casefold())
            checksum = sha256_file(path)
            if asset.get("sha256", checksum) != checksum:
                raise ValueError(f"Source checksum mismatch: {asset['path']}")
            files.append({"path": str(safe_relative(asset["path"])), "target": target,
                          "kind": kind, "sha256": checksum, **flags})
        if not any(file["kind"] == "text" for file in files):
            raise ValueError(f"Source bundle {record_id} must contain original source text")
        bundle = {"source_url": row["source_url"], "revision": item["revision"],
                  "license": item["license"], "rights": item["rights"],
                  "dependencies": dependencies, "files": files}
        if "upstream_url" in item:
            upstream = urlsplit(item["upstream_url"])
            if upstream.scheme not in {"http", "https"} or not upstream.hostname or upstream.username is not None:
                raise ValueError(f"Invalid upstream source URL for {record_id}")
            bundle["upstream_url"] = item["upstream_url"]
        if "composition" in item:
            bundle["composition"] = page_composition(item["composition"], files)
        row["source_bundle"] = bundle


def open_source_bundle(bundle, root):
    """Only return material when all declared files still match their digests."""
    files, assets = [], []
    for item in bundle["files"]:
        path = resolve_file(root, item["path"])
        target = str(safe_relative(item["target"]))
        flags = {"build_input": item["build_input"]} if "build_input" in item else {}
        if item["kind"] == "text":
            payload = path.read_bytes()
            checksum = hashlib.sha256(payload).hexdigest()
            files.append({"path": target, "content": payload.decode("utf-8"), "sha256": checksum, **flags})
        elif item["kind"] == "asset":
            checksum = sha256_file(path)
            assets.append({"path": target, "original_path": str(path), "sha256": checksum, **flags})
        else:
            raise ValueError(f"Invalid bundle file kind: {item['kind']}")
        if checksum != item["sha256"]:
            raise ValueError(f"Source checksum mismatch: {item['path']}")
    return files, assets
