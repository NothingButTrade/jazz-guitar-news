"""Lightweight Gemini token usage logger (JSONL + standardized log line)."""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

KST = timezone(timedelta(hours=9))
_LOCK = threading.Lock()
_DEFAULT_LOG_PATH = Path(__file__).resolve().parent.parent / "data" / "token_usage.jsonl"

logger = logging.getLogger(__name__)


def _to_int(val: Any) -> int:
    try:
        return int(val or 0)
    except (TypeError, ValueError):
        return 0


def extract_usage_from_rest(data: dict[str, Any] | None) -> dict[str, int]:
    """Extract normalized token counts from Gemini REST API JSON response."""
    if not isinstance(data, dict):
        return {"prompt_tokens": 0, "candidates_tokens": 0, "thoughts_tokens": 0, "cached_tokens": 0, "total_tokens": 0}

    meta = data.get("usageMetadata") or data.get("usage_metadata") or {}
    if not isinstance(meta, dict):
        meta = {}

    prompt = _to_int(meta.get("promptTokenCount") or meta.get("prompt_token_count"))
    candidates = _to_int(meta.get("candidatesTokenCount") or meta.get("candidates_token_count"))
    thoughts = _to_int(meta.get("thoughtsTokenCount") or meta.get("thoughts_token_count"))
    cached = _to_int(meta.get("cachedContentTokenCount") or meta.get("cached_content_token_count"))
    total = _to_int(meta.get("totalTokenCount") or meta.get("total_token_count"))
    if total == 0:
        total = prompt + candidates + thoughts

    return {
        "prompt_tokens": prompt,
        "candidates_tokens": candidates,
        "thoughts_tokens": thoughts,
        "cached_tokens": cached,
        "total_tokens": total,
    }


def record_token_usage(
    *,
    project: str,
    stage: str,
    model: str,
    usage: dict[str, int],
    input_mode: str = "text",
    log_path: Path | None = None,
) -> dict[str, Any]:
    """Append one JSONL usage record and emit a standardized [TOKEN_USAGE] log line."""
    now = datetime.now(KST)
    iso = now.isocalendar()
    entry: dict[str, Any] = {
        "ts": now.isoformat(timespec="seconds"),
        "week": f"{iso.year}-W{iso.week:02d}",
        "project": project,
        "stage": stage,
        "model": model,
        "input_mode": input_mode,
        "prompt_tokens": _to_int(usage.get("prompt_tokens")),
        "candidates_tokens": _to_int(usage.get("candidates_tokens")),
        "thoughts_tokens": _to_int(usage.get("thoughts_tokens")),
        "cached_tokens": _to_int(usage.get("cached_tokens")),
        "total_tokens": _to_int(usage.get("total_tokens")),
    }
    logger.info(
        "[TOKEN_USAGE] project=%s week=%s stage=%s model=%s mode=%s "
        "prompt=%d candidates=%d thoughts=%d cached=%d total=%d",
        project,
        entry["week"],
        stage,
        model,
        input_mode,
        entry["prompt_tokens"],
        entry["candidates_tokens"],
        entry["thoughts_tokens"],
        entry["cached_tokens"],
        entry["total_tokens"],
    )
    target = log_path or _DEFAULT_LOG_PATH
    try:
        with _LOCK:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass
    return entry
