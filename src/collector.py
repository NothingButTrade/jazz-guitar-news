"""Collects concert, tour, album release, and live news via Google News RSS."""

from __future__ import annotations

import hashlib
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Iterable, List
from urllib.parse import quote_plus

import feedparser
import requests
from bs4 import BeautifulSoup

from .config import Artist

logger = logging.getLogger(__name__)

GOOGLE_NEWS_RSS_URL = "https://news.google.com/rss/search"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

CONCERT_KEYWORDS = (
    "concert",
    "tour",
    "live",
    "festival",
    "jazzfest",
    "fest",
    "gala",
    "gig",
    "ticket",
    "tickets",
    "show",
    "shows",
    "perform",
    "performs",
    "performance",
    "residency",
    "lineup",
    "on stage",
    "내한",
    "공연",
    "콘서트",
    "페스티벌",
    "투어",
    "티켓",
    "예매",
    "무대",
)

ALBUM_KEYWORDS = (
    "album",
    "release",
    "releases",
    "released",
    "single",
    "ep",
    "lp",
    "vinyl",
    "record",
    "new music",
    "track",
    "soundtrack",
    "앨범",
    "신곡",
    "발매",
    "음반",
    "정규",
    "싱글",
    "바이닐",
    "출시",
)

MEDIA_KEYWORDS = (
    "video",
    "session",
    "interview",
    "premiere",
    "podcast",
    "watch",
    "stream",
    "dvd",
    "documentary",
    "영상",
    "인터뷰",
    "다큐",
    "공개",
    "라이브 영상",
)

CATEGORY_LABELS = {
    "concert": "🎤 공연/투어",
    "album": "💿 앨범/신곡",
    "media": "🎬 영상/인터뷰",
    "news": "📰 뉴스",
}


@dataclass(frozen=True)
class NewsItem:
    uid: str
    artist: str
    genre: str
    title: str
    link: str
    source: str
    published_at: datetime
    category: str
    summary: str = ""
    lang: str = "en"

    @property
    def category_label(self) -> str:
        return CATEGORY_LABELS.get(self.category, CATEGORY_LABELS["news"])


def strip_html(text: str) -> str:
    if not text:
        return ""
    return " ".join(BeautifulSoup(text, "html.parser").get_text(" ").split())


def clean_title_and_source(raw_title: str, feed_source: str = "") -> tuple[str, str]:
    title = " ".join((raw_title or "").split())
    source = feed_source.strip()

    if " - " in title:
        head, tail = title.rsplit(" - ", 1)
        if not source:
            source = tail.strip()
            title = head.strip()
        elif tail.strip().lower() == source.lower():
            title = head.strip()

    return title, source or "Google News"


def normalize_text(text: str) -> str:
    return re.sub(r"[^a-z0-9가-힣]+", "", text.lower())


def make_uid(title: str, link: str) -> str:
    norm_title = normalize_text(title)
    raw_key = norm_title if norm_title else link.strip().lower()
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:24]


def classify_category(title: str, summary: str = "") -> str:
    blob = f"{title} {summary}".lower()
    # Album keywords checked carefully alongside concert keywords
    has_concert = any(_contains_keyword(blob, kw) for kw in CONCERT_KEYWORDS)
    has_album = any(_contains_keyword(blob, kw) for kw in ALBUM_KEYWORDS)
    has_media = any(_contains_keyword(blob, kw) for kw in MEDIA_KEYWORDS)

    if has_concert and not has_album:
        return "concert"
    if has_album and not has_concert:
        return "album"
    if has_concert and has_album:
        title_lower = title.lower()
        if any(_contains_keyword(title_lower, kw) for kw in ALBUM_KEYWORDS):
            return "album"
        return "concert"
    if has_media:
        return "media"
    return "news"


def _contains_keyword(text: str, keyword: str) -> bool:
    # For short ASCII tokens like "ep" or "lp", require word boundaries
    if keyword.isascii() and len(keyword) <= 3:
        return re.search(rf"\b{re.escape(keyword)}\b", text) is not None
    return keyword in text


def matches_artist(artist: Artist, title: str, summary: str = "") -> bool:
    blob = f"{title} {summary}".lower()
    candidates = [artist.name, *artist.aliases]
    return any(term.lower() in blob for term in candidates if term.strip())


def is_music_relevant(title: str, summary: str = "") -> bool:
    blob = f"{title} {summary}".lower()
    all_keywords = (*CONCERT_KEYWORDS, *ALBUM_KEYWORDS, *MEDIA_KEYWORDS)
    return any(_contains_keyword(blob, kw) for kw in all_keywords)


def parse_entry_datetime(entry: dict) -> datetime | None:
    published = entry.get("published") or entry.get("updated")
    if published:
        try:
            dt = parsedate_to_datetime(published)
            if dt.tzinfo is None:
                return dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except (TypeError, ValueError):
            pass

    parsed_struct = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed_struct:
        try:
            return datetime(*parsed_struct[:6], tzinfo=timezone.utc)
        except (TypeError, ValueError):
            pass
    return None


def build_rss_url(artist: Artist, days_lookback: int, lang: str = "en") -> str:
    terms = [f'"{artist.name}"']
    for alias in artist.aliases[:2]:
        if alias.strip() and alias.lower() != artist.name.lower():
            terms.append(f'"{alias}"')
    artist_clause = " OR ".join(terms)
    if len(terms) > 1:
        artist_clause = f"({artist_clause})"

    if lang == "ko":
        topic_clause = "(내한 OR 공연 OR 콘서트 OR 페스티벌 OR 앨범 OR 신곡 OR 라이브)"
        locale = "hl=ko&gl=KR&ceid=KR:ko"
    else:
        topic_clause = "(concert OR tour OR live OR festival OR album OR release OR vinyl OR single)"
        locale = "hl=en-US&gl=US&ceid=US:en"

    query = f"{artist_clause} {topic_clause} when:{days_lookback}d"
    return f"{GOOGLE_NEWS_RSS_URL}?q={quote_plus(query)}&{locale}"


def parse_rss_items(
    xml_bytes: bytes,
    artist: Artist,
    days_lookback: int,
    lang: str = "en",
    now: datetime | None = None,
) -> List[NewsItem]:
    current = now or datetime.now(timezone.utc)
    cutoff = current - timedelta(days=days_lookback)
    feed = feedparser.parse(xml_bytes)
    results: List[NewsItem] = []

    for entry in feed.entries:
        raw_title = entry.get("title", "")
        link = entry.get("link", "").strip()
        if not raw_title or not link:
            continue

        source_obj = entry.get("source")
        feed_source = ""
        if isinstance(source_obj, dict):
            feed_source = str(source_obj.get("title", ""))

        title, source = clean_title_and_source(raw_title, feed_source)
        summary = strip_html(entry.get("summary", ""))

        if not matches_artist(artist, title, summary):
            continue
        if not is_music_relevant(title, summary):
            continue

        published_at = parse_entry_datetime(entry) or current
        if published_at < cutoff:
            continue

        category = classify_category(title, summary)
        uid = make_uid(title, link)

        results.append(
            NewsItem(
                uid=uid,
                artist=artist.name,
                genre=artist.genre,
                title=title,
                link=link,
                source=source,
                published_at=published_at,
                category=category,
                summary=summary,
                lang=lang,
            )
        )

    return results


def fetch_artist_news(
    artist: Artist,
    days_lookback: int,
    timeout: int = 15,
    lang: str = "en",
    session: requests.Session | None = None,
) -> List[NewsItem]:
    url = build_rss_url(artist, days_lookback=days_lookback, lang=lang)
    http = session or requests.Session()
    try:
        response = http.get(
            url,
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        logger.warning("Failed to fetch RSS for %s (%s): %s", artist.name, lang, exc)
        return []

    return parse_rss_items(
        response.content,
        artist=artist,
        days_lookback=days_lookback,
        lang=lang,
    )


def collect_news(
    artists: Iterable[Artist],
    days_lookback: int = 7,
    enable_ko_news: bool = True,
    request_timeout: int = 15,
    request_delay: float = 0.35,
) -> List[NewsItem]:
    deduped: dict[str, NewsItem] = {}
    artist_list = list(artists)
    languages = ["en", "ko"] if enable_ko_news else ["en"]

    with requests.Session() as session:
        for idx, artist in enumerate(artist_list):
            for lang in languages:
                items = fetch_artist_news(
                    artist=artist,
                    days_lookback=days_lookback,
                    timeout=request_timeout,
                    lang=lang,
                    session=session,
                )
                for item in items:
                    existing = deduped.get(item.uid)
                    if existing is None or item.published_at > existing.published_at:
                        deduped[item.uid] = item

                if request_delay > 0 and (idx < len(artist_list) - 1 or lang != languages[-1]):
                    time.sleep(request_delay)

    sorted_items = sorted(deduped.values(), key=lambda x: x.published_at, reverse=True)
    return sorted_items
