"""Expert Selector — deterministic specialist selection for ARIA.

Zero API cost: keyword/category matching only. Local model (qwen2.5:1.5b)
skips LLM-assisted selection. Returns None when no expert applies —
normal ARIA path is preserved.

All functions are fail-soft: any error returns None, never crashes a turn.
"""

from __future__ import annotations

from typing import Optional

from aria import config as _config
from aria import expert_library as _expert_lib

#: Keyword -> set of expert slugs that match. Zero API cost matching.
_KEYWORD_MAP: dict = {
    # CEO — strategy, decisions, executive alignment
    "strategy": {"chief-executive-officer"},
    "strategic": {"chief-executive-officer"},
    "decision": {"chief-executive-officer"},
    "ceo": {"chief-executive-officer"},
    "executive": {"chief-executive-officer"},
    "resource allocation": {"chief-executive-officer"},
    "priority": {"chief-executive-officer"},
    "not-doing": {"chief-executive-officer"},
    "pivot": {"chief-executive-officer"},
    "business model": {"chief-executive-officer"},
    # COO — operations, process, execution
    "operations": {"chief-operating-officer"},
    "process": {"chief-operating-officer"},
    "bottleneck": {"chief-operating-officer"},
    "execution": {"chief-operating-officer"},
    "cadence": {"chief-operating-officer"},
    "workflow": {"chief-operating-officer"},
    "coo": {"chief-operating-officer"},
    "cycle time": {"chief-operating-officer"},
    "delivery": {"chief-operating-officer"},
    # CMO — marketing, branding, positioning
    "marketing": {"chief-marketing-officer"},
    "branding": {"chief-marketing-officer"},
    "positioning": {"chief-marketing-officer"},
    "channel": {"chief-marketing-officer"},
    "campaign": {"chief-marketing-officer"},
    "cmo": {"chief-marketing-officer"},
    "channel mix": {"chief-marketing-officer"},
    "marginal cac": {"chief-marketing-officer"},
    "go-to-market": {"chief-marketing-officer"},
    # Financial Analyst — finance, budget, forecasting
    "finance": {"financial-analyst"},
    "financial": {"financial-analyst"},
    "budget": {"financial-analyst"},
    "forecast": {"financial-analyst"},
    "revenue": {"financial-analyst"},
    "modeling": {"financial-analyst"},
    "roi": {"financial-analyst"},
    # Product Manager — product, prd, roadmap
    "product": {"product-manager"},
    "prd": {"product-manager"},
    "roadmap": {"product-manager"},
    "feature": {"product-manager"},
    "go-to-market": {"product-manager"},
    "success metrics": {"product-manager"},
    "beta": {"product-manager"},
    # Senior Project Manager — project, scoping, tasks
    "project": {"project-manager-senior"},
    "scoping": {"project-manager-senior"},
    "acceptance criteria": {"project-manager-senior"},
    "task list": {"project-manager-senior"},
    "sprint": {"project-manager-senior"},
    "convert spec": {"project-manager-senior"},
    "task breakdown": {"project-manager-senior"},
    "epic": {"project-manager-senior"},
    # Feedback Synthesizer — feedback, user research, sentiment
    "feedback": {"product-feedback-synthesizer"},
    "survey": {"product-feedback-synthesizer"},
    "sentiment": {"product-feedback-synthesizer"},
    "churn": {"product-feedback-synthesizer"},
    "voice of customer": {"product-feedback-synthesizer"},
    # Data Engineer — data, pipeline, analytics
    "data": {"data-engineer"},
    "pipeline": {"data-engineer"},
    "etl": {"data-engineer"},
    "analytics": {"data-engineer"},
    "warehouse": {"data-engineer"},
    # UX Researcher — ux, usability, journey map
    "ux": {"ux-researcher"},
    "usability": {"ux-researcher"},
    "journey map": {"ux-researcher"},
    "user experience": {"ux-researcher"},
    "persona": {"ux-researcher"},
    "onboarding": {"ux-researcher"},
    "user research": {"ux-researcher"},
    # Account Strategist — sales, account, expansion
    "sales": {"account-strategist"},
    "account": {"account-strategist"},
    "expansion": {"account-strategist"},
    "nrr": {"account-strategist"},
    "qbr": {"account-strategist"},
    "stakeholder mapping": {"account-strategist"},
    "churn prevention": {"account-strategist"},
    "net revenue retention": {"account-strategist"},
    # Social Media Strategist — social media, linkedin, twitter
    "social media": {"social-media-strategist"},
    "linkedin": {"social-media-strategist"},
    "twitter": {"social-media-strategist"},
    "content calendar": {"social-media-strategist"},
    "thought leadership": {"social-media-strategist"},
    "content strategy": {"social-media-strategist"},
    # Senior Developer — code, development, implementation
    "code": {"senior-developer"},
    "development": {"senior-developer"},
    "implementation": {"senior-developer"},
    "programming": {"senior-developer"},
    # AI Engineer — ML models, AI integration, deployment
    "ai engineer": {"ai-engineer"},
    "machine learning": {"ai-engineer"},
    "ml model": {"ai-engineer"},
    "mlops": {"ai-engineer"},
    "neural network": {"ai-engineer"},
    "deep learning": {"ai-engineer"},
    "fine-tuning": {"ai-engineer"},
    "llm": {"ai-engineer"},
    "embedding": {"ai-engineer"},
    "prompt engineering": {"ai-engineer"},
    # Voice AI Integration Engineer — STT, TTS, voice pipeline
    "voice": {"voice-ai-integration-engineer"},
    "speech": {"voice-ai-integration-engineer"},
    "stt": {"voice-ai-integration-engineer"},
    "tts": {"voice-ai-integration-engineer"},
    "whisper": {"voice-ai-integration-engineer"},
    "asr": {"voice-ai-integration-engineer"},
    "transcription": {"voice-ai-integration-engineer"},
    "diarization": {"voice-ai-integration-engineer"},
    "speech-to-text": {"voice-ai-integration-engineer"},
    "text-to-speech": {"voice-ai-integration-engineer"},
    # UI Designer — UI/UX design, components, design system
    "ui designer": {"ui-designer"},
    "user interface": {"ui-designer"},
    "component library": {"ui-designer"},
    "design system": {"ui-designer"},
    "visual design": {"ui-designer"},
    "pixel-perfect": {"ui-designer"},
    "wcag": {"ui-designer"},
    "accessibility": {"ui-designer"},
    # Backend Architect — backend, API, system architecture
    "backend": {"backend-architect"},
    "api design": {"backend-architect"},
    "system architecture": {"backend-architect"},
    "microservices": {"backend-architect"},
    "server-side": {"backend-architect"},
    "cloud infrastructure": {"backend-architect"},
    # Data Remediation AI Engineer — data remediation, anomaly, zero data loss
    "data remediation": {"data-remediation-ai-engineer"},
    "data anomaly": {"data-remediation-ai-engineer"},
    "data corruption": {"data-remediation-ai-engineer"},
    "zero data loss": {"data-remediation-ai-engineer"},
    "data healing": {"data-remediation-ai-engineer"},
    "staging": {"data-remediation-ai-engineer"},
    "air-gapped": {"data-remediation-ai-engineer"},
    # Model QA Specialist — model QA, audit, calibration, fairness
    "model qa": {"model-qa-specialist"},
    "ml audit": {"model-qa-specialist"},
    "model calibration": {"model-qa-specialist"},
    "model fairness": {"model-qa-specialist"},
    "psi": {"model-qa-specialist"},
    "shap": {"model-qa-specialist"},
    "interpretability": {"model-qa-specialist"},
    # Workflow Architect — workflow design, state transitions
    "workflow architect": {"workflow-architect"},
    "workflow tree": {"workflow-architect"},
    "state transition": {"workflow-architect"},
    "handoff contract": {"workflow-architect"},
    "workflow spec": {"workflow-architect"},
    "branch condition": {"workflow-architect"},
    # Database Optimizer — database optimization, indexing, queries
    "database optimization": {"database-optimizer"},
    "postgresql": {"database-optimizer"},
    "query optimization": {"database-optimizer"},
    "indexing": {"database-optimizer"},
    "explain analyze": {"database-optimizer"},
    "schema design": {"database-optimizer"},
    "connection pooling": {"database-optimizer"},
    "slow query": {"database-optimizer"},
    "n+1": {"database-optimizer"},
    # API Tester — API testing, contract, OWASP
    "api test": {"api-tester"},
    "api testing": {"api-tester"},
    "contract testing": {"api-tester"},
    "owasp": {"api-tester"},
    "load testing": {"api-tester"},
    "endpoint validation": {"api-tester"},
    "integration qa": {"api-tester"},
    "api validation": {"api-tester"},
}

#: Minimum keyword hits to activate an expert.
_MIN_HITS = 2


def _score_experts(user_prompt: str) -> dict:
    """Score each expert by keyword hits in the user prompt.

    Returns {slug: hit_count}. Case-insensitive substring matching.
    """
    low = (user_prompt or "").lower()
    scores: dict = {}
    for keyword, slugs in _KEYWORD_MAP.items():
        if keyword.lower() in low:
            for slug in slugs:
                scores[slug] = scores.get(slug, 0) + 1
    return scores


def _resolve_conflict(scores: dict) -> Optional[str]:
    """Pick the top expert using deterministic priority order.

    Only one expert is ever active per turn.
    """
    if not scores:
        return None
    # Filter to approved experts only.
    approved = {s: c for s, c in scores.items() if _expert_lib.is_approved(s)}
    if not approved:
        return None
    # Highest priority wins (index in _EXPERT_PRIORITY).
    priority_index = {
        slug: i for i, slug in enumerate(_expert_lib._EXPERT_PRIORITY)  # noqa: SLF001
    }
    best_slug = None
    best_key = None
    for slug, count in approved.items():
        pi = priority_index.get(slug, 999)
        # Higher count wins; on tie, lower priority index wins.
        key = (count, -pi)
        if best_key is None or key > best_key:
            best_key = key
            best_slug = slug
    return best_slug


def select_expert(user_prompt: str, context: Optional[dict] = None, is_local_model: bool = True) -> Optional[str]:
    """Select an expert slug for the user prompt, or None.

    *context* may carry an active expert from a previous turn (continuation).
    *is_local_model* skips any LLM-assisted selection (local qwen2.5:1.5b
    cannot reliably select from 12 profiles).
    """
    try:
        # Continuation: if context already has an active expert, keep it.
        if context and isinstance(context, dict):
            active = context.get("active_expert")
            if active and _expert_lib.is_approved(active):
                return active

        # Deterministic keyword scoring.
        scores = _score_experts(user_prompt or "")

        # Threshold check.
        if not scores or max(scores.values()) < _MIN_HITS:
            return None

        # Conflict resolution via priority order.
        slug = _resolve_conflict(scores)
        if not slug:
            return None

        # Verify the expert can actually produce overlay text.
        overlay = _expert_lib.expert_overlay(slug)
        if not overlay:
            return None

        return slug
    except Exception as exc:
        _config.add_log(f"[expert_selector] selection failed: {_config.redact(str(exc))}")
        return None
