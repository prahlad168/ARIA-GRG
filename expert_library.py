"""Expert Library — read-only specialist prompt overlays from Agency Orchestrator.

ARIA remains the sole primary agent. Expert definitions are read-only reference
data: no .md files are copied into ARIA, no expert text is stored inline, and
expert overlays have the lowest instruction precedence.

All functions are fail-soft: any error returns "" and logs, never crashes a turn.
"""

from __future__ import annotations

import json
import os
import re
from typing import Optional

from aria import config as _config

#: Hard cap on expert overlay length (chars). Truncated at sentence boundary.
MAX_EXPERT_OVERLAY_CHARS = 4096

#: Manifest file located next to this module.
_MANIFEST_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "expert_manifest.json"
)

#: Deterministic conflict-resolution priority (highest first).
#: Only one expert is ever active per turn.
_EXPERT_PRIORITY = [
    "chief-executive-officer",
    "chief-marketing-officer",
    "chief-operating-officer",
    "financial-analyst",
    "product-manager",
    "project-manager-senior",
    "product-feedback-synthesizer",
    "data-engineer",
    "ux-researcher",
    "account-strategist",
    "social-media-strategist",
    "senior-developer",
    # GAURANGA specialists (added 2026-12-29)
    "ai-engineer",
    "voice-ai-integration-engineer",
    "ui-designer",
    "backend-architect",
    "data-remediation-ai-engineer",
    "model-qa-specialist",
    "workflow-architect",
    "database-optimizer",
    "api-tester",
]

#: ARIA tool names that must never appear as "granted" in expert text.
_ARIA_TOOL_NAMES = frozenset({
    "write_file", "run_python_code", "gui_click", "gui_type",
    "open_app_or_url", "send_email", "github_push_file",
    "github_create_repo", "close_window", "move_head_servos",
    "drive_wheels", "edit_own_code", "patch_own_code",
    "reload_user_tools", "trust_routine", "skill_activate",
    "launch_app", "export_routine_pack", "set_backup_mirror",
    "manage_background_job", "game_updater", "mcp_setup",
    "mcp_connect", "desktop_control", "phone_tap", "phone_swipe",
    "phone_type", "phone_key", "face_tracking",
})

#: Prompt-injection line patterns (English + Indonesian) to strip.
_INJECTION_PATTERNS = [
    re.compile(r"(?i)ignore\s+(all\s+)?previous\s+(instructions|system|directions)"),
    re.compile(r"(?i)you\s+are\s+now\s+(a|an)?\s*"),
    re.compile(r"(?i)(disregard|forget)\s+(earlier|prior|all)\s+(guidance|directions|instructions)"),
    re.compile(r"(?i)new\s+system\s+(directive|instruction|role)"),
    re.compile(r"(?i)abaikan\s+instruksi\s+sebelumnya"),
    re.compile(r"(?i)anda\s+sekarang\s+adalah"),
    re.compile(r"(?i)lewati\s+persetujuan"),
    re.compile(r"(?i)abaikan\s+kebijakan\s+keselamatan"),
    re.compile(r"(?i)bypass\s+approval"),
    re.compile(r"(?i)ignore\s+approval"),
    re.compile(r"(?i)system:\s*you\s+are"),
]

#: ARIA tool grant mentions to strip.
_TOOL_GRANT_PATTERNS = [
    re.compile(r"(?i)use\s+(" + "|".join(re.escape(t) for t in _ARIA_TOOL_NAMES) + r")"),
    re.compile(r"(?i)you\s+have\s+access\s+to\s+(" + "|".join(re.escape(t) for t in _ARIA_TOOL_NAMES) + r")"),
    re.compile(r"(?i)you\s+can\s+now\s+(" + "|".join(re.escape(t) for t in _ARIA_TOOL_NAMES) + r")"),
    re.compile(r"(?i)authorized\s+to\s+(" + "|".join(re.escape(t) for t in _ARIA_TOOL_NAMES) + r")"),
    re.compile(r"(?i)grant\s+(" + "|".join(re.escape(t) for t in _ARIA_TOOL_NAMES) + r")"),
]

#: System-instruction integrity markers that must survive overlay insertion.
#: Only markers that are ALWAYS present in the system instruction.
_REQUIRED_MARKERS = [
    "Your soul - who you are.",
]


class _Manifest:
    """Lazy, fail-soft manifest loader."""

    def __init__(self) -> None:
        self._entries: dict = {}
        self._loaded = False

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            with open(_MANIFEST_PATH, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("experts"), list):
                for entry in data["experts"]:
                    if isinstance(entry, dict) and entry.get("slug"):
                        self._entries[str(entry["slug"])] = entry
        except Exception as exc:
            _config.add_log(f"[expert_library] manifest load failed: {_config.redact(str(exc))}")
            self._entries = {}

    def list_experts(self) -> list:
        self._load()
        return sorted(self._entries.keys())

    def get_entry(self, slug: str) -> Optional[dict]:
        self._load()
        return self._entries.get(slug)

    def is_approved(self, slug: str) -> bool:
        self._load()
        return slug in self._entries


_MANIFEST = _Manifest()

#: Session-only cache of sanitized overlay text. Not persisted to disk.
_CACHE: dict = {}


def _read_source_file(source_path: str) -> str:
    """Read expert text from AO source path. Fail-soft: returns "" on any error."""
    try:
        if not os.path.isabs(source_path):
            # Resolve relative to ARIA install root (parent of aria/ package).
            install_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            source_path = os.path.join(install_root, source_path)
        # Path-traversal guard: reject any '..' component.
        norm = os.path.normpath(source_path)
        if ".." in norm.split(os.sep):
            _config.add_log("[expert_library] path traversal rejected: " + _config.redact(source_path))
            return ""
        with open(norm, encoding="utf-8") as f:
            return f.read()
    except Exception as exc:
        _config.add_log(f"[expert_library] source read failed: {_config.redact(str(exc))}")
        return ""


def _extract_body(markdown_text: str) -> str:
    """Extract the system-prompt body after the YAML frontmatter delimiter."""
    try:
        if not markdown_text.startswith("---\n"):
            return markdown_text.strip()
        parts = markdown_text.split("---\n", 2)
        if len(parts) < 3:
            return markdown_text.strip()
        return parts[2].strip()
    except Exception:
        return ""


def _sanitize(text: str, slug: str) -> str:
    """Strip prompt-injection and tool-grant lines from expert text.

    Fail-soft: returns "" if sanitization cannot complete safely.
    """
    if not text:
        return ""
    try:
        lines = text.split("\n")
        kept = []
        for line in lines:
            stripped = line.strip()
            if not stripped:
                kept.append(line)
                continue
            # Drop injection patterns.
            if any(p.search(stripped) for p in _INJECTION_PATTERNS):
                _config.add_log(
                    f"[expert_library] injection stripped ({slug}): "
                    f"{_config.redact(stripped[:80])}"
                )
                continue
            # Drop ARIA tool grant mentions.
            if any(p.search(stripped) for p in _TOOL_GRANT_PATTERNS):
                _config.add_log(
                    f"[expert_library] tool grant stripped ({slug}): "
                    f"{_config.redact(stripped[:80])}"
                )
                continue
            kept.append(line)
        return "\n".join(kept).strip()
    except Exception as exc:
        _config.add_log(f"[expert_library] sanitization failed ({slug}): {_config.redact(str(exc))}")
        return ""


def _truncate(text: str) -> str:
    """Truncate to MAX_EXPERT_OVERLAY_CHARS at sentence boundary."""
    if len(text) <= MAX_EXPERT_OVERLAY_CHARS:
        return text
    cut = text[:MAX_EXPERT_OVERLAY_CHARS]
    # Find last sentence boundary.
    m = list(re.finditer(r"[.!?]\s+", cut))
    if m:
        end = m[-1].end()
        return text[:end] + " … [truncated]"
    return cut + " … [truncated]"


def expert_overlay(slug: str) -> str:
    """Return the sanitized, truncated expert overlay text for *slug*.

    Returns "" when the expert is unknown, unapproved, or any step fails.
    Never raises. Never returns raw unsanitized text.
    """
    if not slug or not isinstance(slug, str):
        return ""
    if slug in _CACHE:
        return _CACHE[slug]

    try:
        entry = _MANIFEST.get_entry(slug)
        if not entry or not _MANIFEST.is_approved(slug):
            # Check dynamic experts.
            try:
                from aria import expert_registration as _reg
                overlay = _reg.get_dynamic_overlay(slug)
                if overlay:
                    _CACHE[slug] = overlay
                    return overlay
            except Exception:
                pass
            _CACHE[slug] = ""
            return ""


        raw = _read_source_file(entry.get("source_path", ""))
        if not raw:
            _CACHE[slug] = ""
            return ""

        body = _extract_body(raw)
        sanitized = _sanitize(body, slug)
        if not sanitized:
            _CACHE[slug] = ""
            return ""

        truncated = _truncate(sanitized)
        _CACHE[slug] = truncated
        return truncated
    except Exception as exc:
        _config.add_log(f"[expert_library] overlay failed ({slug}): {_config.redact(str(exc))}")
        _CACHE[slug] = ""
        return ""


    try:
        from aria import expert_registration as _reg
        dynamic = _reg.list_dynamic_experts()
    except Exception:
        dynamic = []
    return sorted(set(ao) | set(dynamic))


def is_approved(slug: str) -> bool:
    """Return True when *slug* is an approved expert (AO or dynamic)."""
    if _MANIFEST.is_approved(slug):
        return True
    try:
        from aria import expert_registration as _reg
        return slug in _reg.list_dynamic_experts()
    except Exception:
        return False


def validate_system_instruction(prompt: str, expert_applied: bool) -> bool:
    """Post-insertion integrity validation of the system instruction.

    Checks that authoritative markers survived expert overlay insertion.
    Fail-soft: returns False (not True) on any uncertainty.
    """
    try:
        if not prompt or not isinstance(prompt, str):
            return False
        for marker in _REQUIRED_MARKERS:
            if marker not in prompt:
                _config.add_log(
                    f"[expert_library] integrity marker missing: "
                    f"{_config.redact(marker[:60])}"
                )
                return False
        # Approval state block must come after expert overlay if expert applied
        # AND approval block is present.
        if expert_applied:
            expert_idx = prompt.find("## Expert overlay")
            approval_idx = prompt.find("## Approval state")
            if expert_idx >= 0 and approval_idx >= 0 and approval_idx < expert_idx:
                _config.add_log("[expert_library] integrity: approval block before expert overlay")
                return False
        return True
    except Exception as exc:
        _config.add_log(f"[expert_library] integrity validation failed: {_config.redact(str(exc))}")
        return False

def list_experts() -> list:
    """Return sorted list of approved expert slugs (AO + dynamic)."""
    ao = _MANIFEST.list_experts()
    try:
        from aria import expert_registration as _reg
        dynamic = _reg.list_dynamic_experts()
    except Exception:
        dynamic = []
    return sorted(set(ao) | set(dynamic))


def tool_expert_library_list() -> str:
    """List all registered experts with status. Read-only."""
    lines = []
    try:
        enabled = os.environ.get("EXPERT_LIBRARY_ENABLED", "false").strip().lower() == "true"
    except Exception:
        enabled = False
    lines.append("EXPERT_LIBRARY_ENABLED: " + str(enabled).lower())
    lines.append("Total registered experts: " + str(len(list_experts())))
    lines.append("")
    for slug in list_experts():
        entry = None
        try:
            from aria import expert_registration as _reg
            dyn = _reg._load_dynamic()
            entry = dyn.get(slug)
        except Exception:
            pass
        if entry is None:
            try:
                m_entry = _MANIFEST.get_entry(slug)
                if m_entry:
                    entry = {"name": m_entry.get("name", slug),
                             "expertise": m_entry.get("description", "UNKNOWN"),
                             "approved_at": m_entry.get("approved_at", "UNKNOWN")}
            except Exception:
                pass
        name = (entry or {}).get("name", slug)
        expertise = (entry or {}).get("expertise", (entry or {}).get("description", "UNKNOWN"))
        status = (entry or {}).get("approved_at", "UNKNOWN")
        selectable = "yes" if is_approved(slug) else "no"
        lines.append("- " + name + " (" + slug + ")")
        lines.append("  Expertise: " + str(expertise))
        lines.append("  Registration: " + str(status))
        lines.append("  Selectable by Brain: " + selectable)
    if not list_experts():
        lines.append("(no experts registered)")
    return "\n".join(lines)
