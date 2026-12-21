"""Build a fresh Gemma Design profile without modifying the active installation."""

import argparse
import hashlib
import json
import os
import shutil
from tempfile import TemporaryDirectory
from pathlib import Path

import semantic_index as semantic
from runtime_setup import catalog_counts


def read(path):
    return json.loads(path.read_bytes())


def stage(settings, release_dir, destination):
    destination = destination.resolve()
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        folder = Path(tmp) / "profile"
        build(settings.copy(), release_dir, folder, destination)
        folder.rename(destination)


def build(settings, release_dir, destination, final):
    active = Path(settings["catalog"]).resolve()
    report = read(release_dir / "release.json")
    if report.get("passed") is not True:
        raise ValueError("Release checks did not pass")
    checksums = report["adapter_sha256"]
    for name in ("adapter_config.json", "adapter_model.safetensors", "design_head.npz"):
        with (release_dir / "inference" / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != checksums[name]:
                raise ValueError(f"Release mismatch: {name}")

    destination = destination.resolve()
    destination.mkdir(parents=True, exist_ok=False)
    adapter = destination / "inference"
    catalog = destination / "catalog"
    adapter.mkdir()
    catalog.mkdir()
    for name in ("adapter_config.json", "adapter_model.safetensors", "design_head.npz"):
        shutil.copyfile(release_dir / "inference" / name, adapter / name)
    shutil.copyfile(release_dir / "release.json", destination / "release.json")
    media = settings.get("media-root", str(active / "media"))
    os.environ.update(
        UNFSLOP_MODEL=settings.get("model", semantic.MODEL_ID),
        UNFSLOP_ADAPTER=str(adapter),
        UNFSLOP_LIBRARY_DATA=str(catalog),
        UNFSLOP_INDEX_ROOT=str(catalog),
        UNFSLOP_MEDIA_ROOT=media,
    )
    if semantic.model_key() != report["fingerprint"]:
        raise ValueError("Configured model differs from the evaluated release")

    for name in ("sources", "prompts"):
        if (active / name).is_dir():
            shutil.copytree(active / name, catalog / name)
    for pool in ("components", "showcases"):
        file = pool + "_meta.json"
        rows = read(active / file)
        ids = {r["id"] for r in rows}
        rows.extend(
            r
            for r in read(release_dir / "catalog" / file)
            if r["id"].startswith("gd-") and r["id"] not in ids
        )
        (catalog / file).write_text(
            json.dumps(rows, ensure_ascii=False), encoding="utf8"
        )

    for pool, count in catalog_counts(catalog).items():
        if count:
            semantic.build_index(pool, 32)
            semantic.open_index(pool)
    catalog = final / "catalog"
    settings.update(catalog=str(catalog), adapter=str(final / "inference"))
    settings.update({"index-root": str(catalog), "media-root": media})
    (destination / "config.json").write_text(
        json.dumps(settings, indent=2), encoding="utf8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release_dir", type=Path)
    parser.add_argument(
        "--config", type=Path, default=Path.home() / ".unfuckin-slop/config.json"
    )
    parser.add_argument(
        "--output", type=Path, default=Path("design_showcases/Gemma Design v5")
    )
    args = parser.parse_args()
    stage(read(args.config), args.release_dir, args.output)
