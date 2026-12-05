"""End-to-end verification tests for the Retro 2005 Google Search Browser."""

from __future__ import annotations

import sys
import threading
import time
import requests

from retro_browser.server import RetroAppState, RetroHTTPServer, RetroRequestHandler


def main() -> int:
    state = RetroAppState()
    srv = RetroHTTPServer(("127.0.0.1", 0), RetroRequestHandler, state)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{port}"
    s = requests.Session()

    def check(name: str, url: str, must_contain=(), must_not_contain=(), expect_status=(200,)):
        t0 = time.time()
        r = s.get(base + url, timeout=25, allow_redirects=False)
        dt = time.time() - t0
        ctype = r.headers.get("content-type", "")
        txt = r.text if ("text" in ctype or "json" in ctype or "javascript" in ctype) else f"<{len(r.content)} bytes>"
        ok = r.status_code in expect_status
        if not ok:
            print(f"  FAIL unexpected HTTP {r.status_code} (expected {expect_status})")
        for m in must_contain:
            if m not in txt:
                ok = False
                print(f"  FAIL missing {m!r}")
        for m in must_not_contain:
            if m in txt:
                ok = False
                print(f"  FAIL forbidden {m!r}")
        tag = "PASS" if ok else "FAIL"
        print(f"[{tag}] {name:34s} HTTP {r.status_code} ({dt:.2f}s, {len(r.content)}B)")
        return r, ok

    tests = [
        ("Shell HTML", "/", ("Microsoft Internet Explorer", "Google Toolbar", "me-taskbar", "Windows Me"), (), (200,)),
        ("Shell CSS", "/static/shell.css", ("#me-desktop", "skin-firefox"), (), (200,)),
        ("Shell JS", "/static/shell.js", ("RetroShell", "HISTORICAL_DATES"), (), (200,)),
        ("Bridge JS", "/static/bridge.js", ("__RETRO_BRIDGE_INSTALLED__", "Macromedia Flash Player 7"), (), (200,)),
        ("Google 2005 Logo GIF", "/static/google_logo_2005.gif", (), (), (200,)),
        ("Google 2005 Home", "/google?ts=20050615", ("Searching 8,058,044,651 web pages", "I'm Feeling Lucky", "Froogle"), (), (200,)),
        ("Google Directory", "/google/directory?ts=20050615", ("Google Directory", "Slashdot", "Neopets"), (), (200,)),
        ("Google Advanced", "/google/advanced?ts=20050615", ("Advanced Search", "exact phrase"), (), (200,)),
        ("Google Froogle", "/google/froogle?ts=20050615", ("Froogle", "Newegg.com"), (), (200,)),
        ("Search: ipod (2005)", "/google/search?q=ipod&ts=20050615", ("Apple", "IPod", "/browse?url="), (), (200,)),
        ("Search: ferrari (live WB+Wiki)", "/google/search?q=ferrari&ts=20050615", ("Ferrari", "/browse?url="), (), (200,)),
        ("Search: ChatGPT (anachronism!)", "/google/search?q=ChatGPT&ts=20050615", ("did not match any",), ("OpenAI",), (200,)),
        ("Search: site:slashdot.org", "/google/search?q=site:slashdot.org&ts=20050615", ("slashdot.org", "/browse?url="), (), (200,)),
        ("Google Lucky redirect", "/google/search?q=slashdot&btnI=1&ts=20050615", (), (), (302,)),
        ("Google Images: mars", "/google/images?q=mars&ts=20050615", ("Images", "/google/imgres"), (), (200,)),
        ("Proxy BBC 2005", "/browse?url=http://www.bbc.co.uk/&ts=20050615&strict=1", ("/static/bridge.js", "/browse?url=", "/asset?url="), ("web.archive.org/web/",), (200,)),
        ("Proxy Slashdot 2005", "/browse?url=http://slashdot.org/&ts=20050615&strict=1", ("/static/bridge.js", "Slashdot"), (), (200,)),
        ("Proxy BBC 2005 (from cache!)", "/browse?url=http://www.bbc.co.uk/&ts=20050615&strict=1", ("/static/bridge.js",), (), (200,)),
        ("Strict 2005 Lock: chatgpt.com", "/browse?url=http://chatgpt.com/&ts=20050615&strict=1", ("The page cannot be displayed", "2005 Time Machine Note"), (), (200,)),
        ("Cached Snapshots: youtube.com", "/google/cached?url=http://www.youtube.com/&ts=20050615", ("2005", "Open this 2005 snapshot"), (), (200,)),
        ("View Source API", "/api/source?url=http://www.bbc.co.uk/&ts=20050615", ("<html",), (), (200,)),
        ("Status JSON API", "/api/status", ("cached_items", "indexed_pages"), (), (200,)),
    ]

    all_ok = True
    for args in tests:
        _, ok = check(*args)
        all_ok = all_ok and ok

    srv.shutdown()
    print("\nALL TESTS PASSED!" if all_ok else "\nSOME TESTS FAILED!")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
