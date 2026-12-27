"""Formats and sends guitarist news updates to a Telegram channel."""

from __future__ import annotations

import html
import logging
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Iterable, List, Sequence

import requests

from .collector import CATEGORY_LABELS, NewsItem

logger = logging.getLogger(__name__)

TELEGRAM_API_BASE = "https://api.telegram.org"
TELEGRAM_MAX_LEN = 3800  # Margin below Telegram's 4096-character limit
KST = timezone(timedelta(hours=9))
CATEGORY_ORDER = ("concert", "album", "media", "news")


def _fmt_date(dt: datetime) -> str:
    return dt.astimezone(KST).strftime("%Y-%m-%d")


def format_single_message(item: NewsItem) -> str:
    artist = html.escape(item.artist)
    genre = html.escape(item.genre)
    title = html.escape(item.title)
    source = html.escape(item.source)
    link = html.escape(item.link, quote=True)
    date_str = _fmt_date(item.published_at)
    note_line = f"\n💬 {html.escape(item.note)}" if item.note else ""

    return (
        f"<b>{item.category_label} | {artist}</b> <i>({genre})</i>\n"
        f"<a href=\"{link}\">{title}</a>{note_line}\n"
        f"📅 {date_str} · {source}"
    )


def format_digest_messages(items: Sequence[NewsItem]) -> List[str]:
    if not items:
        return []

    grouped: dict[str, List[NewsItem]] = defaultdict(list)
    for item in items:
        grouped[item.category].append(item)

    today_str = datetime.now(KST).strftime("%Y-%m-%d")
    header = f"<b>🎸 재즈·퓨전·펑크 기타리스트 소식 ({today_str})</b>\n총 {len(items)}건의 새 소식\n"

    blocks: List[str] = []
    for category in CATEGORY_ORDER:
        cat_items = grouped.get(category)
        if not cat_items:
            continue
        label = CATEGORY_LABELS[category]
        blocks.append(f"\n<b>{label} ({len(cat_items)})</b>")
        for item in cat_items:
            artist = html.escape(item.artist)
            title = html.escape(item.title)
            source = html.escape(item.source)
            link = html.escape(item.link, quote=True)
            date_str = _fmt_date(item.published_at)
            line = f"• <b>{artist}</b>: <a href=\"{link}\">{title}</a> ({date_str}, {source})"
            if item.note:
                line += f"\n   ↳ {html.escape(item.note)}"
            blocks.append(line)

    messages: List[str] = []
    current = header
    for block in blocks:
        candidate = f"{current}\n{block}"
        if len(candidate) > TELEGRAM_MAX_LEN:
            messages.append(current.strip())
            current = f"<b>🎸 기타리스트 소식 (계속)</b>\n{block}"
        else:
            current = candidate

    if current.strip():
        messages.append(current.strip())
    return messages


def format_messages(items: Sequence[NewsItem], mode: str = "digest") -> List[str]:
    if mode == "single":
        return [format_single_message(item) for item in items]
    return format_digest_messages(items)


class TelegramNotifier:
    def __init__(self, bot_token: str, chat_id: str, timeout: int = 15) -> None:
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.timeout = timeout

    def _validate(self) -> None:
        if not self.bot_token or not self.chat_id:
            raise ValueError(
                "TELEGRAM_BOT_TOKEN과 TELEGRAM_CHAT_ID가 설정되어 있지 않습니다. "
                ".env 파일을 확인해 주세요."
            )

    def send_message(self, text: str, disable_web_page_preview: bool = True) -> dict:
        self._validate()
        url = f"{TELEGRAM_API_BASE}/bot{self.bot_token}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": disable_web_page_preview,
        }
        response = requests.post(url, json=payload, timeout=self.timeout)
        if not response.ok:
            detail = ""
            try:
                err_json = response.json()
                detail = err_json.get("description", "")
            except ValueError:
                detail = response.text[:300]
            logger.error(
                "Telegram API HTTP %s 오류 (chat_id=%s): %s",
                response.status_code,
                self.chat_id,
                detail or "상세 메시지 없음",
            )
            response.raise_for_status()
        data = response.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram API error: {data}")
        return data

    def send_news(
        self,
        items: Iterable[NewsItem],
        mode: str = "digest",
        delay_seconds: float = 0.5,
    ) -> int:
        item_list = list(items)
        if not item_list:
            return 0

        messages = format_messages(item_list, mode=mode)
        disable_preview = mode == "digest"

        for idx, msg in enumerate(messages):
            self.send_message(msg, disable_web_page_preview=disable_preview)
            if idx < len(messages) - 1 and delay_seconds > 0:
                time.sleep(delay_seconds)
        return len(messages)
