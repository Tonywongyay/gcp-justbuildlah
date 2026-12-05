"""Authentic 2005 Google Search Engine backed by Wayback Machine + 2005 Wikipedia."""

from __future__ import annotations

import html
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Optional
from urllib.parse import quote, urlparse

import requests
from requests.adapters import HTTPAdapter
from bs4 import BeautifulSoup

from .cache import RetroCache
from .directory_2005 import SITES_2005, SPONSORED_LINKS_2005
from .rewriter import json_escape, make_browse_url
from .wayback import WaybackClient, format_timestamp_human, normalize_2005_url

WIKI_API = "https://en.wikipedia.org/w/api.php"
WIKI_HEADERS = {"User-Agent": "Retro2005Browser/1.0 (https://localhost/retro-2005-browser; educational) python-requests"}


@dataclass
class SearchResult:
    url: str
    title: str
    snippet: str
    size_kb: int = 24
    ts: str = "20050615"
    score: float = 0.0
    source: str = "directory"
    pagerank: int = 5


def _clean_wikitext(raw: str) -> str:
    """Convert raw 2005 MediaWiki wikitext into clean plain text snippet."""
    if not raw:
        return ""
    s = raw
    # Strip HTML comments & templates iteratively
    s = re.sub(r"<!--.*?-->", " ", s, flags=re.S)
    for _ in range(4):
        s = re.sub(r"\{\{[^{}]*\}\}", " ", s)
    # Strip [[Image:...]] / [[File:...]] / [[Category:...]]
    s = re.sub(r"\[\[(?:Image|File|Category|Media):[^\]]*(?:\[\[[^\]]*\]\][^\]]*)*\]\]", " ", s, flags=re.I)
    # Convert [[Target|Label]] -> Label and [[Target]] -> Target
    s = re.sub(r"\[\[[^\]|]+\|([^\]]+)\]\]", r"\1", s)
    s = re.sub(r"\[\[([^\]]+)\]\]", r"\1", s)
    # External links [http://... Label] -> Label
    s = re.sub(r"\[https?://\S+\s+([^\]]+)\]", r"\1", s)
    s = re.sub(r"\[https?://\S+\]", "", s)
    # Strip wiki tables & tags & bold/italic quotes
    s = re.sub(r"\{\|.*?\|\}", " ", s, flags=re.S)
    s = re.sub(r"<[^>]+>", " ", s)
    s = s.replace("'''", "").replace("''", "")
    s = re.sub(r"==+[^=]+==+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:260]


def _parse_query(raw_q: str) -> tuple[str, list[str], list[str], list[str], Optional[str]]:
    """Parse query into (cleaned_text, terms, phrases, excludes, site_filter)."""
    site_filter: Optional[str] = None
    phrases = re.findall(r'"([^"]+)"', raw_q)
    q_no_phrases = re.sub(r'"[^"]+"', " ", raw_q)

    site_m = re.search(r"\bsite:([a-zA-Z0-9.-]+)", q_no_phrases, re.I)
    if site_m:
        site_filter = site_m.group(1).lower().lstrip("www.")
        q_no_phrases = q_no_phrases[: site_m.start()] + " " + q_no_phrases[site_m.end() :]

    excludes: list[str] = []
    terms: list[str] = []
    for tok in re.findall(r"-?[a-zA-Z0-9_.'+-]+", q_no_phrases):
        if tok.startswith("-") and len(tok) > 1:
            excludes.append(tok[1:].lower())
        else:
            t = tok.lower().strip(".'")
            if t:
                terms.append(t)

    cleaned = " ".join(phrases + terms).strip()
    return cleaned, terms, [p.lower() for p in phrases], excludes, site_filter


def _highlight_terms(text: str, terms: list[str], phrases: list[str]) -> str:
    """Escape text and bold matching query terms just like 2005 Google SERP."""
    escaped = html.escape(text)
    tokens = sorted(set([t for t in terms if len(t) >= 2] + phrases), key=len, reverse=True)
    if not tokens:
        return escaped
    pat = re.compile(r"\b(" + "|".join(re.escape(t) for t in tokens[:8]) + r")\b", re.I)
    return pat.sub(r"<b>\1</b>", escaped)


def _format_display_url(url: str) -> str:
    u = re.sub(r"^https?://", "", url, flags=re.I)
    if len(u) > 62:
        u = u[:59] + "..."
    return u


def estimate_pagerank(url: str) -> int:
    """Estimate a nostalgic 2005 Google Toolbar PageRank (0-10) for any URL."""
    norm = normalize_2005_url(url)
    host = (urlparse(norm).hostname or "").lower()
    if host in ("google.com", "www.google.com"):
        return 10
    for s_url, _, _, _, _, pr, _ in SITES_2005:
        s_host = (urlparse(s_url).hostname or "").lower()
        if host == s_host or host.lstrip("www.") == s_host.lstrip("www."):
            return pr
    if host.endswith(".gov") or host.endswith(".edu"):
        return 8
    if host.endswith(".org"):
        return 7
    if host.endswith(".com"):
        return 6
    return 5


class RetroSearchEngine:
    """2005-authentic search engine combining curated index, Wayback hosts, CDX, and 2005 Wikipedia."""

    def __init__(self, wayback: WaybackClient, cache: RetroCache):
        self.wayback = wayback
        self.cache = cache
        self._wiki_sem = threading.Semaphore(4)
        self._wiki_session = requests.Session()
        adapter = HTTPAdapter(pool_connections=8, pool_maxsize=8)
        self._wiki_session.mount("https://", adapter)
        self._wiki_session.headers.update(WIKI_HEADERS)
        self._known_dir_hosts = {
            (urlparse(u).hostname or "").lower().lstrip("www.") for u, *_ in SITES_2005
        }

    def _wiki_get(self, params: dict, timeout: float = 6.0) -> Optional[requests.Response]:
        for attempt in range(2):
            with self._wiki_sem:
                try:
                    r = self._wiki_session.get(WIKI_API, params=params, timeout=timeout)
                    if r.status_code == 429 and attempt == 0:
                        time.sleep(0.8)
                        continue
                    return r
                except Exception:
                    if attempt == 0:
                        time.sleep(0.3)
        return None

    # ---------- Source 1: Curated 2005 Web Index ----------
    def _search_directory(
        self,
        terms: list[str],
        phrases: list[str],
        excludes: list[str],
        site_filter: Optional[str],
    ) -> list[SearchResult]:
        out: list[SearchResult] = []
        full_q = " ".join(terms + phrases).strip()
        for url, title, snippet, cat, tags, pr, size_kb in SITES_2005:
            host = (urlparse(url).hostname or "").lower()
            if site_filter and site_filter not in host:
                continue
            blob = f"{title} {snippet} {cat} {tags} {host}".lower()
            if any(ex in blob for ex in excludes):
                continue
            if not terms and not phrases:
                if site_filter:
                    out.append(SearchResult(url, title, snippet, size_kb, "20050615", pr * 3.0, "directory", pr))
                continue

            score = 0.0
            if full_q and full_q in title.lower():
                score += 40.0
            if full_q and full_q.replace(" ", "") in host.replace("www.", ""):
                score += 48.0
            for ph in phrases:
                if ph in blob:
                    score += 24.0
                else:
                    score = -1.0
                    break
            if score < 0:
                continue

            matched_terms = 0
            for t in terms:
                if t in host:
                    score += 22.0
                    matched_terms += 1
                elif re.search(r"\b" + re.escape(t) + r"\b", title.lower()):
                    score += 18.0
                    matched_terms += 1
                elif re.search(r"\b" + re.escape(t) + r"\b", tags.lower()):
                    score += 11.0
                    matched_terms += 1
                elif t in blob:
                    score += 6.0
                    matched_terms += 1

            # Require strong match ratio for multi-word queries so irrelevant sites don't pollute results
            if terms:
                min_needed = 1 if len(terms) <= 2 else max(2, math.ceil(len(terms) * 0.6))
                if matched_terms < min_needed and not phrases:
                    continue
                if matched_terms == len(terms):
                    score += 12.0

            if score > 0:
                score += pr * 1.5
                out.append(SearchResult(url, title, snippet, size_kb, "20050615", score, "directory", pr))
        return out

    # ---------- Source 2: Live 2005-Locked Wikipedia Search ----------
    def _check_wiki_2005_article(self, title: str, iso_cutoff: str) -> Optional[SearchResult]:
        cache_key = f"{iso_cutoff[:10]}|{title}"
        cached = self.cache.get_kv("wiki_2005_rev", cache_key, max_age_sec=86400 * 14)
        if cached is not None:
            if not cached:
                return None
            return SearchResult(**cached)

        try:
            r = self._wiki_get(
                params={
                    "action": "query",
                    "titles": title,
                    "prop": "revisions",
                    "rvstart": iso_cutoff,
                    "rvlimit": 1,
                    "rvdir": "older",
                    "rvprop": "ids|timestamp|content",
                    "rvslots": "main",
                    "rvsection": 0,
                    "format": "json",
                    "formatversion": 2,
                },
                timeout=6.0,
            )
            if not r or r.status_code != 200:
                return None
            pages = r.json().get("query", {}).get("pages", [])
            if not pages:
                return None
            revs = pages[0].get("revisions") or []
            if not revs:
                # Did NOT exist in 2005!! Cache negative hit so anachronisms stay blocked!
                self.cache.put_kv("wiki_2005_rev", cache_key, {})
                return None

            rev = revs[0]
            ts_iso = rev.get("timestamp", "2005-06-15T00:00:00Z")
            ts_compact = re.sub(r"\D", "", ts_iso)[:14] or "20050615"
            wikitext = rev.get("slots", {}).get("main", {}).get("content", "")
            # Skip redirect stubs if possible
            if re.match(r"^\s*#REDIRECT", wikitext, re.I):
                m_redir = re.search(r"\[\[([^\]]+)\]\]", wikitext)
                snippet = f"Wikipedia 2005 article (redirects to {m_redir.group(1) if m_redir else title})."
            else:
                snippet = _clean_wikitext(wikitext)
            if not snippet:
                snippet = f"{title} — from Wikipedia, the free encyclopedia (2005 edition)."

            slug = quote(title.replace(" ", "_"), safe="/():,'-")
            url = f"http://en.wikipedia.org/wiki/{slug}"
            res = SearchResult(
                url=url,
                title=f"{title} - Wikipedia, the free encyclopedia",
                snippet=snippet,
                size_kb=max(12, len(wikitext) // 128 + 14),
                ts=ts_compact,
                score=26.0,
                source="wikipedia2005",
                pagerank=8,
            )
            self.cache.put_kv("wiki_2005_rev", cache_key, res.__dict__)
            return res
        except Exception:
            return None

    def _search_wikipedia_2005(self, cleaned_q: str, target_ts: str, site_filter: Optional[str]) -> list[SearchResult]:
        if not cleaned_q:
            return []
        if site_filter and "wikipedia.org" not in site_filter:
            return []
        # Format cutoff date from target_ts (e.g., 20050615 -> 2005-06-15T23:59:59Z)
        ts = re.sub(r"\D", "", target_ts or "20050615")
        if len(ts) < 8:
            ts = "20050615"
        iso_cutoff = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}T23:59:59Z"

        try:
            r = self._wiki_get(
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": cleaned_q,
                    "srlimit": 6,
                    "format": "json",
                },
                timeout=6.0,
            )
            if not r or r.status_code != 200:
                return []
            hits = r.json().get("query", {}).get("search", [])
            titles = [h["title"] for h in hits if h.get("title")]
        except Exception:
            return []

        if not titles:
            return []

        results: list[SearchResult] = []
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = {pool.submit(self._check_wiki_2005_article, t, iso_cutoff): idx for idx, t in enumerate(titles)}
            for fut in as_completed(futs):
                idx = futs[fut]
                try:
                    res = fut.result()
                    if res:
                        # Higher rank for earlier Wikipedia hits
                        res.score = 32.0 - idx * 3.0
                        if cleaned_q.lower() == res.title.split(" - ")[0].lower():
                            res.score += 16.0
                        results.append(res)
                except Exception:
                    pass
        return results

    # ---------- Source 3: Live Wayback Host Discovery + 2005 Verification ----------
    def _inspect_wayback_host(self, host: str, target_ts: str, peek_html: bool = True) -> Optional[SearchResult]:
        url = f"http://{host}/"
        avail = self.wayback.check_2005_snapshot(url, target_ts)
        if not avail:
            return None
        snap_ts = avail["timestamp"]
        # Check cached extracted metadata for this host
        meta = self.cache.get_kv("host_snippet_2005", host.lower(), max_age_sec=86400 * 14)
        if meta is None:
            title = host
            snippet = f"Archived 2005 webpage at {host} (captured {format_timestamp_human(snap_ts)})."
            size_kb = 18
            if peek_html:
                wb = self.wayback.fetch(url, snap_ts, strict_2005=True, is_asset=False)
                if wb.ok and wb.body and "html" in wb.content_type.lower():
                    try:
                        soup = BeautifulSoup(wb.body[:40000], "html.parser")
                        if soup.title and soup.title.string:
                            t = re.sub(r"\s+", " ", soup.title.string).strip()
                            if t and len(t) > 1:
                                title = t[:120]
                        md = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
                        if md and md.get("content"):
                            d = re.sub(r"\s+", " ", str(md.get("content"))).strip()
                            if len(d) > 15:
                                snippet = d[:240]
                        else:
                            body_el = soup.body or soup
                            chunks = []
                            for s in body_el.stripped_strings:
                                if len(s) > 18 and not s.startswith(("{", "/*", "function ", "var ")):
                                    chunks.append(s)
                                if sum(len(c) for c in chunks) > 220:
                                    break
                            if chunks:
                                snippet = re.sub(r"\s+", " ", " ".join(chunks))[:240]
                        size_kb = max(4, len(wb.body) // 1024)
                    except Exception:
                        pass
                meta = {"title": title, "snippet": snippet, "size_kb": size_kb}
                self.cache.put_kv("host_snippet_2005", host.lower(), meta)
            else:
                meta = {"title": title, "snippet": snippet, "size_kb": size_kb}

        return SearchResult(
            url=url,
            title=meta["title"],
            snippet=meta["snippet"],
            size_kb=meta["size_kb"],
            ts=snap_ts,
            score=28.0,
            source="wayback_host",
            pagerank=estimate_pagerank(url),
        )

    def _search_wayback_hosts(self, cleaned_q: str, terms: list[str], target_ts: str, site_filter: Optional[str]) -> list[SearchResult]:
        if not cleaned_q and not site_filter:
            return []
        candidate_hosts: list[str] = []

        if site_filter:
            # For site:domain.com queries, pull real archived 2005 subpages via CDX!
            return self._search_wayback_site_cdx(site_filter, terms, target_ts)

        # Build host search token (e.g. "star wars" -> "starwars", "ferrari" -> "ferrari")
        joined_compact = re.sub(r"[^a-z0-9]", "", cleaned_q.lower())
        host_queries = []
        if len(joined_compact) >= 3:
            host_queries.append(joined_compact)
        if terms and len(terms[0]) >= 3 and terms[0] != joined_compact:
            host_queries.append(terms[0])

        seen_h: set[str] = set()
        for hq in host_queries[:2]:
            for h in self.wayback.search_hosts(hq, limit=6):
                hl = h.lower()
                bare = hl.lstrip("www.")
                if hl not in seen_h and bare not in self._known_dir_hosts:
                    seen_h.add(hl)
                    candidate_hosts.append(h)

        # Also test direct .com / .org guess if query looks like a brand or topic not already in directory
        if 3 <= len(joined_compact) <= 22:
            for tld in (".com", ".org"):
                guess = f"www.{joined_compact}{tld}"
                bare = f"{joined_compact}{tld}"
                if guess not in seen_h and bare not in self._known_dir_hosts:
                    seen_h.add(guess)
                    candidate_hosts.insert(0, guess)

        # Keep top 4 candidates and only full-HTML peek the top 2 so search returns rapidly!
        candidate_hosts = candidate_hosts[:4]
        results: list[SearchResult] = []
        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = {
                pool.submit(self._inspect_wayback_host, h, target_ts, i < 2): i
                for i, h in enumerate(candidate_hosts)
            }
            for fut in as_completed(futs):
                idx = futs[fut]
                try:
                    res = fut.result()
                    if res:
                        res.score = 34.0 - idx * 2.5
                        if joined_compact and joined_compact in res.url.lower():
                            res.score += 10.0
                        results.append(res)
                except Exception:
                    pass
        return results

    def _search_wayback_site_cdx(self, domain: str, terms: list[str], target_ts: str) -> list[SearchResult]:
        """Support Google's classic `site:example.com` operator using Wayback CDX 2005 captures."""
        cache_key = f"site|{domain}|{' '.join(terms)}"
        cached = self.cache.get_kv("site_cdx", cache_key, max_age_sec=86400 * 3)
        if cached is not None:
            return [SearchResult(**x) for x in cached]

        results: list[SearchResult] = []
        try:
            resp = self.wayback._get(
                "https://web.archive.org/cdx/search/cdx",
                params={
                    "url": f"{domain}/*",
                    "from": "20050101",
                    "to": "20051231",
                    "output": "json",
                    "filter": ["statuscode:200", "mimetype:text/html"],
                    "collapse": "urlkey",
                    "limit": 30,
                },
                timeout=8.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, list) and len(data) > 1:
                    for row in data[1:]:
                        ts = str(row[1])
                        orig = normalize_2005_url(str(row[2]))
                        length = int(row[6]) if str(row[6]).isdigit() else 12000
                        low_orig = orig.lower()
                        if terms and not any(t in low_orig for t in terms):
                            continue
                        path_part = urlparse(orig).path.strip("/") or "Home Page"
                        nice_title = f"{domain} - {path_part}"
                        results.append(
                            SearchResult(
                                url=orig,
                                title=nice_title[:100],
                                snippet=f"Archived 2005 page on {domain} (Wayback snapshot from {format_timestamp_human(ts)}).",
                                size_kb=max(2, length // 1024),
                                ts=ts,
                                score=24.0,
                                source="cdx_site",
                                pagerank=estimate_pagerank(orig),
                            )
                        )
                        if len(results) >= 12:
                            break
        except Exception:
            pass
        self.cache.put_kv("site_cdx", cache_key, [r.__dict__ for r in results])
        return results

    # ---------- Unified Web Search ----------
    def search_web(self, raw_q: str, target_ts: str = "20050615") -> tuple[list[SearchResult], float]:
        t0 = time.time()
        cleaned, terms, phrases, excludes, site_filter = _parse_query(raw_q)
        if not cleaned and not site_filter:
            return [], 0.01

        all_results: list[SearchResult] = []
        # Run all 4 sources concurrently!
        with ThreadPoolExecutor(max_workers=4) as pool:
            fut_dir = pool.submit(self._search_directory, terms, phrases, excludes, site_filter)
            fut_crawled = pool.submit(self.cache.search_crawled_index, terms, site_filter, 8)
            fut_wiki = pool.submit(self._search_wikipedia_2005, cleaned, target_ts, site_filter)
            fut_wb = pool.submit(self._search_wayback_hosts, cleaned, terms, target_ts, site_filter)

            try:
                all_results.extend(fut_dir.result())
            except Exception:
                pass
            try:
                for row in fut_crawled.result():
                    all_results.append(
                        SearchResult(
                            url=row["url"],
                            title=row["title"],
                            snippet=row["snippet"],
                            size_kb=row["size_kb"],
                            ts=row["resolved_ts"] or target_ts,
                            score=25.0,
                            source="crawled",
                            pagerank=estimate_pagerank(row["url"]),
                        )
                    )
            except Exception:
                pass
            try:
                all_results.extend(fut_wiki.result())
            except Exception:
                pass
            try:
                all_results.extend(fut_wb.result())
            except Exception:
                pass

        # Deduplicate by normalized URL (keeping highest score & richest snippet)
        by_key: dict[str, SearchResult] = {}
        for r in all_results:
            if any(ex in (r.title + " " + r.snippet + " " + r.url).lower() for ex in excludes):
                continue
            p = urlparse(normalize_2005_url(r.url))
            key = (p.hostname or "").lower().lstrip("www.") + (p.path.rstrip("/") or "/")
            existing = by_key.get(key)
            if existing is None:
                by_key[key] = r
            else:
                # Prefer directory/crawled rich descriptions while preserving max score
                if r.score > existing.score:
                    if existing.source == "directory" and r.source == "wayback_host":
                        existing.score = max(existing.score, r.score) + 4.0
                    else:
                        by_key[key] = r
                else:
                    existing.score += 3.0

        ranked = sorted(by_key.values(), key=lambda x: (-x.score, -x.pagerank, x.title))
        elapsed = max(0.04, round(time.time() - t0, 2))
        return ranked, elapsed

    # ---------- 2005 Google Images Search ----------
    def search_images(self, raw_q: str, target_ts: str = "20050615") -> tuple[list[dict], float]:
        t0 = time.time()
        cleaned, _, _, _, _ = _parse_query(raw_q)
        if not cleaned:
            return [], 0.01

        ts = re.sub(r"\D", "", target_ts or "20050615")
        if len(ts) < 8:
            ts = "20050615"
        iso_cutoff = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}T23:59:59Z"

        # Find Wikipedia articles matching query, filter to ones existing in 2005, then collect their images
        cache_key = f"{ts[:6]}|{cleaned.lower()}"
        cached_imgs = self.cache.get_kv("google_images_2005", cache_key, max_age_sec=86400 * 7)
        if cached_imgs is not None:
            return cached_imgs, max(0.02, round(time.time() - t0, 2))

        images: list[dict] = []
        try:
            r = self._wiki_get(
                params={
                    "action": "query",
                    "generator": "search",
                    "gsrsearch": cleaned,
                    "gsrlimit": 12,
                    "prop": "pageimages|info",
                    "piprop": "thumbnail|name|original",
                    "pithumbsize": 160,
                    "pilimit": 12,
                    "format": "json",
                    "formatversion": 2,
                },
                timeout=7.0,
            )
            if r and r.status_code == 200:
                pages = r.json().get("query", {}).get("pages", [])
                # Verify in parallel which articles existed in 2005!
                with ThreadPoolExecutor(max_workers=4) as pool:
                    checks = {
                        pool.submit(self._check_wiki_2005_article, p["title"], iso_cutoff): p
                        for p in pages
                        if p.get("thumbnail") and p.get("title")
                    }
                    for fut in as_completed(checks):
                        p = checks[fut]
                        try:
                            rev2005 = fut.result()
                            if not rev2005:
                                continue
                            th = p["thumbnail"]
                            orig = p.get("original") or {}
                            img_url = th["source"]
                            full_url = orig.get("source") or img_url
                            w = orig.get("width") or (th.get("width", 140) * 4)
                            h = orig.get("height") or (th.get("height", 110) * 4)
                            orig_file = p.get("pageimage", f"{p['title']}.jpg")
                            images.append(
                                {
                                    "thumb": img_url,
                                    "full": full_url,
                                    "filename": orig_file[:28],
                                    "title": p["title"],
                                    "width": w,
                                    "height": h,
                                    "size_kb": max(14, (int(w) * int(h)) // 6000),
                                    "page_url": rev2005.url,
                                    "domain": "en.wikipedia.org",
                                }
                            )
                        except Exception:
                            pass
        except Exception:
            pass
        if images:
            self.cache.put_kv("google_images_2005", cache_key, images[:16])
        return images[:16], max(0.05, round(time.time() - t0, 2))

    # ---------- 2005 Wikipedia Full Revision Fallback ----------
    def fetch_wikipedia_2005_html(self, wiki_url: str, target_ts: str) -> Optional[tuple[str, str, str]]:
        """If Wayback lacks a specific en.wikipedia.org article, fetch its authentic 2005 revision."""
        p = urlparse(wiki_url)
        if (p.hostname or "").lower() != "en.wikipedia.org" or not p.path.startswith("/wiki/"):
            return None
        from urllib.parse import unquote
        title = unquote(p.path[len("/wiki/"):]).replace("_", " ").strip()
        if not title:
            return None
        ts = re.sub(r"\D", "", target_ts or "20050615")
        if len(ts) < 8:
            ts = "20050615"
        iso_cutoff = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}T23:59:59Z"
        try:
            r = self._wiki_get(
                params={
                    "action": "query",
                    "titles": title,
                    "prop": "revisions",
                    "rvstart": iso_cutoff,
                    "rvlimit": 1,
                    "rvdir": "older",
                    "rvprop": "ids|timestamp",
                    "format": "json",
                    "formatversion": 2,
                },
                timeout=7.0,
            )
            if not r or r.status_code != 200:
                return None
            pages = r.json().get("query", {}).get("pages", [])
            if not pages or not pages[0].get("revisions"):
                return None
            rev = pages[0]["revisions"][0]
            revid = rev["revid"]
            rev_ts = rev["timestamp"]
            canon_title = pages[0].get("title", title)

            r2 = self._wiki_get(
                params={
                    "action": "parse",
                    "oldid": revid,
                    "prop": "text",
                    "format": "json",
                    "formatversion": 2,
                },
                timeout=10.0,
            )
            if not r2 or r2.status_code != 200:
                return None
            html_body = r2.json().get("parse", {}).get("text", "")
            if html_body:
                return canon_title, rev_ts, html_body
        except Exception:
            pass
        return None


# =============================================================================
# PIXEL-AUTHENTIC JUNE 2005 GOOGLE HTML RENDERERS
# =============================================================================

def _google_meta_bridge(url: str, title: str, ts: str, strict: bool) -> str:
    meta_js = (
        f"window.__RETRO_2005__ = {{"
        f"url: {json_escape(url)}, ts: {json_escape(ts)}, requestedTs: {json_escape(ts)}, "
        f"dateLabel: {json_escape(format_timestamp_human(ts))}, "
        f"strict: {'true' if strict else 'false'}, subframe: false, "
        f"title: {json_escape(title)}, sizeKb: 4, isGoogle: true}};"
    )
    return f'<script>{meta_js}</script><script src="/static/bridge.js"></script>'


def _tab_bar_html(active: str, ts: str, strict: bool, q: str = "") -> str:
    st = "1" if strict else "0"
    eq = quote(q)
    tabs = [
        ("web", "Web", f"/google/search?q={eq}&ts={ts}&strict={st}" if q else f"/google?ts={ts}&strict={st}"),
        ("images", "Images", f"/google/images?q={eq}&ts={ts}&strict={st}"),
        ("groups", "Groups", make_browse_url("http://groups-beta.google.com/", ts, strict)),
        ("news", "News", make_browse_url("http://news.google.com/", ts, strict)),
        ("froogle", "Froogle", f"/google/froogle?q={eq}&ts={ts}&strict={st}"),
        ("local", "Local", make_browse_url("http://www.mapquest.com/", ts, strict)),
    ]
    parts = []
    for key, label, href in tabs:
        if key == active:
            parts.append(f"<b>{label}</b>")
        else:
            parts.append(f'<a class="q" href="{href}">{label}</a>')
    parts.append(f'<b><a class="q" href="/google/directory?ts={ts}&strict={st}">more&nbsp;&raquo;</a></b>')
    return "&nbsp;&nbsp;&nbsp;&nbsp;".join(parts)


def render_google_home(ts: str = "20050615", strict: bool = True) -> str:
    st = "1" if strict else "0"
    bridge = _google_meta_bridge("http://www.google.com/", "Google", ts, strict)
    tabs = _tab_bar_html("web", ts, strict)
    return f"""<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<html>
<head>
<meta http-equiv="content-type" content="text/html; charset=UTF-8">
<title>Google</title>
{bridge}
<style>
  body, td, a, p, .h {{ font-family: arial, sans-serif; }}
  .h {{ font-size: 20px; }}
  .q {{ color: #0000cc; }}
  body {{ background: #ffffff; color: #000000; margin-top: 18px; }}
  a:link {{ color: #0000cc; }}
  a:visited {{ color: #551a8b; }}
  a:active {{ color: #ff0000; }}
  input[type=submit] {{ font-family: arial, sans-serif; font-size: 13px; padding: 2px 8px; margin: 4px 2px; }}
  input[type=text] {{ font-family: arial, sans-serif; font-size: 14px; padding: 2px 3px; }}
</style>
<script>
  function sf() {{ if (document.f && document.f.q) document.f.q.focus(); }}
</script>
</head>
<body bgcolor="#ffffff" text="#000000" link="#0000cc" vlink="#551a8b" alink="#ff0000" onload="sf()">
<center>
  <br>
  <img src="/static/google_logo_2005.gif" width="276" height="110" alt="Google" border="0"><br><br>
  <form action="/google/search" name="f" method="get">
    <input type="hidden" name="ts" value="{html.escape(ts)}">
    <input type="hidden" name="strict" value="{st}">
    <table border="0" cellspacing="0" cellpadding="4">
      <tr><td nowrap><font size="-1">{tabs}</font></td></tr>
    </table>
    <table cellspacing="0" cellpadding="0" border="0">
      <tr>
        <td width="25%">&nbsp;</td>
        <td align="center">
          <input maxlength="256" size="55" name="q" type="text" value="" autocomplete="off"><br>
          <input type="submit" value="Google Search" name="btnG">
          <input type="submit" value="I'm Feeling Lucky" name="btnI">
        </td>
        <td valign="top" nowrap width="25%">
          <font size="-2">
            &nbsp;&nbsp;<a href="/google/advanced?ts={ts}&strict={st}">Advanced Search</a><br>
            &nbsp;&nbsp;<a href="/google/preferences?ts={ts}&strict={st}">Preferences</a><br>
            &nbsp;&nbsp;<a href="/google/directory?ts={ts}&strict={st}">Web Directory</a>
          </font>
        </td>
      </tr>
    </table>
  </form>
  <br><br>
  <font size="-1">
    <a href="{make_browse_url('http://www.google.com/ads/', ts, strict)}">Advertising&nbsp;Programs</a> -
    <a href="/google/directory?ts={ts}&strict={st}">2005&nbsp;Web&nbsp;Directory</a> -
    <a href="{make_browse_url('http://www.google.com/intl/en/about.html', ts, strict)}">About&nbsp;Google</a>
  </font>
  <p><font size="-2">&copy;2005 Google - Searching 8,058,044,651 web pages</font></p>
</center>
</body>
</html>"""


def render_google_serp(
    raw_q: str,
    results: list[SearchResult],
    elapsed: float,
    start: int = 0,
    per_page: int = 10,
    ts: str = "20050615",
    strict: bool = True,
) -> str:
    st = "1" if strict else "0"
    cleaned, terms, phrases, _, _ = _parse_query(raw_q)
    esc_q = html.escape(raw_q)
    display_url = f"http://www.google.com/search?hl=en&q={quote(raw_q)}"
    bridge = _google_meta_bridge(display_url, f"{raw_q} - Google Search", ts, strict)
    tabs = _tab_bar_html("web", ts, strict, raw_q)

    total = len(results)
    page_slice = results[start : start + per_page]
    end_idx = min(start + len(page_slice), total)

    # Era-authentic simulated total count estimate when results exist
    if total == 0:
        stats_text = f"Your search - <b>{esc_q}</b> - did not match any 2005 documents."
    else:
        approx_total = total * 14250 if total >= 5 else total * 840
        stats_text = (
            f"Results <b>{start + 1}</b> - <b>{end_idx}</b> of about "
            f"<b>{approx_total:,}</b> for <b>{esc_q}</b>. (<b>{elapsed:.2f}</b> seconds)"
        )

    # Pick up to 3 relevant 2005 Sponsored Links
    q_low = raw_q.lower()
    ads = []
    for ad_title, ad_desc, ad_disp, ad_url, kws in SPONSORED_LINKS_2005:
        if any(k in q_low for k in kws):
            ads.append((ad_title, ad_desc, ad_disp, ad_url))
    if not ads and total > 0:
        ads = [(a[0], a[1], a[2], a[3]) for a in SPONSORED_LINKS_2005[:2]]
    ads = ads[:3]

    ads_html = ""
    if ads:
        ad_rows = []
        for ad_title, ad_desc, ad_disp, ad_url in ads:
            href = make_browse_url(ad_url, ts, strict)
            ad_rows.append(
                f"""<div style="margin-bottom:12px;font-size:12px;line-height:1.35;">
                  <a href="{href}" data-retro-url="{html.escape(ad_url)}" style="color:#0000cc;font-size:13px;">{html.escape(ad_title)}</a><br>
                  <span style="color:#000;">{html.escape(ad_desc)}</span><br>
                  <span style="color:#008000;font-size:11px;">{html.escape(ad_disp)}</span>
                </div>"""
            )
        ads_html = f"""<td width="220" valign="top" style="border-left:1px solid #c9d7f1;padding-left:12px;">
          <div style="font-size:11px;color:#6f6f6f;text-align:right;margin-bottom:8px;">Sponsored Links</div>
          {''.join(ad_rows)}
        </td>"""

    # Build result entries
    items_html = []
    if not page_slice:
        items_html.append(
            f"""<div style="margin:18px 0;font-size:13px;line-height:1.6;">
              <p>Your search - <b>{esc_q}</b> - did not match any documents archived in 2005.</p>
              <p>Suggestions:</p>
              <ul>
                <li>Make sure all words are spelled correctly.</li>
                <li>Remember: it is <b>{html.escape(format_timestamp_human(ts))}</b> — modern sites or topics invented after 2005 do not exist yet!</li>
                <li>Try different or more general 2005 keywords (e.g., <i>iPod</i>, <i>Halo 2</i>, <i>Star Wars Episode III</i>, <i>Firefox</i>, <i>MySpace</i>, <i>World of Warcraft</i>).</li>
                <li>Or browse the <a href="/google/directory?ts={ts}&strict={st}">2005 Google Web Directory</a>.</li>
              </ul>
            </div>"""
        )
    else:
        for r in page_slice:
            browse_href = make_browse_url(r.url, r.ts or ts, strict)
            cached_href = f"/google/cached?url={quote(r.url, safe='')}&ts={ts}&strict={st}"
            host = (urlparse(r.url).hostname or "").lstrip("www.")
            sim_href = f"/google/search?q={quote('site:' + host)}&ts={ts}&strict={st}"
            title_hl = _highlight_terms(r.title, terms, phrases)
            snip_hl = _highlight_terms(r.snippet, terms, phrases)
            disp = html.escape(_format_display_url(r.url))
            date_tag = format_timestamp_human(r.ts) if r.ts else "2005"
            items_html.append(
                f"""<p class="g">
                  <a class="l" href="{browse_href}" data-retro-url="{html.escape(r.url)}">{title_hl}</a><br>
                  <font size="-1">{snip_hl}<br>
                  <span class="a">{disp} - {r.size_kb}k - {html.escape(date_tag)} - </span>
                  <a class="fl" href="{cached_href}">Cached</a> -
                  <a class="fl" href="{sim_href}">Similar pages</a></font>
                </p>"""
            )

    # Authentic 2005 G o o o o g l e pagination
    total_pages = max(1, math.ceil(total / per_page))
    cur_page = (start // per_page) + 1
    nav_html = ""
    if total_pages > 1:
        cells = []
        if cur_page > 1:
            prev_start = (cur_page - 2) * per_page
            prev_url = f"/google/search?q={quote(raw_q)}&start={prev_start}&ts={ts}&strict={st}"
            cells.append(
                f'<td valign="bottom" nowrap><a href="{prev_url}"><img src="/static/nav_previous.gif" border="0" alt="Previous"><br><span class="b">Previous</span></a></td>'
            )
        else:
            cells.append('<td valign="bottom"><img src="/static/nav_first.gif" border="0" alt="G"></td>')

        for pno in range(1, min(total_pages, 10) + 1):
            p_start = (pno - 1) * per_page
            if pno == cur_page:
                cells.append(
                    f'<td valign="bottom" align="center"><img src="/static/nav_current.gif" border="0" alt="o"><br><span class="i">{pno}</span></td>'
                )
            else:
                p_url = f"/google/search?q={quote(raw_q)}&start={p_start}&ts={ts}&strict={st}"
                cells.append(
                    f'<td valign="bottom" align="center"><a href="{p_url}"><img src="/static/nav_page.gif" border="0" alt="o"><br>{pno}</a></td>'
                )

        if cur_page < total_pages:
            next_start = cur_page * per_page
            next_url = f"/google/search?q={quote(raw_q)}&start={next_start}&ts={ts}&strict={st}"
            cells.append(
                f'<td valign="bottom" nowrap><a href="{next_url}"><img src="/static/nav_next.gif" border="0" alt="Next"><br><span class="b">Next</span></a></td>'
            )
        else:
            cells.append('<td valign="bottom"><img src="/static/nav_next.gif" border="0" alt="gle"></td>')

        nav_html = f"""<br><center>
          <table border="0" cellpadding="0" cellspacing="0" align="center" style="font-size:12px;">
            <tr valign="top" align="center">
              <td valign="bottom" nowrap><font size="-1">Result&nbsp;Page:&nbsp;</font></td>
              {''.join(cells)}
            </tr>
          </table>
        </center>"""

    return f"""<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<html>
<head>
<meta http-equiv="content-type" content="text/html; charset=UTF-8">
<title>{esc_q} - Google Search</title>
{bridge}
<style>
  body, td, div, .p, a {{ font-family: arial, sans-serif; }}
  body {{ background: #ffffff; color: #000000; margin: 6px 10px 24px 10px; }}
  .q {{ color: #0000cc; }}
  .g {{ margin: 0 0 15px 0; max-width: 600px; line-height: 1.35; }}
  a.l {{ font-size: 16px; color: #0000cc; text-decoration: underline; }}
  a.l:visited {{ color: #551a8b; }}
  .a {{ color: #008000; }}
  a.fl:link, a.fl:visited {{ color: #7777cc; }}
  .i {{ color: #a90a08; font-weight: bold; }}
  .b {{ font-weight: bold; }}
  .bar {{ background: #e5ecf9; border-top: 1px solid #3366cc; padding: 3px 8px; margin: 8px 0 14px 0; font-size: 13px; }}
  .botbar {{ background: #e5ecf9; border-top: 1px solid #3366cc; border-bottom: 1px solid #3366cc; padding: 10px; margin-top: 22px; text-align: center; }}
  input[type=submit] {{ font-family: arial, sans-serif; font-size: 13px; padding: 2px 8px; }}
  input[type=text] {{ font-family: arial, sans-serif; font-size: 14px; padding: 2px 3px; }}
</style>
</head>
<body bgcolor="#ffffff" text="#000000" link="#0000cc" vlink="#551a8b" alink="#ff0000">
<form name="gs" method="get" action="/google/search">
  <input type="hidden" name="ts" value="{html.escape(ts)}">
  <input type="hidden" name="strict" value="{st}">
  <table border="0" cellpadding="0" cellspacing="0">
    <tr>
      <td valign="middle" style="padding-right:12px;">
        <a href="/google?ts={ts}&strict={st}"><img src="/static/google_logo_sm_2005.gif" width="150" height="55" border="0" alt="Go to Google Home"></a>
      </td>
      <td valign="middle">
        <div style="font-size:12px;margin-bottom:5px;">{tabs}</div>
        <input type="text" name="q" size="42" maxlength="2048" value="{esc_q}">
        <input type="submit" name="btnG" value="Google Search">
        <font size="-2">
          &nbsp;<a href="/google/advanced?ts={ts}&strict={st}">Advanced Search</a>
          &nbsp;<a href="/google/preferences?ts={ts}&strict={st}">Preferences</a>
        </font>
      </td>
    </tr>
  </table>
</form>

<table width="100%" border="0" cellpadding="0" cellspacing="0" class="bar">
  <tr>
    <td nowrap><b>Web</b></td>
    <td align="right" nowrap><font size="-1">{stats_text}</font></td>
  </tr>
</table>

<table width="100%" border="0" cellpadding="0" cellspacing="0">
  <tr>
    <td valign="top" style="padding-right:18px;">
      {''.join(items_html)}
    </td>
    {ads_html}
  </tr>
</table>

{nav_html}

<div class="botbar">
  <form method="get" action="/google/search" style="margin:0;">
    <input type="hidden" name="ts" value="{html.escape(ts)}">
    <input type="hidden" name="strict" value="{st}">
    <input type="text" name="q" size="42" maxlength="2048" value="{esc_q}">
    <input type="submit" value="Search">
  </form>
  <div style="margin-top:8px;font-size:11px;color:#555;">
    <a href="/google?ts={ts}&strict={st}">Google Home</a> -
    <a href="/google/directory?ts={ts}&strict={st}">2005 Web Directory</a> -
    &copy;2005 Google
  </div>
</div>
</body>
</html>"""


def render_google_images_page(
    raw_q: str,
    images: list[dict],
    elapsed: float,
    ts: str = "20050615",
    strict: bool = True,
) -> str:
    st = "1" if strict else "0"
    esc_q = html.escape(raw_q)
    tabs = _tab_bar_html("images", ts, strict, raw_q)

    if not raw_q.strip():
        bridge = _google_meta_bridge("http://images.google.com/", "Google Image Search", ts, strict)
        return f"""<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<html><head><meta charset="utf-8"><title>Google Image Search</title>{bridge}
<style>body,td,a,p{{font-family:arial,sans-serif;}} a:link{{color:#0000cc;}} a:visited{{color:#551a8b;}} .q{{color:#0000cc;}}</style>
</head><body bgcolor="#ffffff" text="#000000" style="margin-top:24px;">
<center>
  <div style="position:relative;display:inline-block;">
    <img src="/static/google_logo_2005.gif" width="276" height="110" alt="Google">
    <div style="position:absolute;right:8px;bottom:8px;font-size:16px;font-weight:bold;color:#666;">Images</div>
  </div><br><br>
  <form action="/google/images" method="get">
    <input type="hidden" name="ts" value="{html.escape(ts)}">
    <input type="hidden" name="strict" value="{st}">
    <table border="0" cellpadding="4"><tr><td nowrap><font size="-1">{tabs}</font></td></tr></table>
    <input type="text" name="q" size="55" style="font-size:14px;padding:2px 3px;"><br><br>
    <input type="submit" value="Google Search" style="font-size:13px;padding:2px 10px;">
  </form>
  <br><br>
  <font size="-2">The most comprehensive image search on the web.<br><br>&copy;2005 Google - Searching 1,187,630,000 images</font>
</center></body></html>"""

    bridge = _google_meta_bridge(
        f"http://images.google.com/images?q={quote(raw_q)}",
        f"{raw_q} - Google Image Search",
        ts,
        strict,
    )
    rows_html = []
    for i in range(0, len(images), 4):
        chunk = images[i : i + 4]
        cells = []
        for img in chunk:
            view_href = (
                f"/google/imgres?img={quote(img['full'], safe='')}"
                f"&page={quote(img['page_url'], safe='')}"
                f"&title={quote(img['title'], safe='')}"
                f"&ts={ts}&strict={st}"
            )
            cells.append(
                f"""<td width="25%" align="center" valign="bottom" style="padding:10px 8px;">
                  <a href="{view_href}">
                    <img src="{html.escape(img['thumb'])}" style="max-width:150px;max-height:120px;border:1px solid #0000cc;padding:1px;" alt="{html.escape(img['title'])}">
                  </a><br>
                  <font size="-1">
                    <b>{html.escape(img['filename'])}</b><br>
                    {img['width']} x {img['height']} - {img['size_kb']}k - jpg<br>
                    <font color="#008000">{html.escape(img['domain'])}</font>
                  </font>
                </td>"""
            )
        rows_html.append(f"<tr>{''.join(cells)}</tr>")

    grid = (
        f'<table width="100%" border="0" cellspacing="0" cellpadding="2">{"".join(rows_html)}</table>'
        if rows_html
        else f'<p style="margin:20px;font-size:13px;">Your image search - <b>{esc_q}</b> - did not match any 2005 archived images.</p>'
    )

    return f"""<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<html><head><meta charset="utf-8"><title>{esc_q} - Google Image Search</title>{bridge}
<style>
  body,td,a,p{{font-family:arial,sans-serif;}}
  body{{background:#fff;margin:6px 10px;}}
  .q{{color:#0000cc;}}
  .bar{{background:#e5ecf9;border-top:1px solid #3366cc;padding:3px 8px;margin:8px 0 14px 0;font-size:13px;}}
</style>
</head><body>
<form method="get" action="/google/images">
  <input type="hidden" name="ts" value="{html.escape(ts)}">
  <input type="hidden" name="strict" value="{st}">
  <table border="0" cellpadding="0" cellspacing="0"><tr>
    <td style="padding-right:12px;"><a href="/google?ts={ts}&strict={st}"><img src="/static/google_logo_sm_2005.gif" width="150" height="55" border="0" alt="Google"></a></td>
    <td>
      <div style="font-size:12px;margin-bottom:5px;">{tabs}</div>
      <input type="text" name="q" size="42" value="{esc_q}" style="font-size:14px;">
      <input type="submit" value="Search Images" style="font-size:13px;">
    </td>
  </tr></table>
</form>
<table width="100%" class="bar"><tr>
  <td><b>Images</b></td>
  <td align="right"><font size="-1">Results <b>1</b> - <b>{len(images)}</b> for <b>{esc_q}</b>. (<b>{elapsed:.2f}</b> seconds)</font></td>
</tr></table>
{grid}
</body></html>"""


def render_google_imgres(img_url: str, page_url: str, title: str, ts: str, strict: bool) -> str:
    """Authentic 2005 Google Images split-frame viewer."""
    browse_href = make_browse_url(page_url, ts, strict)
    bridge = _google_meta_bridge(page_url, f"Google Image Result for {title}", ts, strict)
    return f"""<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<html><head><meta charset="utf-8"><title>Google Image Result for {html.escape(title)}</title>{bridge}
<style>
  html,body{{margin:0;padding:0;height:100%;font-family:arial,sans-serif;overflow:hidden;}}
  .top{{height:96px;background:#e5ecf9;border-bottom:2px solid #3366cc;display:flex;align-items:center;padding:0 12px;gap:14px;box-sizing:border-box;font-size:12px;}}
  .top a{{color:#0000cc;}}
  iframe{{width:100%;height:calc(100% - 96px);border:0;}}
</style>
</head><body>
<div class="top">
  <a href="/google?ts={ts}&strict={'1' if strict else '0'}"><img src="/static/google_logo_sm_2005.gif" width="110" height="40" border="0" alt="Google"></a>
  <a href="{html.escape(img_url)}" target="_blank"><img src="{html.escape(img_url)}" style="max-height:76px;max-width:110px;border:1px solid #0000cc;" alt=""></a>
  <div>
    <b>{html.escape(title)}</b><br>
    <a href="{html.escape(img_url)}" target="_blank">See full-size image</a> &nbsp;|&nbsp;
    <a href="{browse_href}">Remove Frame</a><br>
    <span style="color:#008000;">{html.escape(page_url)}</span>
  </div>
</div>
<iframe src="{browse_href}"></iframe>
</body></html>"""


def render_google_directory(ts: str = "20050615", strict: bool = True) -> str:
    """Authentic 2005 Google Web Directory (DMOZ-style 2-column category index)."""
    st = "1" if strict else "0"
    bridge = _google_meta_bridge("http://directory.google.com/", "Google Directory - 2005 Web", ts, strict)
    by_cat: dict[str, list[tuple]] = {}
    for item in SITES_2005:
        by_cat.setdefault(item[3], []).append(item)

    cats = list(by_cat.items())
    left_cats = cats[0::2]
    right_cats = cats[1::2]

    def render_col(col_cats: list[tuple[str, list[tuple]]]) -> str:
        blocks = []
        for cat_name, items in col_cats:
            links = []
            for url, title, snippet, _, _, pr, _ in items:
                href = make_browse_url(url, ts, strict)
                pr_bar = f'<span title="PageRank {pr}/10" style="display:inline-block;width:28px;height:6px;background:#ddd;border:1px solid #999;vertical-align:middle;margin-right:4px;"><span style="display:block;height:100%;width:{pr*10}%;background:#339933;"></span></span>'
                links.append(
                    f'<li style="margin-bottom:5px;">{pr_bar}<a href="{href}" data-retro-url="{html.escape(url)}"><b>{html.escape(title)}</b></a> '
                    f'<span style="color:#444;font-size:11px;">- {html.escape(snippet[:92])}</span></li>'
                )
            blocks.append(
                f"""<div style="margin-bottom:16px;">
                  <div style="background:#e5ecf9;border-top:1px solid #3366cc;padding:3px 8px;font-weight:bold;font-size:13px;color:#0000cc;">
                    {html.escape(cat_name)} <span style="font-weight:normal;color:#555;font-size:11px;">({len(items)})</span>
                  </div>
                  <ul style="list-style:none;margin:6px 0 0 4px;padding:0;font-size:12px;line-height:1.4;">{''.join(links)}</ul>
                </div>"""
            )
        return "".join(blocks)

    return f"""<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<html><head><meta charset="utf-8"><title>Google Directory - 2005 Web</title>{bridge}
<style>
  body,td,a,p{{font-family:arial,sans-serif;}}
  body{{background:#fff;margin:8px 16px;}}
  a:link{{color:#0000cc;}} a:visited{{color:#551a8b;}}
</style>
</head><body>
<table width="100%" border="0" cellpadding="0" cellspacing="0" style="margin-bottom:10px;">
  <tr>
    <td width="165"><a href="/google?ts={ts}&strict={st}"><img src="/static/google_logo_sm_2005.gif" width="150" height="55" border="0" alt="Google"></a></td>
    <td>
      <b style="font-size:18px;color:#006600;">Google Directory</b> <span style="font-size:12px;color:#555;">— The 2005 Web organized by topic (every link opens its real 2005 Wayback snapshot!)</span>
      <form action="/google/search" method="get" style="margin:6px 0 0 0;">
        <input type="hidden" name="ts" value="{html.escape(ts)}">
        <input type="hidden" name="strict" value="{st}">
        <input type="text" name="q" size="42" placeholder="Search 2005 web...">
        <input type="submit" value="Google Search">
      </form>
    </td>
  </tr>
</table>
<div style="background:#336600;color:#fff;padding:4px 10px;font-size:12px;font-weight:bold;margin-bottom:14px;">
  Top &gt; 2005 World Wide Web Directory ({len(SITES_2005)} verified 2005 websites)
</div>
<table width="100%" border="0" cellpadding="0" cellspacing="0">
  <tr>
    <td width="50%" valign="top" style="padding-right:16px;">{render_col(left_cats)}</td>
    <td width="50%" valign="top" style="padding-left:8px;">{render_col(right_cats)}</td>
  </tr>
</table>
<center style="margin-top:16px;font-size:11px;color:#555;">
  <a href="/google?ts={ts}&strict={st}">Google Home</a> - Powered by Open Directory &amp; Internet Archive Wayback Machine (2005)
</center>
</body></html>"""


def render_google_advanced(ts: str = "20050615", strict: bool = True) -> str:
    st = "1" if strict else "0"
    bridge = _google_meta_bridge("http://www.google.com/advanced_search", "Google Advanced Search", ts, strict)
    return f"""<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<html><head><meta charset="utf-8"><title>Google Advanced Search</title>{bridge}
<style>
  body,td,a,p{{font-family:arial,sans-serif;font-size:13px;}}
  body{{background:#fff;margin:8px 16px;}}
  .hdr{{background:#3366cc;color:#fff;padding:4px 10px;font-weight:bold;}}
  .box{{background:#e5ecf9;border:1px solid #3366cc;padding:12px;}}
</style>
</head><body>
<table border="0" cellpadding="4"><tr>
  <td><a href="/google?ts={ts}&strict={st}"><img src="/static/google_logo_sm_2005.gif" width="150" height="55" border="0" alt="Google"></a></td>
  <td valign="middle"><b style="font-size:17px;">Advanced Search</b></td>
</tr></table>
<form action="/google/search" method="get" onsubmit="return buildAdv(this)">
  <input type="hidden" name="ts" value="{html.escape(ts)}">
  <input type="hidden" name="strict" value="{st}">
  <input type="hidden" name="q" id="adv_q" value="">
  <div class="hdr">Find results</div>
  <div class="box">
    <table cellpadding="5" border="0">
      <tr><td width="230">with <b>all</b> of the words</td><td><input type="text" id="all_w" size="35"></td></tr>
      <tr><td>with the <b>exact phrase</b></td><td><input type="text" id="exact_w" size="35"></td></tr>
      <tr><td><b>without</b> the words</td><td><input type="text" id="not_w" size="35"></td></tr>
      <tr><td><b>Domain</b> (only return results from site)</td><td><input type="text" id="site_w" size="35" placeholder="e.g. bbc.co.uk or slashdot.org"></td></tr>
      <tr><td><b>2005 Snapshot Date</b></td><td><input type="date" id="date_w" min="2005-01-01" max="2005-12-31" value="{ts[:4]}-{ts[4:6]}-{ts[6:8]}"></td></tr>
      <tr><td></td><td><input type="submit" value="Google Search" style="padding:3px 12px;"></td></tr>
    </table>
  </div>
</form>
<script>
function buildAdv(f) {{
  var parts = [];
  var a = document.getElementById('all_w').value.trim();
  var e = document.getElementById('exact_w').value.trim();
  var n = document.getElementById('not_w').value.trim();
  var s = document.getElementById('site_w').value.trim();
  var d = document.getElementById('date_w').value.replace(/-/g, '');
  if (a) parts.push(a);
  if (e) parts.push('"' + e + '"');
  if (n) n.split(/\\s+/).forEach(function(w){{ parts.push('-' + w); }});
  if (s) parts.push('site:' + s);
  document.getElementById('adv_q').value = parts.join(' ');
  if (d && d.length === 8) f.ts.value = d;
  return true;
}}
</script>
</body></html>"""


def render_google_preferences(ts: str = "20050615", strict: bool = True) -> str:
    st = "1" if strict else "0"
    bridge = _google_meta_bridge("http://www.google.com/preferences", "Google Preferences", ts, strict)
    return f"""<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<html><head><meta charset="utf-8"><title>Google Preferences</title>{bridge}
<style>
  body,td,a,p{{font-family:arial,sans-serif;font-size:13px;}}
  body{{background:#fff;margin:8px 16px;}}
  .bar{{background:#e5ecf9;border-top:1px solid #3366cc;padding:4px 10px;font-weight:bold;margin:10px 0;}}
</style>
</head><body>
<table border="0" cellpadding="4"><tr>
  <td><a href="/google?ts={ts}&strict={st}"><img src="/static/google_logo_sm_2005.gif" width="150" height="55" border="0" alt="Google"></a></td>
  <td valign="middle"><b style="font-size:17px;">Preferences</b></td>
</tr></table>
<div class="bar">2005 Time Machine &amp; Search Settings</div>
<p>You can adjust your simulated <b>2005 date</b>, <b>Strict 2005 Lock</b>, <b>Browser Skin (IE6 / Firefox 1.0)</b>, and <b>56k Dial-Up Speed</b> anytime from the <b>Tools</b> menu or the <b>Google Toolbar</b> above.</p>
<ul>
  <li><b>Current Simulated Date:</b> {html.escape(format_timestamp_human(ts))}</li>
  <li><b>Strict 2005 Temporal Lock:</b> {"Enabled (blocks pages invented after 2005)" if strict else "Disabled (allows closest post-2005 Wayback capture)"}</li>
</ul>
<p><a href="/google?ts={ts}&strict={st}">&laquo; Return to Google 2005</a></p>
</body></html>"""


def render_google_froogle(raw_q: str, ts: str = "20050615", strict: bool = True) -> str:
    st = "1" if strict else "0"
    esc_q = html.escape(raw_q)
    tabs = _tab_bar_html("froogle", ts, strict, raw_q)
    bridge = _google_meta_bridge("http://froogle.google.com/", "Froogle (Beta) - Google Shopping 2005", ts, strict)

    stores = [
        ("Amazon.com", "Books, DVDs, Electronics, iPods & Toys", "http://www.amazon.com/"),
        ("eBay", "Auctions & Buy It Now deals on everything", "http://www.ebay.com/"),
        ("Newegg.com", "PC Parts, CPUs, Graphics Cards & Digital Cameras", "http://www.newegg.com/"),
        ("Best Buy", "TVs, Laptops, MP3 Players & Video Games", "http://www.bestbuy.com/"),
        ("Circuit City", "Home Theater, Computers & Electronics", "http://www.circuitcity.com/"),
        ("Overstock.com", "Discount Brand-Name Goods", "http://www.overstock.com/"),
    ]
    store_rows = "".join(
        f'<li style="margin:6px 0;"><a href="{make_browse_url(u, ts, strict)}" data-retro-url="{u}"><b>{name}</b></a> — {desc}</li>'
        for name, desc, u in stores
    )

    return f"""<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<html><head><meta charset="utf-8"><title>Froogle - Google Product Search 2005</title>{bridge}
<style>body,td,a,p{{font-family:arial,sans-serif;}} a:link{{color:#0000cc;}} .q{{color:#0000cc;}}</style>
</head><body bgcolor="#ffffff" style="margin-top:24px;">
<center>
  <div style="font-family:Georgia,serif;font-size:48px;font-weight:bold;letter-spacing:-2px;margin-bottom:4px;">
    <span style="color:#008000;">F</span><span style="color:#cc0000;">r</span><span style="color:#e6b800;">o</span><span style="color:#0033cc;">o</span><span style="color:#008000;">g</span><span style="color:#cc0000;">l</span><span style="color:#0033cc;">e</span>
    <sup style="font-family:arial;font-size:12px;color:#666;letter-spacing:0;">BETA</sup>
  </div>
  <div style="font-size:12px;margin-bottom:10px;">{tabs}</div>
  <form action="/google/search" method="get">
    <input type="hidden" name="ts" value="{html.escape(ts)}">
    <input type="hidden" name="strict" value="{st}">
    <input type="text" name="q" size="50" value="{esc_q}" placeholder="Search 2005 products (e.g. iPod, GeForce 6800, Xbox 360)...">
    <input type="submit" value="Search Froogle">
  </form>
  <div style="max-width:520px;text-align:left;margin-top:26px;font-size:13px;border:1px solid #cce0cc;background:#f5fbf5;padding:12px 16px;">
    <b style="color:#006600;">Browse 2005 Online Stores (via Wayback Machine):</b>
    <ul style="margin:8px 0 0 18px;padding:0;">{store_rows}</ul>
  </div>
  <p style="font-size:11px;color:#666;margin-top:22px;">&copy;2005 Google - Froogle Shopping Search</p>
</center>
</body></html>"""


def render_google_cached_picker(url: str, snapshots: list[dict], ts: str, strict: bool) -> str:
    """Authentic Google 'Cached' page showing real 2005 Wayback snapshots for any URL."""
    st = "1" if strict else "0"
    esc_url = html.escape(url)
    bridge = _google_meta_bridge(url, f"Google Cache - {url}", ts, strict)
    rows = []
    for snap in snapshots:
        href = make_browse_url(snap["original"], snap["timestamp"], strict)
        kb = f"{max(1, snap['length'] // 1024)}k" if snap.get("length") else "archived"
        rows.append(
            f'<tr><td style="padding:5px 10px;border-bottom:1px solid #e0e0e0;"><b>{html.escape(snap["label"])}</b></td>'
            f'<td style="padding:5px 10px;border-bottom:1px solid #e0e0e0;color:#555;">{html.escape(snap["timestamp"])}</td>'
            f'<td style="padding:5px 10px;border-bottom:1px solid #e0e0e0;color:#008000;">{kb}</td>'
            f'<td style="padding:5px 10px;border-bottom:1px solid #e0e0e0;"><a href="{href}">Open this 2005 snapshot &raquo;</a></td></tr>'
        )
    table_html = (
        f'<table border="0" cellpadding="0" cellspacing="0" style="font-size:13px;border:1px solid #ccc;width:100%;max-width:680px;">'
        f'<tr style="background:#e5ecf9;font-weight:bold;"><td style="padding:6px 10px;">Capture Date</td><td style="padding:6px 10px;">Timestamp</td><td style="padding:6px 10px;">Size</td><td style="padding:6px 10px;">Action</td></tr>'
        f'{"".join(rows)}</table>'
        if rows
        else f'<p>No individual monthly 2005 index entries found. <a href="{make_browse_url(url, ts, strict)}">Attempt direct Wayback capture for {esc_url} &raquo;</a></p>'
    )
    return f"""<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<html><head><meta charset="utf-8"><title>Google Cache: {esc_url}</title>{bridge}
<style>body,td,a,p{{font-family:arial,sans-serif;}} body{{background:#fff;margin:14px 20px;}} a{{color:#0000cc;}}</style>
</head><body>
<div style="background:#e5ecf9;border:1px solid #3366cc;padding:10px 14px;margin-bottom:16px;font-size:13px;max-width:660px;">
  This is <b>Google's 2005 Archive Cache</b> (powered by Internet Archive Wayback Machine) of <a href="{make_browse_url(url, ts, strict)}">{esc_url}</a>.<br>
  Select any 2005 snapshot below to view the webpage exactly as it appeared on that date:
</div>
{table_html}
<p style="font-size:12px;margin-top:16px;"><a href="/google?ts={ts}&strict={st}">&laquo; Back to Google 2005</a></p>
</body></html>"""
