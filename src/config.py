"""Configuration loader for the jazz guitarist news notifier."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import List

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = BASE_DIR / "config"
DATA_DIR = BASE_DIR / "data"
ARTISTS_FILE = CONFIG_DIR / "artists.json"
DB_PATH = DATA_DIR / "seen_news.db"

load_dotenv(BASE_DIR / ".env")


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


@dataclass(frozen=True)
class Artist:
    name: str
    genre: str
    aliases: List[str]
    core: bool = True
    enabled: bool = True
    tour_url: str = ""


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str
    telegram_chat_id: str
    gemini_api_key: str
    gemini_model: str
    enable_gemini: bool
    days_lookback: int
    album_days_lookback: int
    max_items_per_run: int
    notify_mode: str
    enable_ko_news: bool
    enable_tour_crawl: bool
    enable_itunes_albums: bool
    enable_google_rss: bool
    request_timeout: int
    request_delay: float


def load_settings() -> Settings:
    mode = os.getenv("NOTIFY_MODE", "digest").strip().lower()
    if mode not in {"digest", "single"}:
        mode = "digest"

    return Settings(
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash",
        enable_gemini=_parse_bool(os.getenv("ENABLE_GEMINI"), default=True),
        days_lookback=max(1, int(os.getenv("DAYS_LOOKBACK", "7"))),
        album_days_lookback=max(1, int(os.getenv("ALBUM_DAYS_LOOKBACK", "30"))),
        max_items_per_run=max(1, int(os.getenv("MAX_ITEMS_PER_RUN", "20"))),
        notify_mode=mode,
        enable_ko_news=_parse_bool(os.getenv("ENABLE_KO_NEWS"), default=True),
        enable_tour_crawl=_parse_bool(os.getenv("ENABLE_TOUR_CRAWL"), default=True),
        enable_itunes_albums=_parse_bool(os.getenv("ENABLE_ITUNES_ALBUMS"), default=True),
        enable_google_rss=_parse_bool(os.getenv("ENABLE_GOOGLE_RSS"), default=True),
        request_timeout=max(5, int(os.getenv("REQUEST_TIMEOUT", "15"))),
        request_delay=max(0.0, float(os.getenv("REQUEST_DELAY", "0.35"))),
    )


def load_artists(
    include_all: bool = False,
    artist_filter: str | None = None,
    artists_file: Path = ARTISTS_FILE,
) -> List[Artist]:
    with artists_file.open("r", encoding="utf-8") as f:
        raw = json.load(f)

    artists: List[Artist] = []
    needle = artist_filter.strip().lower() if artist_filter else None

    for item in raw.get("artists", []):
        artist = Artist(
            name=item["name"],
            genre=item.get("genre", "Jazz"),
            aliases=list(item.get("aliases", [])),
            core=bool(item.get("core", True)),
            enabled=bool(item.get("enabled", True)),
            tour_url=str(item.get("tour_url", "")).strip(),
        )
        if needle:
            searchable = [artist.name.lower(), *(a.lower() for a in artist.aliases)]
            if not any(needle in term for term in searchable):
                continue
            artists.append(artist)
        elif include_all or artist.enabled:
            artists.append(artist)

    return artists
