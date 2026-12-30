"""Owner understanding helpers for ARIA.

Reuses the existing memory/spine/project architecture. No new memory store.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from aria import memory, workspaces


def _spine_tail(n: int = 40) -> List[Dict[str, Any]]:
    return memory._spine_tail(n)


def current_instruction(text: str) -> str:
    return (text or "").strip()


def approval_boundary_requested(text: str) -> bool:
    t = (text or "").lower()
    keys = ("jangan", "before", "setujui", "approve", "approval", "confirm")
    return any(k in t for k in keys) and ("setujui" in t or "approve" in t or "approval" in t or "confirm" in t)


def identify_objective(text: str) -> str:
    t = (text or "").lower()
    if "memahami" in t or "understand" in t:
        return "build owner understanding capability"
    if "lanjutkan" in t or "continue" in t:
        return "resume active project"
    return text.strip()


def next_unfinished_task() -> Optional[str]:
    # reuse mission/task journal via spine events
    events = _spine_tail(80)
    for e in reversed(events):
        if e.get("type") == "task" and e.get("status") in ("blocked", "pending", "in_progress"):
            return e.get("title") or e.get("task")
    return None


def active_project_context() -> Dict[str, Any]:
    try:
        return {"workspace": workspaces.current() if hasattr(workspaces, "current") else None}
    except Exception:
        return {}


def relevant_memory(query: str, limit: int = 5) -> List[Dict[str, Any]]:
    # reuse memory search if available
    try:
        return memory.search_memory(query, limit=limit) if hasattr(memory, "search_memory") else []
    except Exception:
        return []


def language_preference() -> str:
    """Read the persisted owner language preference (default 'id')."""
    try:
        lang = memory.memory_get("preference", "user_language")
        if lang in ("id", "en"):
            return lang
    except Exception:
        pass
    return "id"


def prioritize(owner_text: str) -> Dict[str, Any]:
    """Return prioritized context per hierarchy."""
    obj = identify_objective(owner_text)
    ctx = {
        "instruction": current_instruction(owner_text),
        "objective": obj,
        "approval_boundary": approval_boundary_requested(owner_text),
        "active_project": active_project_context(),
        "next_task": next_unfinished_task(),
        "memory": relevant_memory(owner_text),
        "history": _spine_tail(10),
        "language": language_preference(),
    }
    # never let inferred assumptions override explicit instruction
    ctx["final_instruction"] = ctx["instruction"]
    return ctx


def correct_interpretation(previous: str, correction: str) -> Dict[str, str]:
    return {"previous": previous, "corrected": correction, "rule": "owner correction is standing law"}


def detect_missing(text: str, required: List[str]) -> List[str]:
    t = (text or "").lower()
    return [r for r in required if r.lower() not in t]


def build_implementation_proposal(objective: str) -> str:
    return ("Implement owner-understanding module reusing memory/spine/project context; "
            "add prioritize() API and tests; no new memory store.")
