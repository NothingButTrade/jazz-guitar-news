"""SQLite storage to prevent duplicate Telegram notifications."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, List

from .collector import NewsItem


class NewsStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_db(self) -> None:
        with closing(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS seen_news (
                    uid TEXT PRIMARY KEY,
                    artist TEXT NOT NULL,
                    title TEXT NOT NULL,
                    link TEXT NOT NULL,
                    source TEXT,
                    category TEXT,
                    published_at TEXT,
                    sent_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def is_seen(self, uid: str) -> bool:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT 1 FROM seen_news WHERE uid = ?", (uid,)).fetchone()
            return row is not None

    def filter_unseen(self, items: Iterable[NewsItem]) -> List[NewsItem]:
        item_list = list(items)
        if not item_list:
            return []

        uids = [item.uid for item in item_list]
        placeholders = ",".join("?" for _ in uids)
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f"SELECT uid FROM seen_news WHERE uid IN ({placeholders})",
                uids,
            ).fetchall()
        seen_uids = {row[0] for row in rows}
        return [item for item in item_list if item.uid not in seen_uids]

    def mark_seen(self, items: Iterable[NewsItem]) -> int:
        now_iso = datetime.now(timezone.utc).isoformat()
        records = [
            (
                item.uid,
                item.artist,
                item.title,
                item.link,
                item.source,
                item.category,
                item.published_at.isoformat(),
                now_iso,
            )
            for item in items
        ]
        if not records:
            return 0

        with closing(self._connect()) as conn:
            conn.executemany(
                """
                INSERT OR IGNORE INTO seen_news
                (uid, artist, title, link, source, category, published_at, sent_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                records,
            )
            conn.commit()
        return len(records)

    def count(self) -> int:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT COUNT(*) FROM seen_news").fetchone()
            return int(row[0]) if row else 0
