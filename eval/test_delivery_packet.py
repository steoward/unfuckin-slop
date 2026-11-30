import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_library import entry
from delivery_packet import export_packet, verify_build_inputs
from semantic_index import MODEL_ID, REVISION
from source_bundle import attach_source_bundles
from unittest.mock import patch


class DeliveryTests(unittest.TestCase):
    def test_export_is_lossless_and_non_overwriting(self):
        text = "export const a = 'é';\r\n"
        digest = hashlib.sha256(text.encode()).hexdigest()
        packet = {"query": "carousel", "items": [{"id": "fixture", "source": "skiper-ui.com",
                    "url": "https://example.org/source", "score": .7,
                    "delivery": {"tier": "source_snapshot", "payload": text, "payload_sha256": digest,
                                 "files": [{"path": "widget.tsx", "content": text, "sha256": digest}]}}]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "output"
            export_packet(packet, root)
            self.assertEqual((root / "fixture/source/widget.tsx").read_bytes(), text.encode())
            manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["records"][0]["files"][1]["sha256"], digest)
            self.assertFalse(manifest["complete_build_verified"])
            with self.assertRaises(FileExistsError):
                export_packet(packet, root)
            packet["items"][0]["delivery"]["files"][0]["path"] = "../escape"
            with self.assertRaises(ValueError):
                export_packet(packet, root.with_name("unsafe"))
            self.assertFalse(root.with_name("unsafe").exists())

    def test_page_bundle_delivers_states_and_verifies_integrated_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "original"
            source.mkdir()
            (source / "index.html").write_text("<main>Original</main>", encoding="utf-8")
            (source / "site.css").write_text("main { color: black; }", encoding="utf-8")
            (source / "visual.png").write_bytes(b"reference snapshot")
            (source / "unused.test.ts").write_text("// Optional development fixture", encoding="utf-8")
            row = {"id": "page", "title": "Page", "source_site": "motionsites.ai",
                   "source_url": "https://example.org/page"}
            spec = {"id": row["id"], "source_url": row["source_url"],
                    "upstream_url": "https://publisher.example.org/page",
                    "revision": "v1", "license": "MIT", "rights": "test fixture",
                    "dependencies": ["react"],
                    "files": [{"path": "index.html", "target": "index.html"},
                              {"path": "visual.png", "target": "reference.png", "kind": "asset"},
                              {"path": "site.css", "target": "site.css"},
                              {"path": "unused.test.ts", "target": "unused.test.ts", "build_input": False}],
                    "composition": {"entrypoint": "index.html",
                                    "regions": [{"id": "main", "selector": "main", "files": ["index.html"]}],
                                    "viewports": [{"id": "desktop", "width": 1440, "height": 900}],
                                    "states": [{"id": "initial", "viewport": "desktop", "regions": ["main"],
                                                "action": "Load the page", "expected": "Main content appears",
                                                "evidence": "reference.png"}]}}
            manifest = root / "source.jsonl"
            manifest.write_text(json.dumps(spec), encoding="utf-8")
            attach_source_bundles(manifest, source, {"page": ("showcases", row)})
            spec["composition"]["states"][0]["regions"] = ["absent"]
            manifest.write_text(json.dumps(spec), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "known viewport and regions"):
                attach_source_bundles(manifest, source, {"page": ("showcases", row)})
            with patch.dict("os.environ", {"UNFSLOP_SOURCE_ROOT": str(source)}):
                selected = entry(row, "designs", full=True)
            self.assertEqual(selected["reference_contract"]["missing_evidence"], [])
            self.assertEqual(selected["reference_contract"]["urls"]["upstream_source"], spec["upstream_url"])
            self.assertEqual(selected["inspection"]["page_states"][0]["asset"]["path"], "reference.png")
            packet = root / "packet"
            export = export_packet({"blueprint": {"selected": selected},
                                    "sections": [{"name": "footer", "selected": None}]}, packet)
            manifest = json.loads(Path(export["manifest"]).read_text(encoding="utf-8"))
            record = manifest["records"][0]
            files = {item["path"]: item for item in record["files"]}
            self.assertEqual(files["source/reference.png"]["role"], "page_comparison")
            self.assertIs(files["source/unused.test.ts"]["build_input"], False)
            self.assertEqual(record["composition"]["entrypoint"], "index.html")
            self.assertEqual(record["dependencies"], ["react"])
            build = root / "project"
            build.mkdir()
            (build / "public.html").write_bytes((source / "index.html").read_bytes())
            receipt = {"reference_id": "page", "files": [
                {"source": "index.html", "path": "public.html", "sha256": files["source/index.html"]["sha256"]}]}
            with self.assertRaisesRegex(ValueError, "Missing composition inputs: site.css"):
                verify_build_inputs(manifest, receipt, build, packet_root=packet)
            (build / "site.css").write_bytes((source / "site.css").read_bytes())
            receipt["files"].append({"source": "site.css", "path": "site.css",
                                     "sha256": files["source/site.css"]["sha256"]})
            result = verify_build_inputs(manifest, receipt, build, packet_root=packet)
            self.assertEqual(result["entrypoint"], "public.html")
            self.assertTrue(result["files"]["index.html"]["original"])
            self.assertTrue(result["original_inputs_verified"])
            self.assertFalse(result["quality_verified"])
            self.assertEqual(result["unverified_sections"], [{"name": "footer", "reference_id": None}])
            (build / "reference.png").write_bytes((source / "visual.png").read_bytes())
            reference_input = {"source": "reference.png", "path": "reference.png",
                               "sha256": files["source/reference.png"]["sha256"]}
            with_reference = {**receipt, "mode": "reproduction", "files": [*receipt["files"], reference_input]}
            result = verify_build_inputs(manifest, with_reference, build, packet_root=packet)
            self.assertTrue(result["files"]["reference.png"]["original"])
            exported_reference = packet / "page/source/reference.png"
            exported_reference.write_bytes(b"different capture")
            with self.assertRaisesRegex(ValueError, "Exported source differs from the manifest"):
                verify_build_inputs(manifest, receipt, build, packet_root=packet)
            with self.assertRaisesRegex(TypeError, "packet_root"):
                verify_build_inputs(manifest, receipt, build)
            exported_reference.write_bytes((source / "visual.png").read_bytes())
            with self.assertRaisesRegex(ValueError, "differs from the exported page blueprint"):
                verify_build_inputs(manifest, {**receipt, "reference_id": "another-page"}, build, packet_root=packet)
            (build / "public.html").write_text("changed", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "changed since recording"):
                verify_build_inputs(manifest, receipt, build, packet_root=packet)
            receipt["files"][0].update(sha256=hashlib.sha256(b"changed").hexdigest(), change="Revised page title")
            self.assertFalse(verify_build_inputs(manifest, receipt, build, packet_root=packet)["original_inputs_verified"])
            with self.assertRaisesRegex(ValueError, "Reproduction input differs from the original"):
                verify_build_inputs(manifest, {**receipt, "mode": "reproduction"}, build, packet_root=packet)

    def test_trained_receipt_checks_every_record_and_the_palette(self):
        def record(record_id, filename, text, **delivery):
            source = {"path": filename, "content": text, "sha256": hashlib.sha256(text.encode()).hexdigest()}
            return {"id": record_id, "source": "example.org", "url": f"https://example.org/{record_id}",
                    "training": {"source_paths": [filename]},
                    "delivery": {"tier": "source_bundle", "files": [source], **delivery}}

        html = "<main>Exact content</main>"
        widget = "export const Demo = () => null;"
        palette = "[data-unfslop=widget] { --accent: #3478f6; }"
        page = record("page", "index.html", html, composition={
            "entrypoint": "index.html", "regions": [{"files": ["index.html"]}], "states": [],
        })
        component = record("widget", "widget.tsx", widget, palette_overlay=palette)
        packet = {"mode_scope": "page", "training": {}, "blueprint": {"selected": page},
                  "sections": [{"name": "details", "selected": component}],
                  "inference": {"backend": "gemma2_trained", "model": MODEL_ID, "revision": REVISION,
                                "record_ids": ["page", "widget"]}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            exported = export_packet(packet, root / "export")
            manifest = json.loads(Path(exported["manifest"]).read_text(encoding="utf-8"))
            self.assertEqual(manifest["inference"], packet["inference"])
            self.assertEqual(manifest["mode_scope"], "page")
            packet_root = Path(exported["path"])
            build = root / "project"
            build.mkdir()
            (build / "page.html").write_text(html, encoding="utf-8")
            (build / "widget.tsx").write_text(widget, encoding="utf-8")
            (build / "palette.css").write_text(palette, encoding="utf-8")
            page_mapping = {"reference_id": "page", "files": [{"source": "source/index.html", "path": "page.html"}]}
            component_mapping = {"reference_id": "widget", "files": [
                {"source": "source/widget.tsx", "path": "widget.tsx"},
            ]}
            with self.assertRaisesRegex(ValueError, "must map every selected record"):
                verify_build_inputs(manifest, {"records": [page_mapping]}, build, packet_root=packet_root)
            receipt = {"records": [page_mapping, component_mapping]}
            with self.assertRaisesRegex(ValueError, "Missing original inputs for widget: adaptation/palette.css"):
                verify_build_inputs(manifest, receipt, build, packet_root=packet_root)
            component_mapping["files"].append({"source": "adaptation/palette.css", "path": "palette.css"})
            result = verify_build_inputs(manifest, receipt, build, packet_root=packet_root)
            self.assertTrue(result["original_inputs_verified"])
            self.assertFalse(result["quality_verified"])
            self.assertEqual(result["entrypoint"], "page.html")
            self.assertEqual(set(result["records"]), {"page", "widget"})
            component_packet = {**packet, "mode_scope": "component", "blueprint": {"selected": component}, "sections": [],
                                "inference": {**packet["inference"], "record_ids": ["widget"]}}
            exported = export_packet(component_packet, root / "component-export")
            component_manifest = json.loads(Path(exported["manifest"]).read_text(encoding="utf-8"))
            result = verify_build_inputs(component_manifest, {"records": [component_mapping]}, build,
                                         packet_root=Path(exported["path"]))
            self.assertEqual(result["mode_scope"], "component")
            (build / "widget.tsx").write_text("export const Demo = () => 'invented UI';", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Build input differs from the packet: widget.tsx"):
                verify_build_inputs(manifest, receipt, build, packet_root=packet_root)
            (packet_root / "widget/adaptation/palette.css").write_text("main { color: #fff; }", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Exported palette differs from the manifest"):
                verify_build_inputs(manifest, receipt, build, packet_root=packet_root)

if __name__ == "__main__":
    unittest.main()
