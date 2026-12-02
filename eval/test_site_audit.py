from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import site_audit


class SiteAuditUnitTests(unittest.TestCase):
    def test_detects_polarity_mismatch_and_broken_media(self):
        snapshot = {
            "viewport": [1440, 900],
            "scrollWidth": 1520,
            "overflowX": True,
            "bodyBackground": "rgb(255, 255, 255)",
            "htmlBackground": "rgba(0, 0, 0, 0)",
            "fontsLoaded": ["Arial"],
            "fontsFailed": ["Syne"],
            "brokenImages": 1,
            "brokenVideos": 0,
            "canvases": [{"width": 0, "height": 0, "clientWidth": 0, "clientHeight": 0}],
            "images": [{"src": "missing.jpg", "complete": False, "naturalWidth": 0}],
            "videos": [],
            "largeSvgCount": 3,
            "textLength": 200,
        }
        contract = {
            "id": "dark-studio",
            "palette": {"theme_polarity": "dark"},
            "typography": {"font_families": ["Syne", "JetBrains Mono"]},
        }
        verdict = site_audit.evaluate_dom_against_contract(snapshot, contract, console_errors=1)
        self.assertFalse(verdict["passed"])
        joined = "\n".join(verdict["issues"])
        self.assertIn("horizontal_overflow", joined)
        self.assertIn("broken_images", joined)
        self.assertIn("collapsed_canvas[0]", joined)
        self.assertIn("failed_fonts", joined)
        self.assertIn("console_or_runtime_errors", joined)
        self.assertIn("theme_polarity_mismatch", joined)

    def test_headless_chrome_audits_local_page(self):
        if not site_audit.find_browser():
            self.skipTest("No Chromium/Chrome/Edge binary available")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "index.html").write_text(
                """<!doctype html>
<html>
<head><meta charset="utf-8"><title>Fixture</title>
<style>
  html, body { margin: 0; background: #0e0f12; color: #f4f4f5; font-family: sans-serif; }
  main { padding: 40px; max-width: 960px; margin: 0 auto; }
</style></head>
<body><main><h1>Architectural Sound System</h1><p>Verified fixture page content rendered in headless Chrome.</p></main></body>
</html>""",
                encoding="utf-8",
            )
            shots = root / "shots"
            report = site_audit.audit_url(
                root,
                contract={"id": "dark-fixture", "palette": {"theme_polarity": "dark"}, "typography": {"font_families": []}},
                screenshot_dir=shots,
                wait_ms=400,
            )
            self.assertTrue(report["passed"], report)
            self.assertEqual(report["viewports"]["desktop"]["verdict"]["detected_polarity"], "dark")
            self.assertEqual(report["viewports"]["mobile"]["verdict"]["detected_polarity"], "dark")
            self.assertTrue((shots / "desktop.png").is_file())
            self.assertTrue((shots / "mobile.png").is_file())


if __name__ == "__main__":
    unittest.main()
