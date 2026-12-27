from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta, timezone

from src.config import Artist
from src.itunes_collector import parse_itunes_results
from src.tour_collector import parse_tour_html


class TestItunesAndTourCollectors(unittest.TestCase):
    def test_parse_itunes_results_filters_noise_and_old_and_unrelated(self) -> None:
        now = datetime(2026, 12, 27, 0, 0, tzinfo=timezone.utc)
        recent = (now - timedelta(days=5)).strftime("%Y-%m-%dT08:00:00Z")
        upcoming = (now + timedelta(days=10)).strftime("%Y-%m-%dT08:00:00Z")
        old = (now - timedelta(days=90)).strftime("%Y-%m-%dT08:00:00Z")

        payload = {
            "results": [
                {
                    "wrapperType": "collection",
                    "artistName": "John Scofield",
                    "collectionName": "New Horizons Live",
                    "collectionViewUrl": "https://music.apple.com/album/1",
                    "releaseDate": recent,
                    "trackCount": 10,
                },
                {
                    "wrapperType": "collection",
                    "artistName": "John Scofield & Dave Holland",
                    "collectionName": "Spring Duo",
                    "collectionViewUrl": "https://music.apple.com/album/2",
                    "releaseDate": upcoming,
                    "trackCount": 4,
                },
                {
                    "wrapperType": "collection",
                    "artistName": "John Scofield",
                    "collectionName": "Karaoke Tribute to John Scofield",
                    "collectionViewUrl": "https://music.apple.com/album/3",
                    "releaseDate": recent,
                    "trackCount": 8,
                },
                {
                    "wrapperType": "collection",
                    "artistName": "Someone Else",
                    "collectionName": "Unrelated Album",
                    "collectionViewUrl": "https://music.apple.com/album/4",
                    "releaseDate": recent,
                    "trackCount": 8,
                },
                {
                    "wrapperType": "collection",
                    "artistName": "John Scofield",
                    "collectionName": "Old Classic",
                    "collectionViewUrl": "https://music.apple.com/album/5",
                    "releaseDate": old,
                    "trackCount": 9,
                },
            ]
        }

        artist = Artist(name="John Scofield", genre="Modern Jazz", aliases=[])
        items = parse_itunes_results(payload, artist=artist, days_lookback=30, now=now)
        self.assertEqual(len(items), 2)
        titles = [i.title for i in items]
        self.assertTrue(any("New Horizons Live (앨범, 10곡)" in t for t in titles))
        self.assertTrue(any("[발매 예정] Spring Duo (싱글/EP, 4곡)" in t for t in titles))

    def test_parse_tour_html_json_ld_only_upcoming(self) -> None:
        html_doc = """
        <html><head>
        <script type="application/ld+json">
        [
          {
            "@type": "MusicEvent",
            "name": "Pat Metheny Solo Tour",
            "startDate": "2027-02-14T20:00:00Z",
            "url": "/tickets/ny",
            "location": {
              "@type": "Place",
              "name": "Blue Note",
              "address": {
                "@type": "PostalAddress",
                "addressLocality": "New York",
                "addressCountry": "US"
              }
            }
          },
          {
            "@type": "MusicEvent",
            "name": "Past Show",
            "startDate": "2026-10-01T20:00:00Z",
            "location": {"@type": "Place", "name": "Old Hall"}
          }
        ]
        </script>
        </head><body></body></html>
        """
        artist = Artist(name="Pat Metheny", genre="Modern Jazz", aliases=[])
        items = parse_tour_html(
            html_doc,
            artist=artist,
            page_url="https://www.patmetheny.com/schedule/",
            today=date(2026, 12, 27),
        )
        self.assertEqual(len(items), 1)
        self.assertIn("2027-02-14", items[0].title)
        self.assertIn("Blue Note", items[0].title)
        self.assertEqual(items[0].link, "https://www.patmetheny.com/tickets/ny")

    def test_parse_tour_html_fallback_rows_only_upcoming(self) -> None:
        html_doc = """
        <html><body>
          <ul class="tour-dates">
            <li><a href="/show/1">Feb 20, 2027 - Tokyo Jazz Club, Tokyo</a></li>
            <li><a href="/show/old">Nov 10, 2026 - Past Venue, Seoul</a></li>
          </ul>
        </body></html>
        """
        artist = Artist(name="Earl Klugh", genre="Smooth / Acoustic Jazz", aliases=[])
        items = parse_tour_html(
            html_doc,
            artist=artist,
            page_url="https://earlklugh.com/tour/",
            today=date(2026, 12, 27),
        )
        self.assertEqual(len(items), 1)
        self.assertIn("2027-02-20", items[0].title)
        self.assertEqual(items[0].link, "https://earlklugh.com/show/1")


if __name__ == "__main__":
    unittest.main()
