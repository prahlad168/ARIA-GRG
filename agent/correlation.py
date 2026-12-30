"""
Internal tool-call correlation registry — Phase B Stage 002.

Manages unique internal call IDs for every tool call, bound to
conversation and turn context. Provides fail-closed validation
for tool result correlation.

Design principles:
- Every tool call gets a unique internal call ID (UUID-based).
- IDs are bound to conversation_id and turn_id.
- No FIFO matching, no argument-hash identity, no position-based matching.
- Fail-closed: missing, unknown, duplicate, mismatched, cross-conversation,
  or stale IDs are rejected.
- No unsafe fallback when correlation is ambiguous.
"""

import uuid
from dataclasses import dataclass, field
from typing import Dict, Optional, Any, Set


@dataclass
class CallRecord:
    """Record of a registered tool call."""
    internal_id: str
    tool_name: str
    args: Dict[str, Any]
    conversation_id: str
    turn_id: str
    consumed: bool = False


class CorrelationRegistry:
    """Registry of internal tool-call IDs for the current execution context.

    Each instance is bound to a conversation_id and turn_id. Call records
    are registered when a tool call is issued and consumed when a matching
    tool result is validated.
    """

    def __init__(self, conversation_id: str, turn_id: str):
        self.conversation_id = conversation_id
        self.turn_id = turn_id
        self._calls: Dict[str, CallRecord] = {}
        self._consumed: Set[str] = set()

    def register_call(self, tool_name: str, args: Dict[str, Any]) -> str:
        """Register a new tool call and return its internal call ID.

        The ID is unique within the execution context and bound to the
        conversation and turn. Argument hashes are NOT used as identity.
        """
        internal_id = (
            f"call:{self.conversation_id}:{self.turn_id}:{uuid.uuid4().hex[:12]}"
        )
        record = CallRecord(
            internal_id=internal_id,
            tool_name=tool_name,
            args=dict(args or {}),
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
        )
        self._calls[internal_id] = record
        return internal_id

    def validate_result(
        self, internal_id: Optional[str], tool_name: str
    ) -> bool:
        """Validate that a tool result matches a registered call.

        Returns True if the correlation is valid. Returns False (fail-closed)
        if any of the following:
        - internal_id is missing/None/empty
        - internal_id is unknown (not registered)
        - internal_id already consumed (duplicate / double-consumption)
        - tool_name does not match the registered call
        - conversation_id mismatch (cross-conversation)
        """
        # Missing ID
        if not internal_id:
            return False

        # Duplicate / stale / already-consumed
        if internal_id in self._consumed:
            return False

        # Unknown ID
        record = self._calls.get(internal_id)
        if record is None:
            return False

        # Cross-conversation
        if record.conversation_id != self.conversation_id:
            return False

        # Mismatched tool name
        if record.tool_name != tool_name:
            return False

        # Valid — mark as consumed
        self._consumed.add(internal_id)
        return True

    def get_call(self, internal_id: str) -> Optional[CallRecord]:
        """Get a call record by internal ID, or None if not found."""
        return self._calls.get(internal_id)

    def is_consumed(self, internal_id: str) -> bool:
        """Return True if the call ID has already been consumed."""
        return internal_id in self._consumed

    def registered_ids(self) -> Set[str]:
        """Return the set of all registered (but not necessarily consumed) IDs."""
        return set(self._calls.keys())

    def consumed_ids(self) -> Set[str]:
        """Return the set of consumed call IDs."""
        return set(self._consumed)

    def unconsumed_ids(self) -> Set[str]:
        """Return the set of registered but unconsumed call IDs."""
        return set(self._calls.keys()) - self._consumed


# ---------------------------------------------------------------------------
# Global registry holder (set by the caller per turn)
# ---------------------------------------------------------------------------

_current_registry: Optional[CorrelationRegistry] = None


def set_correlation_registry(registry: Optional[CorrelationRegistry]) -> None:
    """Set the active correlation registry for the current execution context."""
    global _current_registry
    _current_registry = registry


def get_correlation_registry() -> Optional[CorrelationRegistry]:
    """Get the active correlation registry, or None if not set."""
    return _current_registry


def new_correlation_id(tool_name: str, args: Dict[str, Any]) -> str:
    """Register a new tool call via the active registry and return its ID.

    Raises RuntimeError if no registry is active.
    """
    reg = _current_registry
    if reg is None:
        raise RuntimeError("No correlation registry active")
    return reg.register_call(tool_name, args)


def validate_correlation_result(
    internal_id: Optional[str], tool_name: str
) -> bool:
    """Validate a tool result via the active registry.

    Returns True if valid, False if fail-closed conditions apply.
    Returns False (safe default) if no registry is active.
    """
    reg = _current_registry
    if reg is None:
        return False
    return reg.validate_result(internal_id, tool_name)
