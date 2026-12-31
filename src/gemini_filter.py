"""Uses Gemini 2.5 Flash (REST API) to verify relevance and translate/summarize news into Korean."""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import List, Sequence

import requests

from .collector import NewsItem
from .token_tracker import extract_usage_from_rest, record_token_usage

logger = logging.getLogger(__name__)

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
KST = timezone(timedelta(hours=9))


def _build_prompt(items: Sequence[NewsItem]) -> str:
    today_str = datetime.now(KST).strftime("%Y-%m-%d")
    candidates = [
        {
            "id": idx,
            "artist": item.artist,
            "genre": item.genre,
            "source": item.source,
            "category": item.category,
            "date": item.published_at.astimezone(KST).strftime("%Y-%m-%d"),
            "title": item.title,
            "summary": (item.summary or "")[:240],
        }
        for idx, item in enumerate(items)
    ]

    return (
        f"오늘은 {today_str} (한국시간)입니다.\n"
        "당신은 재즈·퓨전·펑크·블루스 기타리스트 소식 큐레이터입니다.\n"
        "아래 후보 목록을 항목별로 검증하고 한국어로 간결하게 다듬어 주세요.\n\n"
        "검증 기준:\n"
        "1. keep=true 조건:\n"
        "   - 실제로 해당 기타리스트(artist 필드)와 직접 관련된 음악/공연/앨범/인터뷰 소식일 것.\n"
        "   - Google News 등 뉴스 기사의 공연 소식은 '예정된 공연·투어·티켓 오픈·페스티벌 발표' 위주로 유지.\n"
        "   - 공식 홈페이지(공식 홈페이지) 미래 일정과 Apple Music / iTunes 신보/발매 예정 항목은 명백한 오탐이 아니면 유지.\n"
        "2. keep=false 조건:\n"
        "   - 동명이인, 무관한 일반 단어/단체(예: 밴드와 무관한 단어), 기타리스트와 상관없는 기사.\n"
        "   - 이미 끝난 과거 공연의 후기/리뷰/회고/부고/추모 기사.\n"
        "3. title_ko: 자연스럽고 짧은 한국어 제목(아티스트명·앨범명·공연장/도시는 정확히 표기, 최대 70자).\n"
        "4. note_ko: 일정/장소/발매 정보 등 1줄 핵심 보조 설명(제목과 중복되면 빈 문자열).\n"
        "5. reason: keep=false일 때 제외 사유(한국어 짧게), true면 빈 문자열.\n\n"
        "반드시 아래 JSON 배열만 반환하세요:\n"
        '[{"id": 0, "keep": true, "title_ko": "...", "note_ko": "...", "reason": ""}]\n\n'
        f"후보 목록:\n{json.dumps(candidates, ensure_ascii=False)}"
    )


def _extract_json_array(text: str) -> list[dict] | None:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = [ln for ln in cleaned.splitlines() if not ln.strip().startswith("```")]
        cleaned = "\n".join(lines).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, list):
            return parsed
    except json.JSONDecodeError:
        pass
    return None


def apply_gemini_decisions(
    items: Sequence[NewsItem],
    decisions: list[dict],
) -> tuple[List[NewsItem], List[NewsItem]]:
    """Returns (kept_items, dropped_items)."""
    by_id: dict[int, dict] = {}
    for entry in decisions:
        if isinstance(entry, dict) and isinstance(entry.get("id"), int):
            by_id[entry["id"]] = entry

    kept: List[NewsItem] = []
    dropped: List[NewsItem] = []

    for idx, item in enumerate(items):
        decision = by_id.get(idx)
        if decision is None:
            # 모델 응답에 누락된 항목은 안전하게 유지
            kept.append(item)
            continue

        if not bool(decision.get("keep", True)):
            reason = str(decision.get("reason", "")).strip() or "관련성/최신성 부족"
            logger.info("[Gemini 제외] %s | %s (%s)", item.artist, item.title, reason)
            dropped.append(item)
            continue

        title_ko = str(decision.get("title_ko", "")).strip() or item.title
        note_ko = str(decision.get("note_ko", "")).strip()
        kept.append(replace(item, title=title_ko, note=note_ko))

    return kept, dropped


def filter_and_translate_with_gemini(
    items: Sequence[NewsItem],
    api_key: str,
    model: str = "gemini-2.5-flash",
    timeout: int = 30,
) -> tuple[List[NewsItem], List[NewsItem]]:
    """Verifies relevance & translates unseen items via Gemini 2.5 Flash.

    Returns (kept_items, dropped_items). Falls back to keeping originals on error.
    """
    item_list = list(items)
    if not item_list:
        return [], []
    if not api_key:
        logger.info("GEMINI_API_KEY가 없어 Gemini 검증/번역을 건너뜁니다.")
        return item_list, []

    url = f"{GEMINI_API_BASE}/{model}:generateContent"
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
    }
    body = {
        "contents": [{"parts": [{"text": _build_prompt(item_list)}]}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    try:
        response = requests.post(url, headers=headers, json=body, timeout=timeout)
        if not response.ok:
            detail = ""
            try:
                detail = str(response.json().get("error", {}).get("message", ""))
            except ValueError:
                detail = response.text[:250]
            logger.warning(
                "Gemini API HTTP %s 오류 (%s) — 원본 항목으로 계속 진행합니다: %s",
                response.status_code,
                model,
                detail or "상세 메시지 없음",
            )
            return item_list, []

        data = response.json()
        record_token_usage(
            project="jazz-guitar-news",
            stage="filter_and_translate",
            model=model,
            usage=extract_usage_from_rest(data),
            input_mode="text",
        )
        text = (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
        )
    except (requests.RequestException, ValueError, IndexError, KeyError) as exc:
        logger.warning("Gemini API 호출 실패 (%s) — 원본 항목으로 계속 진행합니다: %s", model, exc)
        return item_list, []

    decisions = _extract_json_array(text)
    if decisions is None:
        logger.warning("Gemini 응답 JSON 파싱 실패 — 원본 항목으로 계속 진행합니다.")
        return item_list, []

    return apply_gemini_decisions(item_list, decisions)
