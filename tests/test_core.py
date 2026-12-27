from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.collector import (
    NewsItem,
    build_rss_url,
    classify_category,
    clean_title_and_source,
    make_uid,
    parse_rss_items,
)
from src.config import Artist, load_artists
from src.notifier import TELEGRAM_MAX_LEN, format_digest_messages, format_single_message
from src.storage import NewsStore


class TestCollectorAndNotifier(unittest.TestCase):
    def test_load_core_artists_includes_benson_and_klugh(self) -> None:
        artists = load_artists(include_all=False)
        by_name = {a.name: a for a in artists}
        self.assertIn("George Benson", by_name)
        self.assertIn("Earl Klugh", by_name)
        self.assertIn("Eric Krasno", by_name)
        self.assertIn("Acoustic Alchemy", by_name)
        self.assertIn("Wolfgang Muthspiel", by_name)
        self.assertIn("Kevin Eubanks", by_name)
        self.assertNotIn("Shakti", by_name["John McLaughlin"].aliases)

    def test_skips_unrelated_alias_and_past_events_and_missing_date(self) -> None:
        now = datetime(2026, 12, 27, 0, 0, tzinfo=timezone.utc)
        recent = (now - timedelta(days=1)).strftime("%a, %d %b %Y %H:%M:%S GMT")

        xml = f"""<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel>
          <item>
            <title>Shakti launches new regional transit program - Daily Local</title>
            <link>https://example.com/shakti-noise</link>
            <pubDate>{recent}</pubDate>
            <description>Shakti announced a live broadcast event for transit riders.</description>
          </item>
          <item>
            <title>John McLaughlin Live Concert Review: A Memorable Night - JazzDaily</title>
            <link>https://example.com/past-review</link>
            <pubDate>{recent}</pubDate>
            <description>John McLaughlin performed last night in London.</description>
          </item>
          <item>
            <title>John McLaughlin Announces 2027 World Tour Dates - JazzTimes</title>
            <link>https://example.com/missing-date</link>
            <description>John McLaughlin tour dates announced.</description>
          </item>
          <item>
            <title>John McLaughlin Announces 2027 European Tour Dates - JazzTimes</title>
            <link>https://example.com/valid-upcoming</link>
            <pubDate>{recent}</pubDate>
            <description>Legendary jazz guitarist John McLaughlin announces spring concert tour.</description>
          </item>
        </channel></rss>
        """.encode("utf-8")

        artist = Artist(name="John McLaughlin", genre="Jazz Fusion", aliases=["Mahavishnu Orchestra"])
        items = parse_rss_items(xml, artist=artist, days_lookback=7, lang="en", now=now)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].link, "https://example.com/valid-upcoming")

    def test_clean_title_and_source(self) -> None:
        title, source = clean_title_and_source(
            "Pat Metheny Announces Spring Tour - JazzTimes", ""
        )
        self.assertEqual(title, "Pat Metheny Announces Spring Tour")
        self.assertEqual(source, "JazzTimes")

    def test_classify_category(self) -> None:
        self.assertEqual(
            classify_category("John Scofield Announces European Summer Tour"), "concert"
        )
        self.assertEqual(
            classify_category("Cory Wong Drops New Album 'Lucky'"), "album"
        )
        self.assertEqual(
            classify_category("George Benson 내한 공연 티켓 예매 시작"), "concert"
        )
        self.assertEqual(
            classify_category("Earl Klugh Exclusive Studio Interview"), "media"
        )

    def test_parse_rss_items_filters_old_and_irrelevant(self) -> None:
        now = datetime(2026, 12, 27, 0, 0, tzinfo=timezone.utc)
        recent = (now - timedelta(days=2)).strftime("%a, %d %b %Y %H:%M:%S GMT")
        old = (now - timedelta(days=20)).strftime("%a, %d %b %Y %H:%M:%S GMT")

        xml = f"""<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel>
          <item>
            <title>George Benson Announces Live Concert in Tokyo - Music News</title>
            <link>https://example.com/1</link>
            <pubDate>{recent}</pubDate>
            <description>George Benson live tour dates announced.</description>
            <source url="https://music.example">Music News</source>
          </item>
          <item>
            <title>George Benson Old Concert Review - Archive</title>
            <link>https://example.com/2</link>
            <pubDate>{old}</pubDate>
            <description>Too old to include.</description>
          </item>
          <item>
            <title>Unrelated Weather Report - Daily News</title>
            <link>https://example.com/3</link>
            <pubDate>{recent}</pubDate>
            <description>Sunny skies all week.</description>
          </item>
        </channel></rss>
        """.encode("utf-8")

        artist = Artist(name="George Benson", genre="Smooth / Acoustic Jazz", aliases=[])
        items = parse_rss_items(xml, artist=artist, days_lookback=7, lang="en", now=now)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].category, "concert")
        self.assertEqual(items[0].source, "Music News")

    def test_build_rss_url_includes_alias(self) -> None:
        artist = Artist(
            name="Eric Krasno",
            genre="Funk / Soul-Jazz",
            aliases=["Soulive"],
        )
        url = build_rss_url(artist, days_lookback=7, lang="en")
        self.assertIn("Eric+Krasno", url)
        self.assertIn("Soulive", url)

    def test_storage_deduplicates_items(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = NewsStore(Path(tmpdir) / "seen.db")
            item = NewsItem(
                uid=make_uid("Earl Klugh Live", "https://example.com/ek"),
                artist="Earl Klugh",
                genre="Smooth / Acoustic Jazz",
                title="Earl Klugh Live in Seoul",
                link="https://example.com/ek",
                source="JazzKorea",
                published_at=datetime.now(timezone.utc),
                category="concert",
            )
            self.assertEqual(len(store.filter_unseen([item])), 1)
            store.mark_seen([item])
            self.assertEqual(len(store.filter_unseen([item])), 0)
            self.assertEqual(store.count(), 1)

    def test_html_escaping_and_digest_chunking(self) -> None:
        now = datetime.now(timezone.utc)
        item = NewsItem(
            uid="1",
            artist="Mike Stern",
            genre="Jazz Fusion",
            title="Live @ Blue Note <NY> & Friends",
            link="https://example.com/ms?a=1&b=2",
            source="BlueNote",
            published_at=now,
            category="concert",
        )
        single = format_single_message(item)
        self.assertIn("&lt;NY&gt; &amp; Friends", single)
        self.assertIn("https://example.com/ms?a=1&amp;b=2", single)

        many_items = [
            NewsItem(
                uid=str(i),
                artist="Pat Metheny",
                genre="Modern Jazz",
                title="A" * 120 + f" Tour #{i}",
                link=f"https://example.com/{i}",
                source="JazzTimes",
                published_at=now,
                category="concert",
            )
            for i in range(40)
        ]
        chunks = format_digest_messages(many_items)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), TELEGRAM_MAX_LEN)


if __name__ == "__main__":
    unittest.main()
