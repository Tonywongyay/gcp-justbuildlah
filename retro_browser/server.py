"""Multi-threaded local HTTP server for the Retro 2005 Google Search Browser."""

from __future__ import annotations

import json
import mimetypes
import socket
import sys
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, quote, urlparse

from .cache import RetroCache
from .rewriter import (
    _is_google_home_or_search,
    decode_html_bytes,
    neutralize_js,
    render_ie6_error_page,
    render_wikipedia_2005_fallback,
    rewrite_css,
    rewrite_html,
)
from .search_engine import (
    RetroSearchEngine,
    render_google_advanced,
    render_google_cached_picker,
    render_google_directory,
    render_google_froogle,
    render_google_home,
    render_google_images_page,
    render_google_imgres,
    render_google_preferences,
    render_google_serp,
)
from .wayback import WaybackClient, normalize_2005_url

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = PROJECT_ROOT / "static"
DATA_DIR = PROJECT_ROOT / "data"


class RetroAppState:
    def __init__(self, db_path: Optional[Path] = None):
        self.cache = RetroCache(db_path or (DATA_DIR / "cache.db"))
        self.wayback = WaybackClient(self.cache, max_concurrent=6)
        self.search = RetroSearchEngine(self.wayback, self.cache)


class RetroHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address, handler_cls, app_state: RetroAppState):
        self.app_state = app_state
        super().__init__(server_address, handler_cls)


class RetroRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:
        # Keep console output clean; only log errors or main page navigations
        msg = format % args
        if " /asset?" in msg or " /static/" in msg:
            return
        sys.stderr.write(f"[2005-browser] {self.address_string()} - {msg}\n")

    @property
    def app(self) -> RetroAppState:
        return self.server.app_state  # type: ignore[attr-defined]

    def _send_bytes(
        self,
        body: bytes,
        status: int = 200,
        content_type: str = "text/html; charset=utf-8",
        extra_headers: Optional[dict[str, str]] = None,
    ) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass

    def _send_html(self, html_str: str, status: int = 200) -> None:
        self._send_bytes(html_str.encode("utf-8"), status=status, content_type="text/html; charset=utf-8")

    def _send_json(self, obj, status: int = 200) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send_bytes(raw, status=status, content_type="application/json; charset=utf-8")

    def _redirect(self, location: str) -> None:
        try:
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass

    def _qs_param(self, qs: dict[str, list[str]], key: str, default: str = "") -> str:
        vals = qs.get(key)
        return vals[0] if vals else default

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/clear-cache":
            self.app.cache.clear()
            self._send_json({"ok": True})
            return
        self._send_json({"error": "Not found"}, status=404)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query, keep_blank_values=True)

        ts = self._qs_param(qs, "ts", "20050615") or "20050615"
        strict = self._qs_param(qs, "strict", "1") != "0"

        # 1. Browser Desktop Shell
        if path in ("/", "/index.html"):
            self._serve_static("shell.html")
            return

        # 2. Static Files
        if path.startswith("/static/"):
            rel = path[len("/static/"):]
            self._serve_static(rel)
            return

        if path == "/favicon.ico":
            self._serve_static("google_favicon_2005.ico")
            return

        # 3. 2005 Google Search Engine Suite
        if path in ("/google", "/google/"):
            self._send_html(render_google_home(ts, strict))
            return

        if path == "/google/search":
            q = self._qs_param(qs, "q", "").strip()
            if not q:
                self._redirect(f"/google?ts={quote(ts)}&strict={'1' if strict else '0'}")
                return
            try:
                start = max(0, int(self._qs_param(qs, "start", "0") or "0"))
            except ValueError:
                start = 0
            results, elapsed = self.app.search.search_web(q, target_ts=ts)
            # Working "I'm Feeling Lucky"!
            if qs.get("btnI") and results:
                top = results[0]
                self._redirect(
                    f"/browse?url={quote(top.url, safe='')}&ts={quote(top.ts or ts)}&strict={'1' if strict else '0'}"
                )
                return
            self._send_html(render_google_serp(q, results, elapsed, start=start, ts=ts, strict=strict))
            return

        if path == "/google/images":
            q = self._qs_param(qs, "q", "").strip()
            if not q:
                self._send_html(render_google_images_page("", [], 0.01, ts=ts, strict=strict))
            else:
                imgs, elapsed = self.app.search.search_images(q, target_ts=ts)
                self._send_html(render_google_images_page(q, imgs, elapsed, ts=ts, strict=strict))
            return

        if path == "/google/imgres":
            img = self._qs_param(qs, "img", "")
            page = self._qs_param(qs, "page", "http://en.wikipedia.org/wiki/Main_Page")
            title = self._qs_param(qs, "title", "Image")
            self._send_html(render_google_imgres(img, page, title, ts=ts, strict=strict))
            return

        if path == "/google/directory":
            self._send_html(render_google_directory(ts=ts, strict=strict))
            return

        if path == "/google/advanced":
            self._send_html(render_google_advanced(ts=ts, strict=strict))
            return

        if path == "/google/preferences":
            self._send_html(render_google_preferences(ts=ts, strict=strict))
            return

        if path == "/google/froogle":
            q = self._qs_param(qs, "q", "").strip()
            self._send_html(render_google_froogle(q, ts=ts, strict=strict))
            return

        if path == "/google/cached":
            target_url = normalize_2005_url(self._qs_param(qs, "url", ""))
            if not target_url:
                self._redirect(f"/google?ts={quote(ts)}")
                return
            snaps = self.app.wayback.list_2005_snapshots(target_url)
            self._send_html(render_google_cached_picker(target_url, snaps, ts=ts, strict=strict))
            return

        # 4. Wayback 2005 Webpage Proxy
        if path == "/browse":
            raw_url = self._qs_param(qs, "url", "").strip()
            subframe = self._qs_param(qs, "subframe", "0") == "1"
            self._handle_browse(raw_url, ts, strict, subframe)
            return

        # 5. Wayback 2005 Asset Proxy (images, CSS, JS, favicons)
        if path == "/asset":
            raw_url = self._qs_param(qs, "url", "").strip()
            self._handle_asset(raw_url, ts)
            return

        # 6. Utility JSON / Source APIs
        if path == "/api/source":
            raw_url = self._qs_param(qs, "url", "").strip()
            self._handle_source(raw_url, ts)
            return

        if path == "/api/snapshots":
            raw_url = self._qs_param(qs, "url", "").strip()
            snaps = self.app.wayback.list_2005_snapshots(raw_url) if raw_url else []
            self._send_json({"url": raw_url, "snapshots": snaps})
            return

        if path == "/api/status":
            self._send_json(self.app.cache.stats())
            return

        self._send_html("<h1>404 Not Found</h1>", status=404)

    def _serve_static(self, rel_path: str) -> None:
        safe = (STATIC_DIR / rel_path).resolve()
        try:
            safe.relative_to(STATIC_DIR.resolve())
        except ValueError:
            self._send_bytes(b"Forbidden", status=403, content_type="text/plain")
            return
        if not safe.is_file():
            self._send_bytes(b"Not Found", status=404, content_type="text/plain")
            return
        ctype, _ = mimetypes.guess_type(str(safe))
        if safe.suffix == ".ico":
            ctype = "image/x-icon"
        elif safe.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif safe.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif safe.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        body = safe.read_bytes()
        cache_hdr = {"Cache-Control": "public, max-age=3600"} if safe.suffix in (".gif", ".ico", ".png") else {"Cache-Control": "no-cache"}
        self._send_bytes(body, status=200, content_type=ctype or "application/octet-stream", extra_headers=cache_hdr)

    def _handle_browse(self, raw_url: str, ts: str, strict: bool, subframe: bool) -> None:
        url = normalize_2005_url(raw_url)
        if not url:
            self._redirect(f"/google?ts={quote(ts)}&strict={'1' if strict else '0'}")
            return

        # Keep google.com links inside our working 2005 Google engine!
        g_redir = _is_google_home_or_search(url)
        if g_redir and not subframe:
            sep = "&" if "?" in g_redir else "?"
            self._redirect(f"{g_redir}{sep}ts={quote(ts)}&strict={'1' if strict else '0'}")
            return

        wb = self.app.wayback.fetch(url, target_ts=ts, strict_2005=strict, is_asset=False)

        # Seamless fallback: if a specific 2005 Wikipedia article wasn't captured by Wayback,
        # render its authentic 2005 Wikipedia revision in classic 2005 Monobook skin!
        if not wb.ok and (urlparse(url).hostname or "").lower() == "en.wikipedia.org":
            wiki_fb = self.app.search.fetch_wikipedia_2005_html(url, ts)
            if wiki_fb:
                canon_title, rev_ts, body_html = wiki_fb
                page = render_wikipedia_2005_fallback(canon_title, rev_ts, body_html, url, ts, strict)
                self._send_html(page, status=200)
                return

        if not wb.ok:
            err_html = render_ie6_error_page(
                url=url,
                requested_ts=ts,
                reason=wb.error_reason or f"HTTP {wb.status_code}",
                post_2005_ts=wb.post_2005_ts,
            )
            self._send_html(err_html, status=200)
            return

        ctype_low = (wb.content_type or "").lower()
        sniff = wb.body[:512].lstrip().lower()
        is_html = (
            "text/html" in ctype_low
            or "application/xhtml" in ctype_low
            or sniff.startswith((b"<!doctype html", b"<html", b"<head", b"<body", b"<frameset", b"<table"))
        )

        if not is_html:
            self._send_bytes(wb.body, status=200, content_type=wb.content_type or "application/octet-stream")
            return

        rewritten, title, snippet = rewrite_html(
            raw_bytes=wb.body,
            content_type=wb.content_type,
            page_url=wb.final_original_url or url,
            resolved_ts=wb.resolved_ts or ts,
            requested_ts=ts,
            strict=strict,
            subframe=subframe,
        )

        # Auto-index browsed 2005 pages into local SQLite so 2005 Google gets smarter as you surf!
        if not subframe and title:
            domain = urlparse(wb.final_original_url or url).hostname or ""
            self.app.cache.index_crawled_page(
                url=wb.final_original_url or url,
                domain=domain,
                title=title,
                snippet=snippet,
                size_kb=max(1, len(wb.body) // 1024),
                resolved_ts=wb.resolved_ts or ts,
            )

        self._send_html(rewritten, status=200)

    def _handle_asset(self, raw_url: str, ts: str) -> None:
        url = normalize_2005_url(raw_url)
        if not url:
            self._send_bytes(b"", status=404, content_type="text/plain")
            return

        wb = self.app.wayback.fetch(url, target_ts=ts, strict_2005=True, is_asset=True)
        if not wb.ok:
            self._send_bytes(b"", status=404, content_type="text/plain")
            return

        ctype = wb.content_type or "application/octet-stream"
        ctype_low = ctype.lower()
        path_low = urlparse(url).path.lower()
        body = wb.body

        if "text/css" in ctype_low or path_low.endswith(".css"):
            css_txt = decode_html_bytes(body, ctype)
            rewritten_css = rewrite_css(css_txt, wb.final_original_url or url, wb.resolved_ts or ts)
            body = rewritten_css.encode("utf-8")
            ctype = "text/css; charset=utf-8"
        elif "javascript" in ctype_low or path_low.endswith(".js"):
            js_txt = decode_html_bytes(body, ctype)
            body = neutralize_js(js_txt).encode("utf-8")
            ctype = "application/javascript; charset=utf-8"

        self._send_bytes(
            body,
            status=200,
            content_type=ctype,
            extra_headers={"Cache-Control": "public, max-age=86400"},
        )

    def _handle_source(self, raw_url: str, ts: str) -> None:
        url = normalize_2005_url(raw_url)
        if not url or (urlparse(url).hostname or "").lower() in ("google.com", "www.google.com"):
            txt = render_google_home(ts, True)
            self._send_bytes(txt.encode("utf-8"), status=200, content_type="text/plain; charset=utf-8")
            return
        wb = self.app.wayback.fetch(url, target_ts=ts, strict_2005=True, is_asset=False)
        if not wb.ok:
            self._send_bytes(f"<!-- Unable to retrieve 2005 source for {url} -->".encode("utf-8"), status=200, content_type="text/plain; charset=utf-8")
            return
        txt = decode_html_bytes(wb.body, wb.content_type)
        self._send_bytes(txt.encode("utf-8"), status=200, content_type="text/plain; charset=utf-8")


def _find_available_port(host: str, preferred_port: int) -> int:
    for p in [preferred_port, preferred_port + 1, preferred_port + 2, 8005, 0]:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, p))
                return s.getsockname()[1]
            except OSError:
                continue
    return preferred_port


def run_server(host: str = "127.0.0.1", port: int = 2005, open_browser: bool = True) -> None:
    actual_port = _find_available_port(host, port)
    app_state = RetroAppState()
    httpd = RetroHTTPServer((host, actual_port), RetroRequestHandler, app_state)
    url = f"http://{host}:{actual_port}/"

    print("=" * 64)
    print("  RETRO 2005 GOOGLE SEARCH BROWSER (Wayback Machine Powered)")
    print("=" * 64)
    print(f"  Open in browser : {url}")
    print(f"  Cache database  : {app_state.cache.db_path}")
    print("  Press Ctrl+C to stop the server.")
    print("=" * 64)

    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down 2005 Browser server...")
    finally:
        httpd.server_close()
