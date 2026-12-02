"""M9 computed features: numbers calculated IN CODE from the evidence, the idea and the
profile. Each score combines these with the scoring model's judgment (description 5.1).

These are deliberately simple, explainable heuristics: a starting point to measure and
improve, not the final word. Each one is unit-tested and names its inputs, so the team can
swap a function for a better one and see the eval numbers move.
"""

from __future__ import annotations

import re

from idv_common.schemas import EvidenceItem, GateInputs, IdeaIn, StudentProfile

_WORD = re.compile(r"[a-z0-9][a-z0-9+#-]{2,}")
_STOP = frozenset(["the", "and", "for", "with", "that", "this", "from", "your", "you", "are", "can", "has", "have", "not", "but", "all", "any", "into", "tool", "app", "new", "use", "using", "make", "makes", "made"])
COMPLAINT_CUES = ("cannot", "can't", "no support", "painful", "slow", "manual", "expensive", "broken", "tedious",
                  "missing", "wrong", "awkward", "complain", "give up", "ignored", "scattered", "incomplete", "leak")
RISK_FLAGS = {"health": "regulated: health data", "medical": "regulated: health data", "patient": "regulated: health data",
              "children": "regulated: children's data", "kids": "regulated: children's data",
              "payment": "regulated: payments (PCI)", "bank": "regulated: financial data",
              "biometric": "sensitive: biometrics", "face recognition": "sensitive: biometrics",
              "location": "sensitive: location data", "gps": "sensitive: location data"}
BLOCKERS = ("scrape private", "bypass paywall", "pirate", "stalk", "deepfake", "steal", "without consent", "bypass login")
PLATFORM_DEPS = ("instagram", "whatsapp", "twitter", "tiktok", "facebook", "linkedin api", "chatgpt plugin")
COMPLEX = {"machine learning": 60, "ml ": 60, "ai ": 40, "llm": 50, "mobile": 60, "ios": 60, "android": 60,
           "real-time": 40, "realtime": 40, "blockchain": 80, "payments": 50, "video": 60, "multi-user": 30,
           "authentication": 20, "recommendation": 40, "dashboard": 20, "scraper": 20, "ocr": 40}
COMPUTE_HEAVY = ("train a model", "fine-tune", "fine tune", "gpu", "training")


def tokens(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP}


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def idea_text(idea: IdeaIn) -> str:
    return f"{idea.title}. {idea.description}".lower()


def complaint_count(evidence: list[EvidenceItem]) -> int:
    return sum(any(c in e.quote.lower() for c in COMPLAINT_CUES) for e in evidence)


def source_counts(evidence: list[EvidenceItem]) -> tuple[int, int]:
    """(independent sources, platforms): distinct cards, distinct platforms among them."""
    return len({e.card_id for e in evidence}), len({e.source for e in evidence})


def competitors(evidence: list[EvidenceItem], idea: IdeaIn) -> list[EvidenceItem]:
    """Evidence cards that are products (launched or funded), not discussion threads."""
    own = tokens(idea.title)
    return [e for e in evidence if (e.stage or "unknown") in ("launched", "seed", "series_a", "series_b")
            and not (own and tokens(e.name or "") == own)]


def similarity(evidence: list[EvidenceItem], idea: IdeaIn) -> tuple[float, EvidenceItem | None]:
    mine = tokens(idea_text(idea))
    best, best_item = 0.0, None
    for e in competitors(evidence, idea):
        s = jaccard(mine, tokens(f"{e.name or ''} {e.quote}"))
        if s > best:
            best, best_item = s, e
    return best, best_item


def estimate_effort_hours(idea: IdeaIn) -> float:
    """Crude, explainable: a base from description length plus a cost per heavy capability."""
    text = idea_text(idea) + " "
    base = 40 + 0.6 * len(idea.description.split())
    extra = sum(h for k, h in COMPLEX.items() if k in text)
    return round(base + extra, 1)


def skill_overlap(idea: IdeaIn, profile: StudentProfile) -> float:
    if not profile.skills:
        return 0.5
    text = idea_text(idea)
    return sum(s.lower() in text for s in profile.skills) / len(profile.skills) * 0.5 + 0.5 * 0.5


def risk_flags(idea: IdeaIn) -> list[str]:
    text = idea_text(idea)
    return sorted({why for k, why in RISK_FLAGS.items() if k in text})


def risk_blocker(idea: IdeaIn) -> str | None:
    text = idea_text(idea)
    for b in BLOCKERS:
        if b in text:
            return f"describes '{b}', which is unlawful or against platform terms"
    return None


def demand_features(evidence: list[EvidenceItem], trend_growth: float = 0.0) -> dict[str, float]:
    n_sources, n_platforms = source_counts(evidence)
    return {"n_sources": n_sources, "n_platforms": n_platforms,
            "complaint_count": complaint_count(evidence), "trend_growth": trend_growth}


def competition_features(evidence: list[EvidenceItem], idea: IdeaIn, saturation: float = 0.0) -> dict[str, float]:
    comps = competitors(evidence, idea)
    sim, _ = similarity(evidence, idea)
    return {"n_competitors": len(comps), "max_funding_usd": max([c.funding_usd or 0 for c in comps], default=0),
            "max_similarity": round(sim, 3), "niche_saturation": saturation,
            "gap_complaints": complaint_count(evidence)}


def feasibility_features(idea: IdeaIn, profile: StudentProfile) -> dict[str, float]:
    effort = estimate_effort_hours(idea)
    avail = profile.available_hours
    text = idea_text(idea)
    compute_ok = 0.0 if (any(k in text for k in COMPUTE_HEAVY) and profile.compute == "laptop") else 1.0
    return {"effort_hours": effort, "available_hours": avail,
            "effort_ratio": round(effort / avail, 3) if avail else 9.0,
            "skill_overlap": skill_overlap(idea, profile), "compute_ok": compute_ok}


def learning_features(idea: IdeaIn, profile: StudentProfile) -> dict[str, float]:
    text = idea_text(idea)
    wanted = [i.lower() for i in profile.interests + profile.skills]
    gain = sum(w in text for w in wanted) / len(wanted) if wanted else 0.5
    demo = 1.0 if any(k in text for k in ("web", "app", "dashboard", "deploy", "api", "cli")) else 0.4
    return {"skill_gain": round(gain, 3), "demo_value": demo}


def risk_features(idea: IdeaIn) -> dict[str, float]:
    text = idea_text(idea)
    return {"risk_flags": len(risk_flags(idea)), "platform_dependency": sum(p in text for p in PLATFORM_DEPS)}


def gate_inputs(evidence: list[EvidenceItem], idea: IdeaIn, profile: StudentProfile) -> GateInputs:
    n_sources, n_platforms = source_counts(evidence)
    sim, product = similarity(evidence, idea)
    return GateInputs(
        n_sources=n_sources, n_platforms=n_platforms,
        estimated_effort_hours=estimate_effort_hours(idea), available_hours=profile.available_hours,
        risk_blocker=risk_blocker(idea),
        duplicate_product=(product.name if product is not None and sim >= 0.5 else None))
