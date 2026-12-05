"""Polite, strict-2005-aware Wayback Machine client."""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse, urlunparse

import requests
from requests.adapters import HTTPAdapter

from .cache import RetroCache

WAYBACK_WEB_RE = re.compile(
    r"^https?://web\.archive\.org/web/(\d{4,14})(?:[a-z_]*)/(https?://.*|//.*|.+)$",
    re.IGNORECASE,
)

# Dead 2005 ad networks & analytics trackers that mostly 404 or hang on Wayback Machine
BLOCKED_TRACKER_DOMAINS = (
    "doubleclick.net",
    "googlesyndication.com",
    "google-analytics.com",
    "hitbox.com",
    "webtrendslive.com",
    "fastclick.net",
    "valueclick.net",
    "2o7.net",
    "quantserve.com",
    "tribalfusion.com",
    "burstnet.com",
    "casalemedia.com",
    "atdmt.com",
    "advertising.com",
    "serving-sys.com",
    "adbrite.com",
    "statcounter.com",
    "mediaplex.com",
    "questionmarket.com",
    "yieldmanager.com",
    "rightmedia.com",
    "zedo.com",
    "realmedia.com",
    "pointroll.com",
    "eyewonder.com",
    "ads.yimg.com",
    "ad.yieldmanager.com",
    "pagead2.googlesyndication.com",
    "b.scorecardresearch.com",
    "pixel.quantserve.com",
    "ar.atwola.com",
    "metrics.cnn.com",
    "oasn04.247realmedia.com",
    "view.atdmt.com",
    "spe.atdmt.com",
)

TRANSPARENT_GIF_1X1 = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!"
    b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00"
    b"\x00\x02\x02D\x01\x00;"
)


@dataclass
class WaybackResponse:
    ok: bool
    status_code: int
    original_url: str
    final_original_url: str
    resolved_ts: str
    content_type: str
    body: bytes
    from_cache: bool = False
    error_reason: str = ""
    post_2005_ts: str = ""


def strip_wayback_wrapper(url: str) -> str:
    """Unwrap any web.archive.org/web/<ts>/<orig> URL back to pure original URL."""
    url = url.strip()
    for _ in range(3):
        m = WAYBACK_WEB_RE.match(url)
        if not m:
            break
        inner = m.group(2)
        if inner.startswith("//"):
            inner = "http:" + inner
        elif not inner.startswith(("http://", "https://")):
            inner = "http://" + inner
        url = inner
    return url


def normalize_2005_url(raw_url: str) -> str:
    """Normalize a user or link URL into a clean 2005 http:// URL."""
    u = strip_wayback_wrapper(raw_url.strip())
    if not u:
        return ""
    if u.startswith("//"):
        u = "http:" + u
    elif not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", u):
        u = "http://" + u
    parsed = urlparse(u)
    scheme = "http" if parsed.scheme in ("http", "https", "") else parsed.scheme
    netloc = parsed.netloc
    # Strip default :80 port to keep cache keys consistent
    if netloc.endswith(":80"):
        netloc = netloc[:-3]
    elif netloc.endswith(":443"):
        netloc = netloc[:-4]
    path = parsed.path or "/"
    return urlunparse((scheme, netloc, path, parsed.params, parsed.query, ""))


def is_blocked_tracker(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    if not host:
        return False
    for blocked in BLOCKED_TRACKER_DOMAINS:
        if host == blocked or host.endswith("." + blocked):
            return True
    return False


def format_timestamp_human(ts: str) -> str:
    """Convert '20050615233104' -> 'Jun 15, 2005'."""
    if not ts or len(ts) < 8:
        return "2005"
    months = [
        "Jan", "Feb", "Mar", "Apr", "May", "Jun",
        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
    ]
    try:
        y = ts[0:4]
        m = int(ts[4:6])
        d = int(ts[6:8])
        m_name = months[m - 1] if 1 <= m <= 12 else "Jun"
        return f"{m_name} {d}, {y}"
    except Exception:
        return ts[:4]


class WaybackClient:
    """Rate-limit-polite client for fetching 2005 Wayback Machine pages and assets."""

    def __init__(self, cache: RetroCache, max_concurrent: int = 6):
        self.cache = cache
        self._sem = threading.Semaphore(max_concurrent)
        self._session = requests.Session()
        adapter = HTTPAdapter(pool_connections=16, pool_maxsize=16)
        self._session.mount("https://", adapter)
        self._session.mount("http://", adapter)
        self._session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/4.0 (compatible; MSIE 6.0; Windows NT 5.1; SV1; "
                    "Retro2005WaybackBrowser/1.0)"
                ),
                "Accept": "*/*",
            }
        )

    def _get(self, url: str, params: Optional[dict] = None, timeout: float = 16.0, allow_redirects: bool = True) -> requests.Response:
        last_exc: Optional[Exception] = None
        for attempt in range(2):
            with self._sem:
                try:
                    resp = self._session.get(
                        url,
                        params=params,
                        timeout=timeout,
                        allow_redirects=allow_redirects,
                    )
                    if resp.status_code in (429, 503) and attempt == 0:
                        time.sleep(0.9)
                        continue
                    return resp
                except requests.RequestException as exc:
                    last_exc = exc
                    if attempt == 0:
                        time.sleep(0.4)
        assert last_exc is not None
        raise last_exc

    @staticmethod
    def _extract_resolved_info(final_wb_url: str, fallback_ts: str, fallback_orig: str) -> tuple[str, str]:
        m = WAYBACK_WEB_RE.match(final_wb_url)
        if m:
            ts = m.group(1)
            orig = m.group(2)
            if orig.startswith("//"):
                orig = "http:" + orig
            elif not orig.startswith(("http://", "https://")):
                orig = "http://" + orig
            return ts, normalize_2005_url(orig)
        return fallback_ts, fallback_orig

    def find_pre_2006_timestamp(self, url: str, target_ts: str = "20050615", max_year_end: str = "20051231") -> Optional[tuple[str, str]]:
        """Query Wayback CDX for the closest capture on or before max_year_end (<=2005)."""
        cache_key = f"{max_year_end}|{target_ts[:6]}|{url}"
        cached = self.cache.get_kv("cdx_closest", cache_key, max_age_sec=86400 * 7)
        if cached is not None:
            return tuple(cached) if cached else None

        # Try exact URL first, then toggle www. if root/page missed
        candidates = [url]
        parsed = urlparse(url)
        host = parsed.hostname or ""
        if host.startswith("www."):
            alt = url.replace("://www.", "://", 1)
            candidates.append(alt)
        elif host and "." in host and host.count(".") == 1:
            alt = url.replace("://", "://www.", 1)
            candidates.append(alt)

        for cand in candidates:
            try:
                resp = self._get(
                    "https://web.archive.org/cdx/search/cdx",
                    params={
                        "url": cand,
                        "from": "19960101",
                        "to": max_year_end,
                        "output": "json",
                        "filter": "statuscode:200",
                        "limit": -1,
                    },
                    timeout=10.0,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    if isinstance(data, list) and len(data) > 1:
                        # Row: [urlkey, timestamp, original, mimetype, statuscode, digest, length]
                        row = data[-1]
                        res = (str(row[1]), normalize_2005_url(str(row[2])))
                        self.cache.put_kv("cdx_closest", cache_key, list(res))
                        return res
            except Exception:
                continue

        self.cache.put_kv("cdx_closest", cache_key, [])
        return None

    def list_2005_snapshots(self, raw_url: str) -> list[dict]:
        """Return up to 12 monthly 2005 captures (or pre-2006 captures) for a URL."""
        url = normalize_2005_url(raw_url)
        cached = self.cache.get_kv("cdx_list_2005", url, max_age_sec=86400 * 3)
        if cached is not None:
            return cached

        results: list[dict] = []
        try:
            resp = self._get(
                "https://web.archive.org/cdx/search/cdx",
                params={
                    "url": url,
                    "from": "20050101",
                    "to": "20051231",
                    "output": "json",
                    "filter": "statuscode:200",
                    "collapse": "timestamp:6",
                    "limit": 12,
                },
                timeout=10.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, list) and len(data) > 1:
                    for row in data[1:]:
                        ts = str(row[1])
                        results.append(
                            {
                                "timestamp": ts,
                                "label": format_timestamp_human(ts),
                                "original": normalize_2005_url(str(row[2])),
                                "length": int(row[6]) if str(row[6]).isdigit() else 0,
                            }
                        )
        except Exception:
            pass

        if not results:
            older = self.find_pre_2006_timestamp(url, "20051231", "20051231")
            if older:
                results.append(
                    {
                        "timestamp": older[0],
                        "label": format_timestamp_human(older[0]),
                        "original": older[1],
                        "length": 0,
                    }
                )

        self.cache.put_kv("cdx_list_2005", url, results)
        return results

    def fetch(
        self,
        raw_url: str,
        target_ts: str = "20050615",
        strict_2005: bool = True,
        is_asset: bool = False,
    ) -> WaybackResponse:
        """Fetch a webpage or asset from the Wayback Machine locked to 2005."""
        url = normalize_2005_url(raw_url)
        if not url:
            return WaybackResponse(False, 400, raw_url, raw_url, target_ts, "text/plain", b"", error_reason="Invalid URL")

        # Instant-block dead 2005 ad/tracker servers so pages snap open
        if is_asset and is_blocked_tracker(url):
            lower = url.lower()
            if lower.endswith(".js") or ".js?" in lower:
                return WaybackResponse(True, 200, url, url, target_ts, "application/javascript", b"/* blocked 2005 tracker */", from_cache=True)
            return WaybackResponse(True, 200, url, url, target_ts, "image/gif", TRANSPARENT_GIF_1X1, from_cache=True)

        # Clean target timestamp (ensure YYYYMMDD or YYYYMMDDhhmmss)
        ts_clean = re.sub(r"\D", "", target_ts or "20050615")
        if len(ts_clean) < 8:
            ts_clean = "20050615"
        ts_clean = ts_clean[:14]

        # Check SQLite disk cache first
        cached = self.cache.get_snapshot(url, ts_clean, strict_2005, is_asset)
        if cached is not None:
            return WaybackResponse(
                ok=cached["status_code"] < 400,
                status_code=cached["status_code"],
                original_url=url,
                final_original_url=cached["final_original_url"],
                resolved_ts=cached["resolved_ts"],
                content_type=cached["content_type"],
                body=bytes(cached["body"]),
                from_cache=True,
                error_reason="" if cached["status_code"] < 400 else "Cached unavailable",
            )

        # Use `im_` for obvious image assets or `id_` for raw unmodified original content
        modifier = "id_"
        wb_url = f"https://web.archive.org/web/{ts_clean}{modifier}/{url}"

        try:
            resp = self._get(wb_url, timeout=12.0 if is_asset else 18.0, allow_redirects=True)
        except Exception as exc:
            return WaybackResponse(
                False,
                504,
                url,
                url,
                ts_clean,
                "text/plain",
                b"",
                error_reason=f"Wayback Machine connection error: {exc}",
            )

        resolved_ts, final_orig = self._extract_resolved_info(resp.url, ts_clean, url)
        content_type = resp.headers.get("Content-Type", "application/octet-stream")

        # Detect if Wayback jumped past 2005 into the future!
        max_year = 2006 if is_asset else 2005
        resolved_year = int(resolved_ts[:4]) if len(resolved_ts) >= 4 and resolved_ts[:4].isdigit() else 2005

        if strict_2005 and (resp.status_code >= 400 or resolved_year > max_year):
            # Try pulling back via CDX to an actual capture <= max_year
            older = self.find_pre_2006_timestamp(url, ts_clean, f"{max_year}1231")
            if older:
                older_ts, older_orig = older
                try:
                    wb_older = f"https://web.archive.org/web/{older_ts}id_/{older_orig}"
                    resp2 = self._get(wb_older, timeout=14.0, allow_redirects=True)
                    if resp2.status_code < 400:
                        resolved_ts, final_orig = self._extract_resolved_info(resp2.url, older_ts, older_orig)
                        content_type = resp2.headers.get("Content-Type", content_type)
                        resp = resp2
                        resolved_year = int(resolved_ts[:4]) if resolved_ts[:4].isdigit() else 2005
                except Exception:
                    pass

            # Still in the future after CDX check -> this page did NOT exist in 2005!
            if not is_asset and resolved_year > 2005:
                return WaybackResponse(
                    ok=False,
                    status_code=404,
                    original_url=url,
                    final_original_url=final_orig,
                    resolved_ts="",
                    content_type="text/html",
                    body=b"",
                    error_reason="NOT_IN_2005",
                    post_2005_ts=resolved_ts,
                )

        # If Wayback returned a 404 HTML page for an asset, return 404 cleanly
        if resp.status_code >= 400:
            self.cache.put_snapshot(
                url, ts_clean, resolved_ts, resp.status_code, content_type, final_orig, b"", strict_2005, is_asset
            )
            return WaybackResponse(
                ok=False,
                status_code=resp.status_code,
                original_url=url,
                final_original_url=final_orig,
                resolved_ts=resolved_ts,
                content_type=content_type,
                body=b"",
                error_reason=f"Wayback returned HTTP {resp.status_code}",
            )

        body = resp.content
        self.cache.put_snapshot(
            url, ts_clean, resolved_ts, resp.status_code, content_type, final_orig, body, strict_2005, is_asset
        )
        return WaybackResponse(
            ok=True,
            status_code=resp.status_code,
            original_url=url,
            final_original_url=final_orig,
            resolved_ts=resolved_ts,
            content_type=content_type,
            body=body,
            from_cache=False,
        )

    def search_hosts(self, query: str, limit: int = 8) -> list[str]:
        """Discover real archived hosts on Wayback Machine matching a keyword."""
        q = query.strip().lower()
        if not q:
            return []
        cached = self.cache.get_kv("wb_hosts", q, max_age_sec=86400 * 7)
        if cached is not None:
            return cached[:limit]
        hosts: list[str] = []
        try:
            resp = self._get(
                "https://web.archive.org/__wb/search/host",
                params={"q": q},
                timeout=6.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                for item in data.get("hosts", []):
                    name = item.get("display_name", "").strip()
                    if name and "." in name:
                        hosts.append(name)
        except Exception:
            pass
        self.cache.put_kv("wb_hosts", q, hosts)
        return hosts[:limit]

    def check_2005_snapshot(self, domain_or_url: str, target_ts: str = "20050615") -> Optional[dict]:
        """Fast check via archive.org/wayback/available whether a URL existed in <=2005."""
        url = normalize_2005_url(domain_or_url)
        cache_key = f"{target_ts[:6]}|{url}"
        cached = self.cache.get_kv("wb_avail_2005", cache_key, max_age_sec=86400 * 7)
        if cached is not None:
            return cached if cached else None

        result: Optional[dict] = None
        try:
            resp = self._get(
                "https://archive.org/wayback/available",
                params={"url": url, "timestamp": target_ts[:8]},
                timeout=6.0,
            )
            if resp.status_code == 200:
                snap = resp.json().get("archived_snapshots", {}).get("closest", {})
                ts = str(snap.get("timestamp", ""))
                if snap.get("available") and len(ts) >= 4 and ts[:4].isdigit() and int(ts[:4]) <= 2005:
                    result = {
                        "url": normalize_2005_url(url),
                        "timestamp": ts,
                        "status": snap.get("status", "200"),
                    }
        except Exception:
            pass

        self.cache.put_kv("wb_avail_2005", cache_key, result or {})
        return result
