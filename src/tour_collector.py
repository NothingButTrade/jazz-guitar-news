"""Crawls official artist websites for upcoming tour and concert dates."""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable, List
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from .collector import NewsItem, USER_AGENT, make_uid
from .config import Artist

logger = logging.getLogger(__name__)

MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

ISO_DATE_RE = re.compile(r"\b(20\d{2})[-./](0?[1-9]|1[0-2])[-./](0?[1-9]|[12]\d|3[01])\b")
MON_DAY_YEAR_RE = re.compile(
    r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t|tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
    r"\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d{2})\b",
    re.IGNORECASE,
)
DAY_MON_YEAR_RE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+"
    r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t|tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
    r"\.?,?\s+(20\d{2})\b",
    re.IGNORECASE,
)

EVENT_CONTAINER_HINT = re.compile(
    r"tour|event|gig|show|date|schedule|concert|calendar|live|bandsintown|songkick",
    re.IGNORECASE,
)
NOISE_LINE_RE = re.compile(
    r"copyright|all rights reserved|privacy policy|cookie|terms of service|subscribe",
    re.IGNORECASE,
)


def _extract_date_from_text(text: str) -> date | None:
    m = ISO_DATE_RE.search(text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass

    m = MON_DAY_YEAR_RE.search(text)
    if m:
        month = MONTH_MAP.get(m.group(1).lower().rstrip("."))
        if month:
            try:
                return date(int(m.group(3)), month, int(m.group(2)))
            except ValueError:
                pass

    m = DAY_MON_YEAR_RE.search(text)
    if m:
        month = MONTH_MAP.get(m.group(2).lower().rstrip("."))
        if month:
            try:
                return date(int(m.group(3)), month, int(m.group(1)))
            except ValueError:
                pass

    return None


def _parse_iso_to_date(raw: str) -> date | None:
    if not raw:
        return None
    raw = raw.strip()
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.date()
    except ValueError:
        return _extract_date_from_text(raw)


def _iter_json_ld_events(obj: Any) -> Iterable[dict]:
    if isinstance(obj, dict):
        obj_type = obj.get("@type", "")
        types = obj_type if isinstance(obj_type, list) else [obj_type]
        if any(str(t).lower() in {"event", "musicevent", "festival"} for t in types):
            yield obj
        for value in obj.values():
            yield from _iter_json_ld_events(value)
    elif isinstance(obj, list):
        for elem in obj:
            yield from _iter_json_ld_events(elem)


def _format_location(location: Any) -> str:
    if isinstance(location, str):
        return " ".join(location.split())
    if isinstance(location, dict):
        parts: List[str] = []
        name = str(location.get("name", "")).strip()
        if name:
            parts.append(name)
        addr = location.get("address")
        if isinstance(addr, dict):
            locality = str(addr.get("addressLocality", "")).strip()
            country = str(addr.get("addressCountry", "")).strip()
            loc_str = ", ".join(p for p in (locality, country) if p)
            if loc_str and loc_str.lower() not in name.lower():
                parts.append(loc_str)
        elif isinstance(addr, str) and addr.strip():
            parts.append(" ".join(addr.split()))
        return " · ".join(parts)
    return ""


def _source_from_url(url: str) -> str:
    host = urlparse(url).netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return f"공식 홈페이지 ({host})" if host else "공식 홈페이지"


def _clean_line(text: str) -> str:
    cleaned = " ".join(text.split())
    return cleaned[:160].rstrip(" ·|-")


def parse_tour_html(
    html_text: str,
    artist: Artist,
    page_url: str,
    today: date | None = None,
    max_future_days: int = 365,
    max_events_per_artist: int = 10,
) -> List[NewsItem]:
    current_date = today or datetime.now(timezone.utc).date()
    max_date = current_date + timedelta(days=max_future_days)
    soup = BeautifulSoup(html_text, "html.parser")
    source_label = _source_from_url(page_url)

    events: List[NewsItem] = []
    seen_keys: set[tuple[str, str]] = set()

    # 1순위: JSON-LD 구조화 이벤트 데이터 (Event / MusicEvent)
    for script in soup.find_all("script", type=re.compile(r"ld\+json", re.IGNORECASE)):
        raw_json = script.string or script.get_text()
        if not raw_json or not raw_json.strip():
            continue
        try:
            data = json.loads(raw_json)
        except json.JSONDecodeError:
            continue

        for ev in _iter_json_ld_events(data):
            ev_date = _parse_iso_to_date(str(ev.get("startDate", "")))
            if ev_date is None or ev_date < current_date or ev_date > max_date:
                continue

            name = " ".join(str(ev.get("name", "")).split()) or f"{artist.name} Live"
            loc = _format_location(ev.get("location"))
            title = f"[{ev_date.isoformat()}] {name}"
            if loc and loc.lower() not in name.lower():
                title = f"{title} — {loc}"

            ev_url = str(ev.get("url", "")).strip()
            link = urljoin(page_url, ev_url) if ev_url else page_url

            dedup_key = (ev_date.isoformat(), re.sub(r"[^a-z0-9]+", "", loc.lower() or name.lower())[:24])
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            published_dt = datetime(ev_date.year, ev_date.month, ev_date.day, tzinfo=timezone.utc)
            events.append(
                NewsItem(
                    uid=make_uid(f"tour:{artist.name}:{ev_date.isoformat()}:{loc or name}", link),
                    artist=artist.name,
                    genre=artist.genre,
                    title=title,
                    link=link,
                    source=source_label,
                    published_at=published_dt,
                    category="concert",
                    summary=title,
                    lang="en",
                )
            )

    if events:
        events.sort(key=lambda x: x.published_at)
        return events[:max_events_per_artist]

    # 2순위: HTML 이벤트 행/리스트에서 미래 날짜 공연 정보 추출
    candidates = []
    for tag in soup.find_all(["tr", "li", "article", "div"]):
        cls_id = " ".join([*(tag.get("class") or []), str(tag.get("id") or "")])
        if tag.name in {"tr", "li", "article"} or EVENT_CONTAINER_HINT.search(cls_id):
            text = _clean_line(tag.get_text(" "))
            if 12 <= len(text) <= 220 and not NOISE_LINE_RE.search(text):
                candidates.append((tag, text))

    for tag, text in candidates:
        ev_date = _extract_date_from_text(text)
        if ev_date is None or ev_date < current_date or ev_date > max_date:
            continue

        # 링크가 있으면 티켓/상세 링크 우선 사용
        link_tag = tag.find("a", href=True)
        link = urljoin(page_url, link_tag["href"].strip()) if link_tag else page_url

        # 날짜가 너무 긴 컨테이너에 중복으로 잡히지 않도록 날짜+앞부분으로 중복 제거
        norm_snippet = re.sub(r"[^a-z0-9]+", "", text.lower())[:30]
        dedup_key = (ev_date.isoformat(), norm_snippet)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        title = f"[{ev_date.isoformat()}] {text}"
        published_dt = datetime(ev_date.year, ev_date.month, ev_date.day, tzinfo=timezone.utc)
        events.append(
            NewsItem(
                uid=make_uid(f"tour:{artist.name}:{ev_date.isoformat()}:{norm_snippet}", link),
                artist=artist.name,
                genre=artist.genre,
                title=title,
                link=link,
                source=source_label,
                published_at=published_dt,
                category="concert",
                summary=text,
                lang="en",
            )
        )

    events.sort(key=lambda x: x.published_at)
    return events[:max_events_per_artist]


def fetch_artist_tour(
    artist: Artist,
    timeout: int = 15,
    session: requests.Session | None = None,
) -> List[NewsItem]:
    if not artist.tour_url:
        return []

    http = session or requests.Session()
    try:
        response = http.get(
            artist.tour_url,
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        logger.warning("Failed to crawl tour page for %s (%s): %s", artist.name, artist.tour_url, exc)
        return []

    return parse_tour_html(response.text, artist=artist, page_url=response.url or artist.tour_url)


def collect_tour_events(
    artists: Iterable[Artist],
    request_timeout: int = 15,
    request_delay: float = 0.5,
) -> List[NewsItem]:
    deduped: dict[str, NewsItem] = {}
    targets = [a for a in artists if a.tour_url]

    with requests.Session() as session:
        for idx, artist in enumerate(targets):
            items = fetch_artist_tour(
                artist=artist,
                timeout=request_timeout,
                session=session,
            )
            for item in items:
                deduped[item.uid] = item

            if request_delay > 0 and idx < len(targets) - 1:
                time.sleep(request_delay)

    return sorted(deduped.values(), key=lambda x: x.published_at)
