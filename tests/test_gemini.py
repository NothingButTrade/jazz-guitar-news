from __future__ import annotations

import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from src.collector import NewsItem
from src.gemini_filter import apply_gemini_decisions, filter_and_translate_with_gemini
from src.notifier import format_digest_messages, format_single_message


class TestGeminiFilter(unittest.TestCase):
    def _sample_items(self) -> list[NewsItem]:
        now = datetime(2026, 12, 27, 0, 0, tzinfo=timezone.utc)
        return [
            NewsItem(
                uid="u1",
                artist="Pat Metheny",
                genre="Modern Jazz",
                title="Pat Metheny Announces Spring 2027 Tour",
                link="https://example.com/pm",
                source="JazzTimes",
                published_at=now,
                category="concert",
            ),
            NewsItem(
                uid="u2",
                artist="John McLaughlin",
                genre="Jazz Fusion",
                title="Shakti launches bus route",
                link="https://example.com/noise",
                source="Local News",
                published_at=now,
                category="news",
            ),
        ]

    def test_apply_gemini_decisions_keeps_and_drops(self) -> None:
        items = self._sample_items()
        decisions = [
            {
                "id": 0,
                "keep": True,
                "title_ko": "Pat Metheny, 2027년 봄 투어 일정 발표",
                "note_ko": "북미·유럽 주요 공연장 순회 예정",
                "reason": "",
            },
            {
                "id": 1,
                "keep": False,
                "title_ko": "",
                "note_ko": "",
                "reason": "아티스트와 무관한 지역 교통 기사",
            },
        ]
        kept, dropped = apply_gemini_decisions(items, decisions)
        self.assertEqual(len(kept), 1)
        self.assertEqual(len(dropped), 1)
        self.assertEqual(kept[0].title, "Pat Metheny, 2027년 봄 투어 일정 발표")
        self.assertEqual(kept[0].note, "북미·유럽 주요 공연장 순회 예정")
        self.assertEqual(dropped[0].uid, "u2")

        # Notifier renders optional Korean note cleanly
        digest = format_digest_messages(kept)[0]
        self.assertIn("북미·유럽 주요 공연장 순회 예정", digest)
        single = format_single_message(kept[0])
        self.assertIn("💬 북미·유럽 주요 공연장 순회 예정", single)

    def test_skips_when_api_key_missing(self) -> None:
        items = self._sample_items()
        kept, dropped = filter_and_translate_with_gemini(items, api_key="")
        self.assertEqual(len(kept), 2)
        self.assertEqual(len(dropped), 0)

    @patch("src.gemini_filter.requests.post")
    def test_falls_back_on_http_error(self, mock_post: MagicMock) -> None:
        mock_resp = MagicMock()
        mock_resp.ok = False
        mock_resp.status_code = 429
        mock_resp.json.return_value = {"error": {"message": "Quota exceeded"}}
        mock_post.return_value = mock_resp

        items = self._sample_items()
        kept, dropped = filter_and_translate_with_gemini(
            items, api_key="fake-key", model="gemini-2.5-flash"
        )
        self.assertEqual(len(kept), 2)
        self.assertEqual(len(dropped), 0)
        # Ensure API key is passed via header, not URL query string
        called_url = mock_post.call_args.args[0]
        called_headers = mock_post.call_args.kwargs["headers"]
        self.assertNotIn("fake-key", called_url)
        self.assertEqual(called_headers["x-goog-api-key"], "fake-key")


if __name__ == "__main__":
    unittest.main()
