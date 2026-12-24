"""Local headless Chrome over the DevTools protocol. The only socket this tool opens is to 127.0.0.1.

Finds Chrome, Chromium or Edge on macOS, Windows or Linux (or INSIDEVIEW_CHROME), starts it with a throwaway profile
and remote debugging on a port the browser picks, and talks to it with a small built-in WebSocket client, so no
package is needed. Every request the page makes is intercepted: file: and data: load, anything else is failed and
recorded, so a check can prove the page used no network.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LOCAL = "127.0.0.1"


def find_chrome() -> str | None:
    env = os.environ.get("INSIDEVIEW_CHROME")
    if env and Path(env).exists():
        return env
    cands = []
    if sys.platform == "darwin":
        cands = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                 "/Applications/Chromium.app/Contents/MacOS/Chromium",
                 "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                 str(Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
    elif os.name == "nt":
        for base in (os.environ.get("PROGRAMFILES", r"C:\Program Files"), os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
                     os.environ.get("LOCALAPPDATA", "")):
            cands += [os.path.join(base, r"Google\Chrome\Application\chrome.exe"),
                      os.path.join(base, r"Microsoft\Edge\Application\msedge.exe")]
    for c in cands:
        if c and Path(c).exists():
            return c
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome", "msedge"):
        p = shutil.which(name)
        if p:
            return p
    return None


class _WS:
    """Minimal RFC 6455 client: text frames out (masked), text or continuation frames in."""

    def __init__(self, host, port, path, timeout=60):
        if host != LOCAL:
            raise ValueError("only the local browser may be reached")
        self.s = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.s.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.s.recv(4096)
            if not chunk:
                raise ConnectionError("browser closed the connection during the handshake")
            buf += chunk
        head, self.rest = buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ConnectionError("browser refused the WebSocket upgrade")

    def _read(self, n):
        while len(self.rest) < n:
            chunk = self.s.recv(1 << 20)
            if not chunk:
                raise ConnectionError("browser closed the connection")
            self.rest += chunk
        out, self.rest = self.rest[:n], self.rest[n:]
        return out

    def send(self, text: str):
        data = text.encode()
        hdr = bytearray([0x81])
        n = len(data)
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 1 << 16:
            hdr.append(0x80 | 126)
            hdr += struct.pack(">H", n)
        else:
            hdr.append(0x80 | 127)
            hdr += struct.pack(">Q", n)
        mask = os.urandom(4)
        hdr += mask
        self.s.sendall(bytes(hdr) + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def recv(self) -> str:
        parts = []
        while True:
            b0, b1 = self._read(2)
            op, n = b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            if b1 & 0x80:
                mask = self._read(4)
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(self._read(n)))
            else:
                payload = self._read(n)
            if op == 0x8:
                raise ConnectionError("browser closed the DevTools socket")
            if op == 0x9:
                continue
            if op in (0x1, 0x0, 0x2):
                parts.append(payload)
                if b0 & 0x80:
                    return b"".join(parts).decode("utf-8", "replace")

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


class Browser:
    def __init__(self, width=1920, height=1080, scale=1):
        exe = find_chrome()
        if not exe:
            raise RuntimeError("no Chrome, Chromium or Edge found; set INSIDEVIEW_CHROME to its path")
        self.profile = tempfile.mkdtemp(prefix="insideview-chrome-")
        args = [exe, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.profile}",
                "--remote-debugging-address=127.0.0.1", "--no-first-run", "--no-default-browser-check",
                "--disable-background-networking", "--disable-component-update", "--disable-sync",
                "--disable-extensions", "--disable-default-apps", "--metrics-recording-only", "--mute-audio",
                "--disable-background-timer-throttling", "--disable-renderer-backgrounding", "--hide-scrollbars",
                "--force-color-profile=srgb", "--font-render-hinting=none", f"--window-size={width},{height}",
                "about:blank"]
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        port_file = Path(self.profile) / "DevToolsActivePort"
        for _ in range(300):
            if port_file.exists() and port_file.read_text().strip():
                break
            time.sleep(0.05)
        else:
            self.close()
            raise RuntimeError("the browser did not open its DevTools port")
        lines = port_file.read_text().splitlines()
        port, path = int(lines[0]), lines[1] if len(lines) > 1 else "/devtools/browser"
        self.ws = _WS(LOCAL, port, path)
        self.i, self.session, self.blocked, self.events, self.allow_dir = 0, None, [], [], None
        tid = self.call("Target.createTarget", url="about:blank")["targetId"]
        self.session = self.call("Target.attachToTarget", targetId=tid, flatten=True)["sessionId"]
        self.call("Fetch.enable", patterns=[{"urlPattern": "*"}])
        self.call("Page.enable")
        self.call("Runtime.enable")
        self.viewport(width, height, scale)

    def viewport(self, width, height, scale=1):
        self.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=scale, mobile=False)

    def _handle(self, msg):
        if msg.get("method") == "Fetch.requestPaused":
            p = msg["params"]
            url = p["request"]["url"]
            if url.startswith(("data:", "about:")) or self._local_file(url):
                self._send("Fetch.continueRequest", {"requestId": p["requestId"]}, wait=False)
            else:
                self.blocked.append(url)
                self._send("Fetch.failRequest", {"requestId": p["requestId"], "errorReason": "BlockedByClient"}, wait=False)
        elif msg.get("method") == "Runtime.exceptionThrown":
            self.events.append(msg["params"]["exceptionDetails"].get("text", "exception"))
        elif msg.get("method") == "Runtime.consoleAPICalled" and msg["params"].get("type") == "error":
            self.events.append(" ".join(str(a.get("value", "")) for a in msg["params"].get("args", [])))

    def _local_file(self, url):
        """A file: URL with no host whose path sits in the folder of the page being opened."""
        from urllib.parse import urlsplit, unquote
        u = urlsplit(url)
        if u.scheme != "file" or u.netloc not in ("", "localhost") or not self.allow_dir:
            return False
        path = unquote(u.path)
        if os.name == "nt" and len(path) > 2 and path[0] == "/" and path[2] == ":":
            path = path[1:]
        try:
            Path(path).resolve().relative_to(self.allow_dir)
            return True
        except (ValueError, OSError):
            return False

    def _send(self, method, params, wait=True):
        self.i += 1
        my = self.i
        msg = {"id": my, "method": method, "params": params}
        if self.session and not method.startswith("Target."):
            msg["sessionId"] = self.session
        self.ws.send(json.dumps(msg))
        if not wait:
            return None
        while True:
            m = json.loads(self.ws.recv())
            if m.get("id") == my:
                if "error" in m:
                    raise RuntimeError(f"{method}: {m['error']}")
                return m.get("result", {})
            self._handle(m)

    def call(self, method, **params):
        return self._send(method, params)

    def js(self, expr):
        r = self.call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(json.dumps(r["exceptionDetails"])[:600])
        return r["result"].get("value")

    def open(self, path: Path, hash_=""):
        self.allow_dir = Path(path).resolve().parent
        url = Path(path).resolve().as_uri() + hash_
        self.call("Page.navigate", url=url)
        for _ in range(400):
            if self.js("document.readyState") == "complete":
                break
            time.sleep(0.025)
        self.js("document.fonts.ready.then(() => document.fonts.size)")

    def shot(self, width=1920, height=1080, scale=1, fmt="png"):
        r = self.call("Page.captureScreenshot", format=fmt, captureBeyondViewport=False,
                      clip={"x": 0, "y": 0, "width": width, "height": height, "scale": scale})
        return base64.b64decode(r["data"])

    def pdf(self):
        r = self.call("Page.printToPDF", printBackground=True, preferCSSPageSize=True)
        return base64.b64decode(r["data"])

    def close(self):
        try:
            if getattr(self, "ws", None):
                self.ws.close()
        finally:
            if getattr(self, "proc", None):
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
            shutil.rmtree(self.profile, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
