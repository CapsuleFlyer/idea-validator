"""M8 Idea Generator agents: Ideator, Gap Analyst, Skeptic.

First version is rule-based so the debate loop (Discover workflow steps 3-6) can be built,
traced and tested end to end with no model. Replace `ideate` with an LLM call behind the same
signature when the loop works; keep `skeptic` evidence-backed either way (the critic drops
any objection it cannot support).
"""

from __future__ import annotations

from idv_common.schemas import Claim, EvidenceItem, IdeaIn, StudentProfile
from pydantic import BaseModel

from .features import competitors


class Candidate(BaseModel):
    idea: IdeaIn
    niche: str
    gap_evidence_ids: list[str]
    rationale: str


def ideate(profile: StudentProfile, gaps: list[dict], niche: str | None = None, limit: int = 5) -> list[Candidate]:
    out: list[Candidate] = []
    for g in gaps:
        if niche and g["niche"] != niche:
            continue
        skills = ", ".join(profile.skills[:2]) or "your skills"
        title = f"Fix: {g['problem'][:60].rstrip('. ')}"
        out.append(Candidate(
            idea=IdeaIn(title=title[:120],
                        description=(f"A small {profile.goal.replace('_', ' ')}-sized tool for the {g['niche']} niche that "
                                     f"addresses: {g['problem']} Built with {skills}."), source="generated", niche=g["niche"]),
            niche=g["niche"], gap_evidence_ids=g["evidence_ids"],
            rationale=f"{g['n_complaints']} complaint(s), {g['n_funded_competitors']} funded competitor(s)"))
        if len(out) >= limit:
            break
    return out


OLD_BEFORE = "2024-01-01"


def all_evidence_old(evidence: list[EvidenceItem]) -> bool:
    """True only when EVERY item is dated and older than OLD_BEFORE. One recent or undated item
    means we cannot honestly say the demand signal is old."""
    return bool(evidence) and all(e.published_at and e.published_at < OLD_BEFORE for e in evidence)


def skeptic(idea: IdeaIn, evidence: list[EvidenceItem]) -> list[Claim]:
    """Argue the opposite, using only evidence we hold. Each objection cites ids; the critic
    (M12) keeps it only if the cited quotes really support it."""
    objections: list[Claim] = []
    comps = competitors(evidence, idea)
    if comps:
        top = max(comps, key=lambda e: e.funding_usd or 0)
        objections.append(Claim(text=f"{top.name} already exists in this space: {top.quote}",
                                evidence_ids=[top.evidence_id]))
    if all_evidence_old(evidence):
        old = min(evidence, key=lambda e: e.published_at or "")
        objections.append(Claim(text=f"The only demand signal is old: {old.quote}", evidence_ids=[old.evidence_id]))
    if len({e.source for e in evidence}) < 2 and evidence:
        objections.append(Claim(text=f"Only one platform mentions this: {evidence[0].quote}",
                                evidence_ids=[evidence[0].evidence_id]))
    return objections
