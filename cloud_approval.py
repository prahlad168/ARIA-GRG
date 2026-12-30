"""Central Cloud Approval Gate for ARIA.

Ollama is the default provider. A cloud provider may only be used after
an explicit, task-specific owner approval. This module stores approval
state and validates it before any cloud inference request is sent.

No API keys, tokens, or credential values are stored here. Approval
records contain provider/model/task metadata and estimates only.
"""

from __future__ import annotations

import contextvars
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

_CLOUD_APPROVAL_TTL_S = 300.0

_APPROVALS: Dict[str, "CloudApproval"] = {}
_LOCK = threading.RLock()
_CURRENT_APPROVAL: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "cloud_approval", default=None)


class CloudApprovalError(Exception):
    """Raised when a cloud approval cannot be created or used."""


@dataclass
class CloudApproval:
    approval_id: str
    provider: str
    model: str
    purpose: str
    task_id: str
    estimated_input_tokens: Optional[int]
    estimated_output_tokens: Optional[int]
    estimated_cost: Optional[str]
    sensitivity: str
    scope: str
    created_at: float
    expires_at: float
    status: str = "pending"
    approved_at: Optional[float] = None
    used_at: Optional[float] = None
    revoked_at: Optional[float] = None
    decision_actor: Optional[str] = None
    decision_reason: Optional[str] = None

    def expired(self, now: Optional[float] = None) -> bool:
        now = time.time() if now is None else now
        return now >= self.expires_at

    def to_public_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        return data


def _now() -> float:
    return time.time()


def _purge_expired_locked(now: float) -> int:
    purged = 0
    for approval in list(_APPROVALS.values()):
        if approval.status == "pending" and approval.expired(now):
            approval.status = "expired"
            purged += 1
    return purged


def purge_expired_cloud_approvals() -> int:
    """Expire pending approvals older than their TTL."""
    with _LOCK:
        return _purge_expired_locked(_now())


def request_cloud_approval(
    provider: str,
    model: str,
    purpose: str,
    *,
    task_id: Optional[str] = None,
    estimated_input_tokens: Optional[int] = None,
    estimated_output_tokens: Optional[int] = None,
    estimated_cost: Optional[str] = None,
    sensitivity: str = "normal",
    disclosed: bool = False,
    accept_unknown_cost: bool = False,
    scope: str = "single_request",
    expires_in: float = _CLOUD_APPROVAL_TTL_S,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Create a pending, task-specific cloud approval request.

    No network request is made. The returned approval cannot authorize
    inference until it is explicitly approved.
    """
    provider = str(provider or "").strip()
    model = str(model or "").strip()
    purpose = str(purpose or "").strip()
    if not provider or not model or not purpose:
        raise CloudApprovalError("provider, model, and purpose are required")
    if sensitivity not in {"normal", "sensitive"}:
        raise CloudApprovalError("sensitivity must be 'normal' or 'sensitive'")
    if scope not in {"single_request", "single_turn", "background_task"}:
        raise CloudApprovalError("invalid approval scope")
    if sensitivity == "sensitive" and not disclosed:
        return {
            "approval_id": None,
            "status": "sensitive_disclosure_required",
            "provider": provider,
            "model": model,
            "purpose": purpose,
            "task_id": task_id,
            "reason": "Sensitive data requires separate disclosure and explicit approval.",
        }
    cost_unknown = estimated_cost is None or str(estimated_cost).strip().lower() == "unknown"
    if cost_unknown and not accept_unknown_cost:
        return {
            "approval_id": None,
            "status": "cost_disclosure_required",
            "provider": provider,
            "model": model,
            "purpose": purpose,
            "task_id": task_id,
            "reason": "Estimated cost is unknown; explicit acceptance is required before approval.",
        }
    now = _now()
    approval_id = uuid.uuid4().hex
    task_id = task_id or f"task-{uuid.uuid4().hex}"
    approval = CloudApproval(
        approval_id=approval_id,
        provider=provider,
        model=model,
        purpose=purpose,
        task_id=task_id,
        estimated_input_tokens=estimated_input_tokens,
        estimated_output_tokens=estimated_output_tokens,
        estimated_cost=estimated_cost,
        sensitivity=sensitivity,
        scope=scope,
        created_at=now,
        expires_at=now + max(1.0, float(expires_in)),
    )
    with _LOCK:
        _purge_expired_locked(now)
        _APPROVALS[approval_id] = approval
    message = (
        f"Cloud approval required: provider={provider}, model={model}, "
        f"purpose={purpose}, task={task_id}, "
        f"estimated_input_tokens={estimated_input_tokens}, "
        f"estimated_output_tokens={estimated_output_tokens}, "
        f"estimated_cost={estimated_cost if estimated_cost is not None else 'unknown'}, "
        f"scope={scope}, expires_in={int(expires_in)}s. "
        "Approve or deny this exact task only."
    )
    return {
        "approval_id": approval_id,
        "status": "pending",
        "provider": provider,
        "model": model,
        "purpose": purpose,
        "task_id": task_id,
        "expires_at": approval.expires_at,
        "message": message,
        "metadata": dict(metadata or {}),
    }


def approve_cloud_approval(
    approval_id: str,
    *,
    actor: str = "owner",
    accept_unknown_cost: bool = False,
    sensitive_disclosed: bool = False,
    reason: Optional[str] = None,
) -> bool:
    """Explicitly approve one pending cloud approval."""
    approval_id = str(approval_id or "").strip()
    if not approval_id:
        return False
    now = _now()
    with _LOCK:
        _purge_expired_locked(now)
        approval = _APPROVALS.get(approval_id)
        if approval is None or approval.status != "pending":
            return False
        if approval.expired(now):
            approval.status = "expired"
            return False
        if approval.sensitivity == "sensitive" and not sensitive_disclosed:
            return False
        cost_unknown = approval.estimated_cost is None or str(approval.estimated_cost).strip().lower() == "unknown"
        if cost_unknown and not accept_unknown_cost:
            return False
        approval.status = "approved"
        approval.approved_at = now
        approval.decision_actor = actor
        approval.decision_reason = reason
        return True


def deny_cloud_approval(approval_id: str, *, actor: str = "owner", reason: Optional[str] = None) -> bool:
    approval_id = str(approval_id or "").strip()
    if not approval_id:
        return False
    with _LOCK:
        approval = _APPROVALS.get(approval_id)
        if approval is None or approval.status not in {"pending", "approved"}:
            return False
        approval.status = "denied"
        approval.decision_actor = actor
        approval.decision_reason = reason
        return True


def revoke_cloud_approval(approval_id: str, *, actor: str = "owner", reason: Optional[str] = None) -> bool:
    approval_id = str(approval_id or "").strip()
    if not approval_id:
        return False
    with _LOCK:
        approval = _APPROVALS.get(approval_id)
        if approval is None:
            return False
        approval.status = "revoked"
        approval.revoked_at = _now()
        approval.decision_actor = actor
        approval.decision_reason = reason
        return True


def get_cloud_approval(approval_id: str) -> Optional[CloudApproval]:
    approval_id = str(approval_id or "").strip()
    if not approval_id:
        return None
    with _LOCK:
        _purge_expired_locked(_now())
        approval = _APPROVALS.get(approval_id)
        return approval if approval is not None else None


def list_pending_cloud_approvals() -> List[Dict[str, Any]]:
    with _LOCK:
        _purge_expired_locked(_now())
        return [a.to_public_dict() for a in _APPROVALS.values() if a.status == "pending"]


def is_cloud_approved(
    provider: str,
    model: str,
    purpose: Optional[str] = None,
    *,
    task_id: Optional[str] = None,
    approval_id: Optional[str] = None,
    consume: bool = True,
) -> bool:
    """Return whether an exact, unexpired, unused approval exists.

    When consume=True, the approval is marked used and cannot authorize
    another request. Provider_call uses consume=True immediately before a
    cloud attempt.
    """
    provider = str(provider or "").strip()
    model = str(model or "").strip()
    if not provider or not model:
        return False
    now = _now()
    with _LOCK:
        _purge_expired_locked(now)
        if approval_id:
            approval = _APPROVALS.get(str(approval_id).strip())
            if approval is None:
                return False
            if approval.provider != provider or approval.model != model:
                return False
            if purpose is not None and approval.purpose != purpose:
                return False
            if task_id is not None and approval.task_id != task_id:
                return False
            if approval.status != "approved" or approval.used_at is not None:
                return False
            if approval.expired(now):
                approval.status = "expired"
                return False
            if consume:
                approval.status = "used"
                approval.used_at = now
            return True

        candidates = []
        for approval in _APPROVALS.values():
            if approval.provider != provider or approval.model != model:
                continue
            if purpose is not None and approval.purpose != purpose:
                continue
            if task_id is not None and approval.task_id != task_id:
                continue
            if approval.status != "approved" or approval.used_at is not None:
                continue
            if approval.expired(now):
                approval.status = "expired"
                continue
            candidates.append(approval)
        if not candidates:
            return False
        approval = max(candidates, key=lambda item: item.approved_at or item.created_at)
        if consume:
            approval.status = "used"
            approval.used_at = now
        return True


def require_cloud_approval(
    provider: str,
    model: str,
    purpose: Optional[str] = None,
    *,
    task_id: Optional[str] = None,
    approval_id: Optional[str] = None,
) -> bool:
    if not is_cloud_approved(provider, model, purpose, task_id=task_id, approval_id=approval_id, consume=True):
        raise CloudApprovalError(
            f"Cloud approval required for provider={provider}, model={model}, "
            f"purpose={purpose or 'inference'}, task={task_id or 'unspecified'}"
        )
    return True


def set_cloud_approval(approval_id: Optional[str]) -> None:
    """Set the active cloud approval for the current execution context."""
    _CURRENT_APPROVAL.set(approval_id)


def current_cloud_approval() -> Optional[str]:
    return _CURRENT_APPROVAL.get()


def clear_cloud_approval() -> None:
    _CURRENT_APPROVAL.set(None)


class cloud_approval_context:
    """Context manager that activates one cloud approval for a scope."""

    def __init__(self, approval_id: Optional[str] = None):
        self.approval_id = approval_id
        self._token = None

    def __enter__(self) -> Optional[str]:
        self._token = _CURRENT_APPROVAL.set(self.approval_id)
        return self.approval_id

    def __exit__(self, *exc) -> None:
        if self._token is not None:
            _CURRENT_APPROVAL.reset(self._token)


# Aliases for callers that use the existing approval vocabulary.
request_approval = request_cloud_approval
approve = approve_cloud_approval
deny = deny_cloud_approval
revoke = revoke_cloud_approval
is_approved = is_cloud_approved
check_approval = is_cloud_approved
require_approval = require_cloud_approval
purge_expired = purge_expired_cloud_approvals
list_pending = list_pending_cloud_approvals