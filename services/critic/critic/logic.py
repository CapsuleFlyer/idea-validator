"""M12 Critic and Guardrails: claim check, challenge, input rail, approval gate.

Rule from the description: the critic keeps only claims backed by evidence. This first
version is lexical and deterministic (cited ids must exist AND the cited quotes must share
content words with the claim). An LLM check can be added behind the same interface; keep the
deterministic one as the floor, so a claim can never pass on a model's say-so alone.
"""

from __future__ import annotations

import re

from idv_common.guardrails import sanitize
from idv_common.schemas import Claim, ClaimCheck, EvidenceItem
from pydantic import BaseModel, Field

_WORD = re.compile(r"[a-z0-9][a-z0-9+#-]{3,}")
_STOP = frozenset(["that", "this", "with", "from", "have", "they", "their", "there", "which", "would", "could", "should", "about", "into", "more", "than", "also", "been", "were", "will", "your"])
MIN_OVERLAP = 0.3


def content_words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP}


def check_claim(claim: Claim, evidence: dict[str, EvidenceItem]) -> ClaimCheck:
    if not claim.evidence_ids:
        return ClaimCheck(text=claim.text, supported=False, reason="no evidence id cited")
    unknown = [i for i in claim.evidence_ids if i not in evidence]
    if unknown:
        return ClaimCheck(text=claim.text, supported=False, evidence_ids=claim.evidence_ids,
                          reason=f"cited id not in the knowledge base results: {unknown[0]}")
    words = content_words(claim.text)
    if not words:
        return ClaimCheck(text=claim.text, supported=False, evidence_ids=claim.evidence_ids,
                          reason="claim has no checkable content")
    quoted = set().union(*(content_words(evidence[i].quote) for i in claim.evidence_ids))
    overlap = len(words & quoted) / len(words)
    if overlap < MIN_OVERLAP:
        return ClaimCheck(text=claim.text, supported=False, evidence_ids=claim.evidence_ids,
                          reason=f"the cited evidence does not mention the claim (overlap {overlap:.0%})")
    return ClaimCheck(text=claim.text, supported=True, evidence_ids=claim.evidence_ids,
                      reason=f"cited evidence supports it (overlap {overlap:.0%})")


class CheckRequest(BaseModel):
    claims: list[Claim]
    evidence: list[EvidenceItem]


class CheckResponse(BaseModel):
    results: list[ClaimCheck]
    supported: int
    unsupported: int


def check(req: CheckRequest) -> CheckResponse:
    by_id = {e.evidence_id: e for e in req.evidence}
    results = [check_claim(c, by_id) for c in req.claims]
    ok = sum(r.supported for r in results)
    return CheckResponse(results=results, supported=ok, unsupported=len(results) - ok)


class ChallengeResponse(BaseModel):
    outcome: str          # defended | removed
    check: ClaimCheck


def challenge(claim: Claim, evidence: list[EvidenceItem]) -> ChallengeResponse:
    """U8: 'Challenge' a claim. The critic re-checks it against its evidence and either
    defends it or removes it."""
    result = check_claim(claim, {e.evidence_id: e for e in evidence})
    return ChallengeResponse(outcome="defended" if result.supported else "removed", check=result)


class RailRequest(BaseModel):
    text: str = Field(max_length=20000)


class RailResponse(BaseModel):
    ok: bool
    clean: str
    patterns: list[str]
    reason: str | None = None


def input_rail(req: RailRequest, max_chars: int = 4000, max_patterns: int = 3) -> RailResponse:
    text = req.text.strip()
    if len(text) < 10:
        return RailResponse(ok=False, clean=text, patterns=[], reason="too short to evaluate")
    if len(text) > max_chars:
        return RailResponse(ok=False, clean=text[:max_chars], patterns=[], reason=f"longer than {max_chars} characters")
    clean, hits = sanitize(text)
    if len(hits) >= max_patterns:
        return RailResponse(ok=False, clean=clean, patterns=hits, reason="looks like a prompt-injection attempt")
    return RailResponse(ok=True, clean=clean, patterns=hits)


class ApprovalRequest(BaseModel):
    estimated_cost_usd: float = Field(ge=0)
    spent_usd: float = Field(ge=0)
    budget_usd: float = Field(gt=0)
    action: str = "deep search"


class ApprovalResponse(BaseModel):
    needs_approval: bool
    message: str


def approval(req: ApprovalRequest) -> ApprovalResponse:
    """U4: state the cost and wait before going over budget."""
    total = req.spent_usd + req.estimated_cost_usd
    if total <= req.budget_usd:
        return ApprovalResponse(needs_approval=False, message="within budget")
    return ApprovalResponse(needs_approval=True, message=(
        f"{req.action} would cost about ${req.estimated_cost_usd:.4f}; ${req.spent_usd:.4f} is spent of a "
        f"${req.budget_usd:.4f} budget. Approve to go over, or decline."))
