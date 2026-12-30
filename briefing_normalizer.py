"""Isolated Indonesian briefing normalisation using the existing provider chain.

This module is deliberately standalone: it does not touch the dashboard, TTS,
or briefing pipeline. Callers may opt in later.
"""
from __future__ import annotations

import time
from typing import Optional

_FAILURE_NOTICE = "Berita tidak dapat diterjemahkan saat ini."

_SYSTEM_INSTRUCTION = (
    "You are a normaliser. Rewrite the given briefing text in Bahasa Indonesia. "
    "Preserve all facts, names, locations, numbers, dates, and units exactly. "
    "Do not add, remove, or invent information. Return only the normalised text."
)


def _extract_text(response) -> str:
    if not isinstance(response, dict):
        return ""
    try:
        parts = response["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError, TypeError):
        return ""
    out = []
    for part in parts or []:
        if isinstance(part, dict) and isinstance(part.get("text"), str):
            out.append(part["text"])
    return "\n".join(out).strip()


def normalize_briefing_to_indonesian(text: str, *, deadline_s: float = 15.0) -> str:
    """Return *text* rewritten in Bahasa Indonesia, or a failure notice."""
    src = (text or "").strip()
    if not src:
        return _FAILURE_NOTICE
    try:
        from aria.agent import providers as _providers
        deadline = time.monotonic() + float(deadline_s)
        response = _providers.provider_call(
            _SYSTEM_INSTRUCTION,
            [{"role": "user", "parts": [{"text": src}]}],
            deadline=deadline,
        )
    except Exception:
        return _FAILURE_NOTICE
    result = _extract_text(response)
    if not result:
        return _FAILURE_NOTICE
    return result
