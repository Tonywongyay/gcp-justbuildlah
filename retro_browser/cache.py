"""Thread-safe SQLite disk cache and local 2005 crawled page index."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Optional

MAX_CACHE_BYTES = 250 * 1024 * 1024  # 250 MB cap


class RetroCache:
    """SQLite-backed cache for Wayback snapshots, assets, host lookups, and visited pages."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False, timeout=30.0)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS snapshots (
                cache_key TEXT PRIMARY KEY,
                original_url TEXT NOT NULL,
                requested_ts TEXT NOT NULL,
                resolved_ts TEXT NOT NULL,
                status_code INTEGER NOT NULL,
                content_type TEXT NOT NULL,
                final_original_url TEXT NOT NULL,
                body BLOB NOT NULL,
                body_len INTEGER NOT NULL,
                is_asset INTEGER NOT NULL DEFAULT 0,
                fetched_at REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_snapshots_fetched
                ON snapshots(fetched_at);

            CREATE TABLE IF NOT EXISTS crawled_index (
                url TEXT PRIMARY KEY,
                domain TEXT NOT NULL,
                title TEXT NOT NULL,
                snippet TEXT NOT NULL,
                size_kb INTEGER NOT NULL DEFAULT 12,
                resolved_ts TEXT NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_crawled_domain
                ON crawled_index(domain);

            CREATE TABLE IF NOT EXISTS kv_cache (
                namespace TEXT NOT NULL,
                key TEXT NOT NULL,
                value_json TEXT NOT NULL,
                fetched_at REAL NOT NULL,
                PRIMARY KEY (namespace, key)
            );
            """
        )
        self._conn.commit()

    @staticmethod
    def make_key(url: str, requested_ts: str, strict_2005: bool, is_asset: bool) -> str:
        # Bucket requested_ts to YYYYMM so small day adjustments share cached assets cleanly
        ts_bucket = requested_ts[:6] if is_asset else requested_ts[:8]
        raw = f"{'A' if is_asset else 'P'}|{'S' if strict_2005 else 'F'}|{ts_bucket}|{url}"
        return hashlib.sha256(raw.encode("utf-8", errors="ignore")).hexdigest()

    def get_snapshot(
        self,
        url: str,
        requested_ts: str,
        strict_2005: bool,
        is_asset: bool,
        max_age_sec: float = 86400 * 30,
    ) -> Optional[dict[str, Any]]:
        key = self.make_key(url, requested_ts, strict_2005, is_asset)
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM snapshots WHERE cache_key = ?", (key,)
            ).fetchone()
            if not row:
                return None
            # Shorter TTL for cached 404/errors (10 minutes) so transient Wayback hiccups recover
            ttl = 600.0 if row["status_code"] >= 400 else max_age_sec
            if (time.time() - row["fetched_at"]) > ttl:
                return None
            return dict(row)

    def put_snapshot(
        self,
        url: str,
        requested_ts: str,
        resolved_ts: str,
        status_code: int,
        content_type: str,
        final_original_url: str,
        body: bytes,
        strict_2005: bool,
        is_asset: bool,
    ) -> None:
        # Don't cache giant media files (> 6 MB)
        if len(body) > 6 * 1024 * 1024:
            return
        key = self.make_key(url, requested_ts, strict_2005, is_asset)
        now = time.time()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO snapshots
                (cache_key, original_url, requested_ts, resolved_ts, status_code,
                 content_type, final_original_url, body, body_len, is_asset, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    key,
                    url,
                    requested_ts,
                    resolved_ts,
                    status_code,
                    content_type,
                    final_original_url,
                    sqlite3.Binary(body),
                    len(body),
                    1 if is_asset else 0,
                    now,
                ),
            )
            self._conn.commit()
            self._maybe_evict()

    def _maybe_evict(self) -> None:
        row = self._conn.execute(
            "SELECT COALESCE(SUM(body_len), 0) AS total FROM snapshots"
        ).fetchone()
        total = row["total"] if row else 0
        if total <= MAX_CACHE_BYTES:
            return
        # Evict oldest 20% entries
        self._conn.execute(
            """
            DELETE FROM snapshots
            WHERE cache_key IN (
                SELECT cache_key FROM snapshots
                ORDER BY fetched_at ASC
                LIMIT (SELECT MAX(1, COUNT(*) / 5) FROM snapshots)
            )
            """
        )
        self._conn.commit()

    def index_crawled_page(
        self,
        url: str,
        domain: str,
        title: str,
        snippet: str,
        size_kb: int,
        resolved_ts: str,
    ) -> None:
        if not title or not url:
            return
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO crawled_index
                (url, domain, title, snippet, size_kb, resolved_ts, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (url, domain.lower(), title[:200], snippet[:320], max(1, size_kb), resolved_ts, time.time()),
            )
            self._conn.commit()

    def search_crawled_index(self, terms: list[str], site_filter: Optional[str] = None, limit: int = 10) -> list[dict[str, Any]]:
        if not terms and not site_filter:
            return []
        clauses = []
        params: list[Any] = []
        if site_filter:
            clauses.append("(domain = ? OR domain LIKE ?)")
            params.extend([site_filter.lower(), f"%.{site_filter.lower()}"])
        for term in terms[:5]:
            like = f"%{term}%"
            clauses.append("(LOWER(title) LIKE ? OR LOWER(snippet) LIKE ? OR LOWER(url) LIKE ?)")
            params.extend([like, like, like])
        where = " AND ".join(clauses) if clauses else "1=1"
        sql = f"SELECT * FROM crawled_index WHERE {where} ORDER BY updated_at DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def get_kv(self, namespace: str, key: str, max_age_sec: float = 86400 * 7) -> Any:
        with self._lock:
            row = self._conn.execute(
                "SELECT value_json, fetched_at FROM kv_cache WHERE namespace = ? AND key = ?",
                (namespace, key),
            ).fetchone()
            if not row:
                return None
            if (time.time() - row["fetched_at"]) > max_age_sec:
                return None
            try:
                return json.loads(row["value_json"])
            except Exception:
                return None

    def put_kv(self, namespace: str, key: str, value: Any) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO kv_cache (namespace, key, value_json, fetched_at)
                VALUES (?, ?, ?, ?)
                """,
                (namespace, key, json.dumps(value), time.time()),
            )
            self._conn.commit()

    def stats(self) -> dict[str, Any]:
        with self._lock:
            s_row = self._conn.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(SUM(body_len), 0) AS bytes FROM snapshots"
            ).fetchone()
            c_row = self._conn.execute("SELECT COUNT(*) AS cnt FROM crawled_index").fetchone()
            return {
                "cached_items": s_row["cnt"] if s_row else 0,
                "cache_mb": round((s_row["bytes"] if s_row else 0) / (1024 * 1024), 2),
                "indexed_pages": c_row["cnt"] if c_row else 0,
            }

    def clear(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM snapshots")
            self._conn.execute("DELETE FROM kv_cache")
            self._conn.commit()
            try:
                self._conn.execute("VACUUM")
            except Exception:
                pass
