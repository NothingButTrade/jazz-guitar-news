"""Collects recent and upcoming album releases via the free iTunes Search API."""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Iterable, List

import requests

from .collector import NewsItem, USER_AGENT, make_uid
from .config import Artist

logger = logging.getLogger(__name__)

ITUNES_SEARCH_URL = "https://itunes.apple.com/search"

NOISE_TITLE_PATTERNS = (
    "karaoke",
    "tribute to",
    "backing track",
    "in the style of",
    "instrumental tribute",
    "ringtone",
)


def _normalize_artist(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())


def matches_itunes_artist(artist: Artist, result_artist_name: str) -> bool:
    if not result_artist_name:
        return False
    norm_result = _normalize_artist(result_artist_name)
    candidates = [artist.name, *artist.aliases]
    for candidate in candidates:
        norm_cand = _normalize_artist(candidate)
        if not norm_cand:
            continue
        # 정확한 일치 또는 협업 앨범 표기("John Scofield & Dave Holland" 등)만 허용
        if norm_result == norm_cand:
            return True
        if re.search(rf"\b{re.escape(candidate.lower())}\b", result_artist_name.lower()):
            return True
    return False


def parse_itunes_datetime(raw_date: str) -> datetime | None:
    if not raw_date:
        return None
    try:
        dt = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def parse_itunes_results(
    payload: dict,
    artist: Artist,
    days_lookback: int = 30,
    future_days: int = 45,
    now: datetime | None = None,
) -> List[NewsItem]:
    current = now or datetime.now(timezone.utc)
    cutoff = current - timedelta(days=days_lookback)
    future_limit = current + timedelta(days=future_days)

    items: List[NewsItem] = []
    seen_uids: set[str] = set()

    for entry in payload.get("results", []):
        if entry.get("wrapperType") != "collection":
            continue

        result_artist = str(entry.get("artistName", "")).strip()
        if not matches_itunes_artist(artist, result_artist):
            continue

        album_title = str(entry.get("collectionName", "")).strip()
        link = str(entry.get("collectionViewUrl", "")).strip()
        if not album_title or not link:
            continue

        title_lower = album_title.lower()
        if any(noise in title_lower for noise in NOISE_TITLE_PATTERNS):
            continue

        release_dt = parse_itunes_datetime(str(entry.get("releaseDate", "")))
        if release_dt is None:
            continue
        if release_dt < cutoff or release_dt > future_limit:
            continue

        track_count = entry.get("trackCount")
        release_type = "싱글/EP" if isinstance(track_count, int) and track_count <= 5 else "앨범"
        prefix = "[발매 예정] " if release_dt > current else ""
        display_title = f"{prefix}{album_title} ({release_type})"
        if isinstance(track_count, int) and track_count > 0:
            display_title = f"{prefix}{album_title} ({release_type}, {track_count}곡)"

        uid = make_uid(f"itunes:{artist.name}:{album_title}:{release_dt.date()}", link)
        if uid in seen_uids:
            continue
        seen_uids.add(uid)

        items.append(
            NewsItem(
                uid=uid,
                artist=artist.name,
                genre=artist.genre,
                title=display_title,
                link=link,
                source="Apple Music / iTunes",
                published_at=release_dt,
                category="album",
                summary=f"{result_artist} - {album_title}",
                lang="en",
            )
        )

    return items


def fetch_itunes_albums(
    artist: Artist,
    days_lookback: int = 30,
    timeout: int = 15,
    session: requests.Session | None = None,
) -> List[NewsItem]:
    http = session or requests.Session()
    params = {
        "term": artist.name,
        "entity": "album",
        "attribute": "artistTerm",
        "limit": 25,
        "country": "US",
    }
    try:
        response = http.get(
            ITUNES_SEARCH_URL,
            params=params,
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Failed to fetch iTunes albums for %s: %s", artist.name, exc)
        return []

    return parse_itunes_results(payload, artist=artist, days_lookback=days_lookback)


def collect_itunes_albums(
    artists: Iterable[Artist],
    days_lookback: int = 30,
    request_timeout: int = 15,
    request_delay: float = 1.0,
) -> List[NewsItem]:
    deduped: dict[str, NewsItem] = {}
    artist_list = list(artists)

    with requests.Session() as session:
        for idx, artist in enumerate(artist_list):
            items = fetch_itunes_albums(
                artist=artist,
                days_lookback=days_lookback,
                timeout=request_timeout,
                session=session,
            )
            for item in items:
                deduped[item.uid] = item

            if request_delay > 0 and idx < len(artist_list) - 1:
                time.sleep(request_delay)

    return sorted(deduped.values(), key=lambda x: x.published_at, reverse=True)
