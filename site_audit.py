#!/usr/bin/env python3
"""Render a built website in headless Chromium and audit it against a design contract."""

import argparse
import base64
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import urllib.request


BROWSER_CANDIDATES = (
    os.environ.get("CHROME_PATH"),
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    shutil.which("google-chrome"),
    shutil.which("chromium"),
    shutil.which("chromium-browser"),
    shutil.which("chrome"),
    shutil.which("msedge"),
)


def find_browser():
    for candidate in BROWSER_CANDIDATES:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate).resolve())
    return None


def _parse_rgb(css_color):
    if not css_color or not isinstance(css_color, str):
        return None
    s = css_color.strip().lower()
    if s.startswith("rgb"):
        inside = s[s.find("(") + 1 : s.rfind(")")]
        parts = [p.strip() for p in inside.replace("/", ",").split(",") if p.strip()]
        if len(parts) >= 3:
            try:
                r, g, b = (int(float(parts[i])) for i in range(3))
                a = float(parts[3]) if len(parts) >= 4 else 1.0
                return (r, g, b, a)
            except ValueError:
                return None
    if s.startswith("#"):
        h = s[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) in (6, 8):
            r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
            return (r, g, b, 1.0)
    return None


def _luminance(rgb):
    if not rgb:
        return None
    r, g, b = rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


class _CDPClient:
    """Minimal RFC 6455 WebSocket client over localhost TCP for Chromium CDP."""

    def __init__(self, ws_url, timeout=15.0):
        assert ws_url.startswith("ws://"), ws_url
        rest = ws_url[5:]
        hostport, _, path = rest.partition("/")
        host, _, port = hostport.partition(":")
        self.sock = socket.create_connection((host, int(port)), timeout=timeout)
        self.sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET /{path} HTTP/1.1\r\n"
            f"Host: {hostport}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("WebSocket handshake closed unexpectedly")
            buf += chunk
        header, _, extra = buf.partition(b"\r\n\r\n")
        if b"101 " not in header.split(b"\r\n", 1)[0]:
            raise RuntimeError(f"WebSocket upgrade failed: {header!r}")
        self._buf = bytearray(extra)
        self._next_id = 1
        self.events = []

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def _read_exact(self, n):
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise RuntimeError("CDP socket closed")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def _send_text(self, text):
        payload = text.encode("utf-8")
        mask = os.urandom(4)
        length = len(payload)
        header = bytearray([0x81])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def _recv_message(self):
        chunks = []
        while True:
            b1, b2 = self._read_exact(2)
            fin = (b1 & 0x80) != 0
            opcode = b1 & 0x0F
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read_exact(8))[0]
            if b2 & 0x80:
                mask = self._read_exact(4)
                data = bytearray(self._read_exact(length))
                for i in range(length):
                    data[i] ^= mask[i % 4]
                payload = bytes(data)
            else:
                payload = self._read_exact(length)
            if opcode == 0x8:
                raise RuntimeError("CDP closed connection")
            if opcode == 0x9:
                continue
            chunks.append(payload)
            if fin:
                return json.loads(b"".join(chunks).decode("utf-8"))

    def call(self, method, params=None):
        msg_id = self._next_id
        self._next_id += 1
        self._send_text(json.dumps({"id": msg_id, "method": method, "params": params or {}}))
        while True:
            msg = self._recv_message()
            if msg.get("id") == msg_id:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method} failed: {msg['error']}")
                return msg.get("result", {})
            self.events.append(msg)


_AUDIT_JS = r"""(() => {
  const docEl = document.documentElement;
  const body = document.body;
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const docStyle = getComputedStyle(docEl);
  const bodyStyle = body ? getComputedStyle(body) : docStyle;
  const fontsLoaded = [...document.fonts]
    .filter(f => f.status === 'loaded')
    .map(f => f.family.replace(/^['"]|['"]$/g, ''));
  const fontsFailed = [...document.fonts]
    .filter(f => f.status === 'error')
    .map(f => f.family.replace(/^['"]|['"]$/g, ''));

  const imgs = [...document.querySelectorAll('img')].map(img => ({
    src: img.currentSrc || img.getAttribute('src') || '',
    complete: img.complete,
    naturalWidth: img.naturalWidth,
    naturalHeight: img.naturalHeight,
  }));
  const videos = [...document.querySelectorAll('video')].map(v => ({
    src: v.currentSrc || v.getAttribute('src') || '',
    readyState: v.readyState,
    videoWidth: v.videoWidth,
    videoHeight: v.videoHeight,
    error: v.error ? v.error.message || String(v.error.code) : null,
  }));
  const canvases = [...document.querySelectorAll('canvas')].map(c => {
    const rect = c.getBoundingClientRect();
    let nonEmpty = rect.width > 0 && rect.height > 0 && c.width > 0 && c.height > 0;
    let uniqueSampled = null;
    try {
      const ctx = c.getContext('2d');
      if (ctx && c.width > 4 && c.height > 4) {
        const coords = [
          [Math.floor(c.width * 0.2), Math.floor(c.height * 0.2)],
          [Math.floor(c.width * 0.5), Math.floor(c.height * 0.5)],
          [Math.floor(c.width * 0.8), Math.floor(c.height * 0.8)],
        ];
        const pts = coords.map(([x, y]) => Array.from(ctx.getImageData(x, y, 1, 1).data).join(','));
        uniqueSampled = new Set(pts).size;
      }
    } catch (_) {}
    return {
      width: c.width,
      height: c.height,
      clientWidth: Math.round(rect.width),
      clientHeight: Math.round(rect.height),
      visible: nonEmpty && getComputedStyle(c).visibility !== 'hidden',
      uniqueSampled,
    };
  });

  const svgs = [...document.querySelectorAll('svg')];
  const largeSvgs = svgs.filter(s => {
    const r = s.getBoundingClientRect();
    return r.width >= 120 && r.height >= 120;
  }).length;

  const features = new Set();
  const projected = new Map();
  for (const el of document.querySelectorAll('body *')) {
    const r = el.getBoundingClientRect();
    if (r.width < 40 || r.height < 24 || r.bottom <= 0 || r.top >= vh ||
        r.right <= 0 || r.left >= vw) continue;
    const css = getComputedStyle(el);
    if (css.visibility === 'hidden' || +css.opacity === 0) continue;
    if (parseFloat(css.fontSize) >= vw * 0.11 && r.width >= vw * 0.45 &&
        (+css.opacity < 0.5 || css.color.startsWith('rgba(')) && el.textContent.trim())
      features.add('oversized_watermark');
    const matrix = new DOMMatrixReadOnly(css.transform === 'none' ? undefined : css.transform);
    if (Math.abs(matrix.b) > 0.04 && r.width >= 65 &&
        (el.matches('img') || el.querySelector('img') || css.backgroundImage.includes('url(')))
      features.add('tilted_photo');
    if (!matrix.is2D && (Math.abs(matrix.m13) > 0.01 || Math.abs(matrix.m43) > 1)) {
      const parent = el.parentElement;
      projected.set(parent, (projected.get(parent) || 0) + 1);
    }
  }
  if ([...projected.values()].some(n => n >= 3)) features.add('perspective_carousel');

  const h1 = document.querySelector('h1');
  const h1Style = h1 ? getComputedStyle(h1) : null;
  const sections = document.querySelectorAll('section, article, main > div, header, footer, canvas').length;
  const interactive = document.querySelectorAll('button, a[href], input, select, [role="button"], [role="tab"]').length;

  return {
    title: document.title,
    observedFeatures: [...features],
    viewport: [vw, vh],
    scrollWidth: docEl.scrollWidth,
    scrollHeight: docEl.scrollHeight,
    overflowX: docEl.scrollWidth > vw + 1,
    bodyBackground: bodyStyle.backgroundColor,
    htmlBackground: docStyle.backgroundColor,
    bodyColor: bodyStyle.color,
    bodyFont: bodyStyle.fontFamily,
    h1Font: h1Style ? h1Style.fontFamily : null,
    h1SizePx: h1Style ? parseFloat(h1Style.fontSize) : null,
    fontsLoaded: [...new Set(fontsLoaded)],
    fontsFailed: [...new Set(fontsFailed)],
    textLength: (body ? body.innerText : '').trim().length,
    sectionCount: sections,
    interactiveCount: interactive,
    images: imgs,
    brokenImages: imgs.filter(i => !i.complete || i.naturalWidth === 0).length,
    videos,
    brokenVideos: videos.filter(v => v.error !== null || (v.readyState === 0 && !document.querySelector('video[poster]'))).length,
    canvases,
    largeSvgCount: largeSvgs,
  };
})()"""


def evaluate_dom_against_contract(snapshot, contract=None, *, console_errors=0, failed_requests=0):
    """Evaluate a DOM audit snapshot against layout/media/contract expectations."""
    issues = []
    warnings = []
    bg = _parse_rgb(snapshot.get("bodyBackground"))
    if bg and bg[3] == 0.0:
        bg = _parse_rgb(snapshot.get("htmlBackground")) or bg
    bg_lum = _luminance(bg)

    if snapshot.get("overflowX"):
        issues.append(
            f"horizontal_overflow: scrollWidth={snapshot.get('scrollWidth')} > viewport={snapshot.get('viewport', [0])[0]}"
        )
    if snapshot.get("brokenImages", 0) > 0:
        issues.append(f"broken_images: {snapshot['brokenImages']} image(s) failed to load")
    if snapshot.get("brokenVideos", 0) > 0:
        issues.append(f"broken_videos: {snapshot['brokenVideos']} video(s) failed to load")
    for idx, c in enumerate(snapshot.get("canvases") or []):
        if c.get("width", 0) == 0 or c.get("height", 0) == 0 or c.get("clientWidth", 0) == 0:
            issues.append(f"collapsed_canvas[{idx}]: {c.get('clientWidth')}x{c.get('clientHeight')}")
    if snapshot.get("fontsFailed"):
        issues.append(f"failed_fonts: {', '.join(snapshot['fontsFailed'])}")
    if console_errors > 0:
        issues.append(f"console_or_runtime_errors: {console_errors}")
    if failed_requests > 0:
        warnings.append(f"failed_network_requests: {failed_requests}")
    if snapshot.get("textLength", 0) < 40 and not snapshot.get("canvases"):
        issues.append("empty_page: rendered text is shorter than 40 chars and no canvas is present")

    has_raster_or_stage = bool(snapshot.get("images") or snapshot.get("videos") or snapshot.get("canvases"))
    if snapshot.get("largeSvgCount", 0) >= 2 and not has_raster_or_stage:
        warnings.append("svg_only_visuals: large SVG graphics used without real raster photography, video, or canvas")

    if contract:
        for feature in contract.get("required_features", []):
            if feature not in snapshot.get("observedFeatures", []):
                issues.append(f"missing_reference_feature: {feature}")
        expected_polarity = (contract.get("palette") or {}).get("theme_polarity")
        if expected_polarity in {"dark", "light"} and bg_lum is not None:
            actual_polarity = "dark" if bg_lum < 0.35 else "light"
            if actual_polarity != expected_polarity:
                issues.append(
                    f"theme_polarity_mismatch: contract expects {expected_polarity} but body background luminance is {bg_lum:.2f} ({actual_polarity})"
                )

        loaded_cf = {f.casefold() for f in (snapshot.get("fontsLoaded") or [])}
        declared_fonts = (contract.get("typography") or {}).get("font_families") or []
        if declared_fonts and not any(f.casefold() in loaded_cf for f in declared_fonts[:3]):
            warnings.append(
                f"declared_fonts_not_loaded: expected one of {declared_fonts[:3]}, loaded={snapshot.get('fontsLoaded') or []}"
            )

    return {
        "passed": len(issues) == 0,
        "issues": issues,
        "warnings": warnings,
        "detected_polarity": ("dark" if bg_lum < 0.35 else "light") if bg_lum is not None else "unknown",
        "bg_luminance": round(bg_lum, 4) if bg_lum is not None else None,
    }


def _serve_directory(directory):
    class QuietHandler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(directory), **kwargs)

        def log_message(self, format, *args):
            return

    class QuietServer(ThreadingHTTPServer):
        def handle_error(self, request, client_address):
            return

    server = QuietServer(("127.0.0.1", 0), QuietHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def audit_url(
    target,
    *,
    contract=None,
    screenshot_dir=None,
    viewports=(("desktop", 1440, 900, False), ("mobile", 390, 844, True)),
    wait_ms=1400,
):
    browser = find_browser()
    if not browser:
        raise RuntimeError("No Chromium/Chrome/Edge executable found on PATH or standard install locations.")

    server = None
    url = str(target)
    if not url.startswith(("http://", "https://", "file://")):
        path = Path(url).resolve()
        if path.is_dir():
            server = _serve_directory(path)
            url = f"http://127.0.0.1:{server.server_port}/"
        elif path.is_file():
            server = _serve_directory(path.parent)
            url = f"http://127.0.0.1:{server.server_port}/{path.name}"
        else:
            raise FileNotFoundError(f"Audit target does not exist: {target}")

    if screenshot_dir is not None:
        screenshot_dir = Path(screenshot_dir)
        screenshot_dir.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(prefix="unfslop-cdp-", ignore_cleanup_errors=True) as profile:
        cmd = [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--remote-debugging-port=0",
            f"--user-data-dir={profile}",
            "about:blank",
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ws_url = None
        try:
            deadline = time.monotonic() + 15.0
            devtools_file = Path(profile) / "DevToolsActivePort"
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"Chromium exited before DevTools was ready ({proc.returncode})")
                try:
                    port = int(devtools_file.read_text(encoding="utf-8").split("\n", 1)[0])
                    with opener.open(f"http://127.0.0.1:{port}/json/list", timeout=2) as resp:
                        targets = json.load(resp)
                    ws_url = next((target.get("webSocketDebuggerUrl") for target in targets
                                   if target.get("type") == "page" and target.get("webSocketDebuggerUrl")), None)
                except (OSError, ValueError):
                    # Chromium can publish the port before the HTTP target is ready.
                    pass
                if ws_url:
                    break
                time.sleep(0.15)
            if not ws_url:
                raise RuntimeError("Timed out waiting for Chromium DevToolsActivePort")

            cdp = _CDPClient(ws_url, timeout=20.0)
            try:
                cdp.call("Page.enable")
                cdp.call("Runtime.enable")
                cdp.call("Network.enable")

                results = {}
                for label, width, height, mobile in viewports:
                    cdp.events.clear()
                    cdp.call(
                        "Emulation.setDeviceMetricsOverride",
                        {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": mobile},
                    )
                    cdp.call("Page.navigate", {"url": url})
                    time.sleep(wait_ms / 1000.0)
                    cdp.call("Runtime.evaluate", {"expression": "document.fonts.ready", "awaitPromise": True})
                    cdp.call("Page.bringToFront")
                    # Wait for finite entrance transitions without blocking on infinite loops.
                    cdp.call("Runtime.evaluate", {"expression": """Promise.race([
                        Promise.allSettled(document.getAnimations().filter(a =>
                            a.playState === 'running' && a.effect &&
                            a.effect.getComputedTiming().endTime <= 3000).map(a => a.finished)),
                        new Promise(resolve => setTimeout(resolve, 3200))
                    ]).then(() => true)""", "awaitPromise": True})
                    time.sleep(0.25)

                    eval_res = cdp.call("Runtime.evaluate", {"expression": _AUDIT_JS, "returnByValue": True})
                    snapshot = eval_res.get("result", {}).get("value") or {}

                    console_errors = sum(
                        1
                        for ev in cdp.events
                        if (ev.get("method") == "Runtime.consoleAPICalled" and ev.get("params", {}).get("type") == "error")
                        or ev.get("method") == "Runtime.exceptionThrown"
                    )
                    failed_requests = sum(
                        1
                        for ev in cdp.events
                        if ev.get("method") == "Network.loadingFailed"
                        and not ev.get("params", {}).get("canceled", False)
                    )

                    shot_info = None
                    if screenshot_dir is not None:
                        shot_b64 = cdp.call("Page.captureScreenshot", {"format": "png"}).get("data", "")
                        shot_bytes = base64.b64decode(shot_b64)
                        shot_path = screenshot_dir / f"{label}.png"
                        shot_path.write_bytes(shot_bytes)
                        shot_info = {
                            "path": str(shot_path.resolve()),
                            "sha256": hashlib.sha256(shot_bytes).hexdigest(),
                            "bytes": len(shot_bytes),
                        }

                    verdict = evaluate_dom_against_contract(
                        snapshot, contract, console_errors=console_errors, failed_requests=failed_requests
                    )
                    results[label] = {
                        "viewport": [width, height],
                        "console_errors": console_errors,
                        "failed_requests": failed_requests,
                        "screenshot": shot_info,
                        "snapshot": snapshot,
                        "verdict": verdict,
                    }
                all_passed = all(v["verdict"]["passed"] for v in results.values())
                return {
                    "status": "ok" if all_passed else "failed",
                    "passed": all_passed,
                    "url": url,
                    "browser": browser,
                    "contract_id": (contract or {}).get("id"),
                    "viewports": results,
                }
            finally:
                try:
                    cdp.call("Browser.close")
                except Exception:
                    pass
                cdp.close()
        finally:
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
            if server is not None:
                server.shutdown()
                server.server_close()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", help="URL, local directory, or HTML file to render and audit")
    parser.add_argument("--contract", type=Path, help="Path to design_contract.json or manifest.json")
    parser.add_argument("--out-dir", type=Path, help="Optional directory to save desktop/mobile PNG screenshots and audit.json")
    parser.add_argument("--wait-ms", type=int, default=1400)
    args = parser.parse_args()

    contract = None
    if args.contract:
        data = json.loads(args.contract.read_text(encoding="utf-8"))
        if "principal_reference" in data:
            contract = data["principal_reference"].get("design_system")
        elif "design_system" in data:
            contract = data["design_system"]
        else:
            contract = data

    report = audit_url(args.target, contract=contract, screenshot_dir=args.out_dir, wait_ms=args.wait_ms)
    if args.out_dir:
        (args.out_dir / "audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
