import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from delivery_packet import export_packet
from prepare_catalog import bundle_rows
from prompt_archive import save_prompt_files
from source_material import material_contract


class PromptArchiveTests(unittest.TestCase):
    def test_archives_raw_entry_and_named_source_without_changing_catalog_payload(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            name = "skiper-ui-free-prompts.txt"
            entry = (b"=" * 60 + b"\r\n[1] Button\r\nSource: https://skiper-ui.com/button\r\n"
                     + b"-" * 60 + b"\r\n\r\n--- file: button.tsx ---\r\n```tsx\r\n"
                     b"export const button = 1;\r\n```\r\n")
            raw = b"Total free components: 1\r\n" + entry + b"\r\n" + b"=" * 60 + b"\r\nEND OF COLLECTION\r\n"
            (root / name).write_bytes(raw)
            archive = save_prompt_files(root, root / "catalog/prompts", [name])
            self.assertEqual((archive / name).read_bytes(), raw)
            row, = bundle_rows(archive / name, "skiper-ui.com", "components", {}, archive_prompts=True)
            before, = bundle_rows(root / name, "skiper-ui.com", "components", {})
            self.assertEqual({k: v for k, v in row.items() if k != "prompt_archive"}, before)
            self.assertEqual(row["prompt_archive"]["file_sha256"], hashlib.sha256(raw).hexdigest())
            with patch.dict("os.environ", {"UNFSLOP_PROMPT_ROOT": str(archive)}):
                delivery = material_contract(row, "component_source_snapshot", full=True)
                packet = {"items": [{"id": row["id"], "source": row["source_site"], "url": row["source_url"],
                                     "delivery": delivery}]}
                output = root / "output"
                export_packet(packet, output)
                self.assertEqual((output / row["id"] / "archive/original-entry.txt").read_bytes(), entry)
                self.assertEqual((output / row["id"] / "source/button.tsx").read_bytes(), b"export const button = 1;\r\n")
                report = json.loads((output / "manifest.json").read_bytes())["records"][0]
                self.assertEqual(report["prompt_archive"]["sha256"], hashlib.sha256(entry).hexdigest())
                (archive / name).write_bytes(raw.replace(b"button = 1", b"button = 2"))
                packet["items"][0]["delivery"] = material_contract(row, "component_source_snapshot", full=True)
                with self.assertRaisesRegex(ValueError, "Original prompt archive unavailable"):
                    export_packet(packet, root / "blocked")
                self.assertFalse((root / "blocked").exists())
