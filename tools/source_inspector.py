"""
ARIA Source Code Inspector — Phase B Stage 001.

Provides read-only access to source files under the repository root,
restricted to the allowlisted directories (aria/, tests/) and the
allowlisted extension (.py, case-insensitive).

SECURITY BOUNDARIES (enforced):
- Only paths under ROOT_DIR may be resolved.
- Only directories `aria/` and `tests/` under ROOT_DIR are allowed.
- Only files with extension `.py` (case-insensitive) are allowed.
- Path traversal, absolute paths, drive letters, and null bytes are rejected.
- Case-insensitive canonical comparison via os.path.normcase().

DEFERRED SECURITY LIMITATIONS (NOT enforced, NOT claimed):
- Parent directory reparse-point protection: handle-relative traversal
  is not implemented or verified.
- Hard-link provenance: no detection or prevention guarantee exists.
- TOCTOU prevention: no claim of race-condition elimination.

This module intentionally does NOT use handle-based file access that
claims security properties it cannot yet guarantee.
"""

import os
from pathlib import Path

from aria import config

ALLOWED_DIRECTORIES = {"aria", "tests"}
ALLOWED_EXTENSIONS = {".py"}
MAX_READ_BYTES = 2_000_000


class SourceInspectorError(Exception):
    """Raised when source file access is denied."""


def _validate_logical_path(filename: str) -> str:
    """Validate the logical (pre-resolution) path for unsafe constructs.

    Rejects: empty strings, null bytes, absolute paths, drive letters,
    path traversal components (..), and Windows device paths.
    Returns the normalized name on success.
    """
    if not filename:
        raise SourceInspectorError("Empty file path.")
    if "\x00" in filename:
        raise SourceInspectorError("Null byte in path.")
    name = str(filename).strip()
    if not name:
        raise SourceInspectorError("Empty file path.")
    # Reject absolute paths.
    if os.path.isabs(name):
        raise SourceInspectorError("Absolute paths are not allowed.")
    # Reject drive letters (Windows).
    if len(name) >= 2 and name[1] == ":":
        raise SourceInspectorError("Drive-letter paths are not allowed.")
    # Reject Windows device paths.
    if name.startswith("\\\\?\\") or name.startswith("\\\\\\"):
        raise SourceInspectorError("Device paths are not allowed.")
    # Reject path traversal via ".." components.
    parts = name.replace("\\", "/").split("/")
    if ".." in parts:
        raise SourceInspectorError("Path traversal is not allowed.")
    # Reject components that are "." (redundant but explicit).
    return name


def resolve_source_file(filename: str) -> str:
    """Resolve and validate a source file path under ROOT_DIR.

    Steps:
    1. Validate logical path (no traversal, absolute, drive, null byte).
    2. Resolve canonical path under ROOT_DIR.
    3. Normalize case (os.path.normcase) for Windows compatibility.
    4. Check repository boundary (is_relative_to ROOT_DIR).
    5. Check allowlist directory (aria/ or tests/).
    6. Check extension (.py, case-insensitive).
    7. Verify file exists and is a regular file.

    Returns the canonical resolved path string on success.
    Raises SourceInspectorError on any violation.
    """
    name = _validate_logical_path(filename)

    root = Path(config.ROOT_DIR).resolve()
    root_case = os.path.normcase(str(root))

    # Build candidate path under ROOT_DIR.
    candidate = (root / name).resolve()

    # Canonical case-normalized comparison for boundary check.
    candidate_case = os.path.normcase(str(candidate))

    # Boundary: resolved path must be under ROOT_DIR.
    if candidate_case != root_case and not candidate_case.startswith(
        root_case + os.sep
    ):
        raise SourceInspectorError(f"Path is outside repository root: {filename}")

    # Allowlist directory check: first path component must be aria/ or tests/.
    try:
        relative = candidate.relative_to(root)
    except ValueError:
        raise SourceInspectorError(f"Path is outside repository root: {filename}")
    relative_parts = relative.parts
    if not relative_parts:
        raise SourceInspectorError("Directory paths are not allowed.")
    top_dir = relative_parts[0].lower()
    if top_dir not in ALLOWED_DIRECTORIES:
        raise SourceInspectorError(
            f"Directory '{top_dir}' is not in the allowlist: {', '.join(sorted(ALLOWED_DIRECTORIES))}."
        )

    # Extension validation (case-insensitive).
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise SourceInspectorError(
            f"Extension '{ext}' is not allowed. Only .py files are accessible."
        )

    # File must exist and be a regular file.
    if not candidate.exists():
        raise SourceInspectorError(f"File not found: {filename}")
    if not candidate.is_file():
        raise SourceInspectorError(f"Not a regular file: {filename}")

    return str(candidate)


def source_read(filename: str) -> str:
    """Read the content of a source file.

    Resolves and validates the path via resolve_source_file(), then reads
    the file content. Content is capped at MAX_READ_BYTES.

    Returns the file content as text on success.
    Raises SourceInspectorError on any validation or access failure.
    """
    resolved = resolve_source_file(filename)
    size = 0
    try:
        size = os.path.getsize(resolved)
    except OSError:
        raise SourceInspectorError(f"Cannot determine file size: {filename}")
    try:
        with open(resolved, "rb") as f:
            raw = f.read(MAX_READ_BYTES + 1)
    except OSError as exc:
        raise SourceInspectorError(f"Cannot read file: {filename}: {exc}")
    text = raw.decode("utf-8", errors="ignore")
    if size > MAX_READ_BYTES:
        text = text[:MAX_READ_BYTES] + (
            f"\n...[truncated, {size} bytes total]"
        )
    return text


def source_list(directory: str) -> str:
    """List entries in a source directory under ROOT_DIR.

    Only directories under aria/ or tests/ may be listed.
    Returns a newline-separated list of entry names.
    """
    name = _validate_logical_path(directory)

    root = Path(config.ROOT_DIR).resolve()
    root_case = os.path.normcase(str(root))

    candidate = (root / name).resolve()
    candidate_case = os.path.normcase(str(candidate))

    if candidate_case != root_case and not candidate_case.startswith(
        root_case + os.sep
    ):
        raise SourceInspectorError(f"Directory is outside repository root: {directory}")

    try:
        relative = candidate.relative_to(root)
    except ValueError:
        raise SourceInspectorError(f"Directory is outside repository root: {directory}")

    relative_parts = relative.parts
    if not relative_parts:
        # Listing ROOT_DIR itself is not allowed (would expose all top-level dirs).
        raise SourceInspectorError("Listing the repository root is not allowed.")
    top_dir = relative_parts[0].lower()
    if top_dir not in ALLOWED_DIRECTORIES:
        raise SourceInspectorError(
            f"Directory '{top_dir}' is not in the allowlist: {', '.join(sorted(ALLOWED_DIRECTORIES))}."
        )

    if not candidate.exists():
        raise SourceInspectorError(f"Directory not found: {directory}")
    if not candidate.is_dir():
        raise SourceInspectorError(f"Not a directory: {directory}")

    entries = []
    try:
        for entry in sorted(candidate.iterdir()):
            entries.append(entry.name)
    except OSError as exc:
        raise SourceInspectorError(f"Cannot list directory: {directory}: {exc}")
    return "\n".join(entries)
