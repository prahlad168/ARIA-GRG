"""Dynamic Expert Registration — owner-driven specialist creation via chat.

Allows the owner to register new experts by pasting expert definitions.
All imported content is treated as untrusted data and sanitized.
Registered experts are stored in aria/dynamic_experts.json (separate from
the AO path-only manifest) and merged at runtime.

Fail-soft: any error returns a result dict with success=False, never crashes.
"""
from __future__ import annotations

import json
import os
import re
from typing import Optional

from aria import config as _config
from aria import expert_library as _expert_lib

_DYNAMIC_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "dynamic_experts.json"
)

_MAX_DEFINITION_CHARS = 8000
_MAX_OVERLAY_CHARS = 4096

_REQUIRED_FIELDS = ["name", "role", "expertise", "responsibilities", "instructions", "keywords"]


def _load_dynamic() -> dict:
    """Load dynamic experts dict. Fail-soft."""
    try:
        if not os.path.isfile(_DYNAMIC_PATH):
            return {}
        with open(_DYNAMIC_PATH, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("experts"), dict):
            return data["experts"]
        return {}
    except Exception as exc:
        _config.add_log(f"[expert_registration] load failed: {_config.redact(str(exc))}")
        return {}


def _save_dynamic(experts: dict) -> bool:
    """Save dynamic experts dict. Returns True on success."""
    try:
        data = {"version": 1, "experts": experts}
        with open(_DYNAMIC_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True
    except Exception as exc:
        _config.add_log(f"[expert_registration] save failed: {_config.redact(str(exc))}")
        return False


def _slugify(name: str) -> str:
    """Convert expert name to slug."""
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return slug[:60] if slug else ""


def _validate_definition(definition: str) -> tuple:
    """Validate and parse a pasted expert definition.

    Returns (slug, parsed_dict, error_message).
    """
    if not definition or not isinstance(definition, str):
        return "", None, "Definisi kosong."
    if len(definition) > _MAX_DEFINITION_CHARS:
        return "", None, f"Definisi terlalu panjang (maks {_MAX_DEFINITION_CHARS} karakter)."

    # Extract fields from simple key: value format or markdown.
    parsed = {}
    # Try to extract name from first heading or "name:" line.
    name_match = re.search(r"(?im)^name:\s*(.+)$", definition)
    if name_match:
        parsed["name"] = name_match.group(1).strip()
    else:
        # Try markdown heading.
        heading = re.search(r"(?m)^#\s+(.+)$", definition)
        if heading:
            parsed["name"] = heading.group(1).strip()
        else:
            # Use first non-empty line as name.
            for line in definition.split("\n"):
                if line.strip():
                    parsed["name"] = line.strip()[:80]
                    break

    # Extract other fields.
    for field in ["role", "expertise", "responsibilities", "instructions"]:
        m = re.search(r"(?im)^" + field + r":\s*(.+?)(?=\n\w+:|\Z)", definition, re.DOTALL)
        if m:
            parsed[field] = m.group(1).strip()

    # Keywords.
    kw_match = re.search(r"(?im)^keywords?:\s*(.+)$", definition)
    if kw_match:
        parsed["keywords"] = [k.strip() for k in kw_match.group(1).split(",") if k.strip()]
    else:
        parsed["keywords"] = []

    # Instructions fallback: use full body if no instructions field.
    if "instructions" not in parsed:
        parsed["instructions"] = definition

    if not parsed.get("name"):
        return "", None, "Nama expert tidak ditemukan."

    slug = _slugify(parsed["name"])
    if not slug:
        return "", None, "Nama expert tidak valid."

    # Check for injection in the definition.
    for pattern in _expert_lib._INJECTION_PATTERNS:
        if pattern.search(definition):
            return "", None, "Definisi mengandung pola injeksi yang ditolak."

    # Check for tool grants.
    for pattern in _expert_lib._TOOL_GRANT_PATTERNS:
        if pattern.search(definition):
            return "", None, "Definisi mengandung pemberian izin tool yang ditolak."

    return slug, parsed, ""


def register_expert(definition: str) -> dict:
    """Register a new expert from a pasted definition.

    Returns {"success": bool, "slug": str, "name": str, "message": str}.
    """
    slug, parsed, error = _validate_definition(definition)
    if error:
        return {"success": False, "slug": slug, "name": "", "message": error}

    name = parsed.get("name", slug)
    # Sanitize the overlay text.
    body = parsed.get("instructions", definition)
    sanitized = _expert_lib._sanitize(body, slug)
    if not sanitized:
        return {"success": False, "slug": slug, "name": name,
                "message": "Sanitasi gagal — definisi tidak aman."}

    truncated = _expert_lib._truncate(sanitized)

    # Check duplicate.
    experts = _load_dynamic()
    if slug in experts:
        return {"success": False, "slug": slug, "name": name,
                "message": f"Expert '{name}' sudah terdaftar. Gunakan 'update' untuk memperbarui."}

    # Also check AO manifest.
    if _expert_lib.is_approved(slug):
        return {"success": False, "slug": slug, "name": name,
                "message": f"Expert '{name}' sudah ada di library bawaan."}

    experts[slug] = {
        "name": name,
        "role": parsed.get("role", ""),
        "expertise": parsed.get("expertise", ""),
        "responsibilities": parsed.get("responsibilities", ""),
        "overlay": truncated,
        "keywords": parsed.get("keywords", []),
        "approved_at": "dynamic",
    }

    if not _save_dynamic(experts):
        return {"success": False, "slug": slug, "name": name,
                "message": "Gagal menyimpan. Coba lagi."}

    # Register keywords in selector.
    if parsed.get("keywords"):
        from aria import expert_selector as _sel
        for kw in parsed["keywords"]:
            kw_lower = kw.lower().strip()
            if kw_lower:
                if kw_lower not in _sel._KEYWORD_MAP:
                    _sel._KEYWORD_MAP[kw_lower] = set()
                _sel._KEYWORD_MAP[kw_lower].add(slug)

    # Invalidate cache.
    _expert_lib._CACHE.pop(slug, None)

    return {"success": True, "slug": slug, "name": name,
            "message": f"Expert '{name}' berhasil didaftarkan."}


def update_expert(slug: str, definition: str) -> dict:
    """Update an existing dynamic expert. Requires confirmation."""
    experts = _load_dynamic()
    if slug not in experts:
        return {"success": False, "slug": slug, "name": "", "message": "Expert tidak ditemukan."}

    old_name = experts[slug].get("name", slug)
    slug2, parsed, error = _validate_definition(definition)
    if error:
        return {"success": False, "slug": slug, "name": old_name, "message": error}

    name = parsed.get("name", old_name)
    body = parsed.get("instructions", definition)
    sanitized = _expert_lib._sanitize(body, slug)
    if not sanitized:
        return {"success": False, "slug": slug, "name": name, "message": "Sanitasi gagal."}

    truncated = _expert_lib._truncate(sanitized)
    experts[slug] = {
        "name": name,
        "role": parsed.get("role", experts[slug].get("role", "")),
        "expertise": parsed.get("expertise", experts[slug].get("expertise", "")),
        "responsibilities": parsed.get("responsibilities", experts[slug].get("responsibilities", "")),
        "overlay": truncated,
        "keywords": parsed.get("keywords", experts[slug].get("keywords", [])),
        "approved_at": "dynamic",
    }

    if not _save_dynamic(experts):
        return {"success": False, "slug": slug, "name": name, "message": "Gagal menyimpan."}

    _expert_lib._CACHE.pop(slug, None)
    return {"success": True, "slug": slug, "name": name, "message": f"Expert '{name}' berhasil diperbarui."}


def remove_expert(slug: str) -> dict:
    """Remove a dynamic expert. Requires owner confirmation."""
    experts = _load_dynamic()
    if slug not in experts:
        return {"success": False, "slug": slug, "name": "", "message": "Expert tidak ditemukan."}

    name = experts[slug].get("name", slug)
    del experts[slug]

    if not _save_dynamic(experts):
        return {"success": False, "slug": slug, "name": name, "message": "Gagal menyimpan."}

    # Remove from selector keywords.
    try:
        from aria import expert_selector as _sel
        for kw, slugs in list(_sel._KEYWORD_MAP.items()):
            slugs.discard(slug)
            if not slugs:
                del _sel._KEYWORD_MAP[kw]
    except Exception:
        pass

    _expert_lib._CACHE.pop(slug, None)
    return {"success": True, "slug": slug, "name": name, "message": f"Expert '{name}' berhasil dihapus."}


def list_dynamic_experts() -> list:
    """Return list of dynamic expert slugs."""
    return sorted(_load_dynamic().keys())


def get_dynamic_overlay(slug: str) -> str:
    """Return the sanitized overlay for a dynamic expert, or ''."""
    experts = _load_dynamic()
    entry = experts.get(slug)
    if not entry:
        return ""
    overlay = entry.get("overlay", "")
    if not overlay:
        return ""
    # Re-sanitize on read (defense in depth).
    sanitized = _expert_lib._sanitize(overlay, slug)
    if not sanitized:
        return ""
    return _expert_lib._truncate(sanitized)
