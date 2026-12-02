"""M11 Verdict Engine: plain code, no LLM, same input gives the same output.

Decision flow (description 5.2/5.3, Figure 4):
  1. hard gates, in order: evidence, feasibility, risk, duplicate. A failed gate decides.
  2. any abstained score, or confidence < min_confidence  -> INSUFFICIENT_EVIDENCE.
  3. weighted score (0..100) from the goal's weights.
  4. score >= T_go and no floor dimension below `floor` -> GO;
     score >= T_no -> PIVOT (name the weakest dimension); else NO-GO.
  5. sensitivity: weights +/-20 % (the difference shared proportionally among the others)
     and the least confident score +/-1. Any flip -> BORDERLINE.
  6. what would make this GO: the smallest single-dimension change that changes the verdict.

Nothing here calls the network, reads the clock or draws a random number.
"""

from __future__ import annotations

from dataclasses import dataclass

from idv_common.schemas import (
    DIMENSIONS,
    FLOOR_DIMENSIONS,
    Dimension,
    DimensionScore,
    GateInputs,
    StudentProfile,
    Verdict,
    VerdictRequest,
    VerdictResult,
    WhatIfRequest,
    WhatWouldMakeGo,
)

from .config import VerdictConfig

EPS = 1e-9
GATE_ORDER = ("evidence", "feasibility", "risk", "duplicate")
LABEL = {
    Dimension.DEMAND_PAIN: "Demand and pain",
    Dimension.COMPETITION: "Competition",
    Dimension.DIFFERENTIATION: "Differentiation",
    Dimension.FEASIBILITY: "Feasibility for this student",
    Dimension.RISK: "Risk",
    Dimension.LEARNING: "Learning and portfolio value",
}


class InvalidScores(ValueError):
    """The request did not carry exactly one score per dimension."""


# ---- pure helpers --------------------------------------------------------------------

def weighted_score(scores: dict[Dimension, float], weights: dict[Dimension, float]) -> float:
    """Sum of weight x score, scaled to 0..100 (weights add to 100, scores are 0..5)."""
    return sum(weights[d] * scores[d] for d in DIMENSIONS) / 5.0


def weakest(scores: dict[Dimension, float]) -> Dimension:
    """Lowest of the first five dimensions (the ones the floor applies to); ties: first."""
    return min(FLOOR_DIMENSIONS, key=lambda d: (scores[d], FLOOR_DIMENSIONS.index(d)))


def score_verdict(scores: dict[Dimension, float], weights: dict[Dimension, float],
                  cfg: VerdictConfig) -> tuple[Verdict, float]:
    """Steps 3-4 only. Used for the base verdict and for every sensitivity / what-if run."""
    total = weighted_score(scores, weights)
    t = cfg.thresholds
    floor_ok = all(scores[d] >= t.floor - EPS for d in FLOOR_DIMENSIONS)
    if total >= t.T_go - EPS and floor_ok:
        return Verdict.GO, total
    if total >= t.T_no - EPS:
        return Verdict.PIVOT, total
    return Verdict.NO_GO, total


def shift_weight(weights: dict[Dimension, float], dim: Dimension, factor: float) -> dict[Dimension, float]:
    """Move one weight by `factor` (e.g. 0.8) and share the difference among the others in
    proportion to their weights, so the total stays 100."""
    new = dict(weights)
    new[dim] = weights[dim] * factor
    freed = weights[dim] - new[dim]
    others = sum(w for d, w in weights.items() if d != dim)
    if others <= 0:
        return new
    for d in DIMENSIONS:
        if d != dim:
            new[d] = weights[d] * (1 + freed / others)
    return new


def confidence(scores: list[DimensionScore], n_sources: int) -> float:
    """0.7 x mean dimension confidence + 0.3 x min(1, sources / 5)."""
    mean = sum(s.confidence for s in scores) / len(scores)
    return 0.7 * mean + 0.3 * min(1.0, n_sources / 5)


# ---- gates -----------------------------------------------------------------------------

@dataclass
class GateOutcome:
    status: dict[str, str]
    reasons: dict[str, str]
    failed: str | None
    missing: list[str]


def run_gates(g: GateInputs, scores: dict[Dimension, float], cfg: VerdictConfig) -> GateOutcome:
    status = {name: "skipped" for name in GATE_ORDER}
    reasons: dict[str, str] = {}
    missing: list[str] = []
    failed: str | None = None

    def fail(name: str, why: str) -> None:
        nonlocal failed
        status[name] = "fail"
        reasons[name] = why
        failed = name

    # evidence
    if g.n_sources < cfg.min_sources or g.n_platforms < cfg.min_platforms:
        fail("evidence", f"found {g.n_sources} independent source(s) on {g.n_platforms} platform(s); "
             f"need at least {cfg.min_sources} on {cfg.min_platforms}")
        missing.append(f"evidence: {cfg.min_sources} sources on {cfg.min_platforms} platforms "
                       f"(have {g.n_sources} on {g.n_platforms})")
        return GateOutcome(status, reasons, failed, missing)
    status["evidence"] = "pass"

    # feasibility
    if g.estimated_effort_hours is None or g.available_hours is None:
        fail("feasibility", "build effort or available hours could not be estimated")
        missing.append("feasibility: an effort estimate or the student's available hours")
        return GateOutcome(status, reasons, "feasibility", missing)
    if g.estimated_effort_hours > g.available_hours + EPS:
        gap = g.estimated_effort_hours - g.available_hours
        fail("feasibility", f"needs about {g.estimated_effort_hours:.0f} h but only "
             f"{g.available_hours:.0f} h are available (gap {gap:.0f} h)")
        return GateOutcome(status, reasons, failed, missing)
    status["feasibility"] = "pass"

    # risk
    if g.risk_blocker:
        fail("risk", f"blocker: {g.risk_blocker}")
        return GateOutcome(status, reasons, failed, missing)
    status["risk"] = "pass"

    # duplicate (unless differentiation is high enough)
    if g.duplicate_product and scores[Dimension.DIFFERENTIATION] < cfg.duplicate_exempt_differentiation - EPS:
        fail("duplicate", f"{g.duplicate_product} already offers the same core features "
             f"(Differentiation {scores[Dimension.DIFFERENTIATION]:g} < {cfg.duplicate_exempt_differentiation:g})")
        return GateOutcome(status, reasons, failed, missing)
    status["duplicate"] = "pass"
    return GateOutcome(status, reasons, None, missing)


# ---- sensitivity and what-if -----------------------------------------------------------

def sensitivity(scores: dict[Dimension, float], weights: dict[Dimension, float],
                confs: dict[Dimension, float], base: Verdict, cfg: VerdictConfig) -> dict:
    runs: list[dict] = []
    for dim in DIMENSIONS:
        for sign, label in ((1 + cfg.weight_shift, "+"), (1 - cfg.weight_shift, "-")):
            w = shift_weight(weights, dim, sign)
            v, s = score_verdict(scores, w, cfg)
            runs.append({"change": f"{dim} weight {label}{int(cfg.weight_shift * 100)}%",
                         "verdict": v.value, "score": round(s, 2)})
    least = min(DIMENSIONS, key=lambda d: (confs[d], DIMENSIONS.index(d)))
    for delta in (cfg.score_shift, -cfg.score_shift):
        moved = dict(scores)
        moved[least] = min(5.0, max(0.0, scores[least] + delta))
        v, s = score_verdict(moved, weights, cfg)
        runs.append({"change": f"{least} score {delta:+g} (least confident)",
                     "verdict": v.value, "score": round(s, 2)})
    flips = [r for r in runs if r["verdict"] != base.value]
    return {"runs": len(runs), "flipped": len(flips), "flips": flips}


def _stability(scores, weights, confs, base, cfg) -> tuple[str, dict]:
    sens = sensitivity(scores, weights, confs, base, cfg)
    return ("BORDERLINE" if sens["flipped"] else "STABLE"), sens


def what_would_make_go(scores: dict[Dimension, float], weights: dict[Dimension, float],
                       confs: dict[Dimension, float], base: Verdict,
                       cfg: VerdictConfig) -> list[WhatWouldMakeGo]:
    """Smallest single-dimension raise that changes the verdict (GO first; for a NO-GO with
    no way to GO, the raise that reaches PIVOT). Best option per dimension, smallest first."""
    target_order = (Verdict.GO, Verdict.PIVOT) if base == Verdict.NO_GO else (Verdict.GO,)
    for target in target_order:
        options: list[tuple[float, int, float, WhatWouldMakeGo]] = []
        for dim in DIMENSIONS:
            delta = cfg.whatif_step
            while scores[dim] + delta <= 5.0 + EPS:
                trial = dict(scores)
                trial[dim] = round(scores[dim] + delta, 6)
                v, total = score_verdict(trial, weights, cfg)
                if v == target:
                    stab, _ = _stability(trial, weights, confs, v, cfg)
                    options.append((delta, 0 if stab == "STABLE" else 1, -total, WhatWouldMakeGo(
                        change=f"Raise {LABEL[dim]} from {scores[dim]:g} to {trial[dim]:g}",
                        dimension=dim, new_score=round(total, 2), new_verdict=v,
                        stability=stab)))  # type: ignore[arg-type]
                    break
                delta += cfg.whatif_step
        if options:
            options.sort(key=lambda o: o[:3])
            return [o[3] for o in options[:3]]
    return []


# ---- entry points ----------------------------------------------------------------------

def _maps(req: VerdictRequest) -> tuple[dict[Dimension, float], dict[Dimension, float]]:
    by_dim = {s.dimension: s for s in req.scores}
    if len(req.scores) != len(DIMENSIONS) or set(by_dim) != set(DIMENSIONS):
        raise InvalidScores("exactly one score per dimension is required: "
                            + ", ".join(map(str, DIMENSIONS)))
    return ({d: by_dim[d].score for d in DIMENSIONS}, {d: by_dim[d].confidence for d in DIMENSIONS})


def evaluate(req: VerdictRequest, base_cfg: VerdictConfig) -> VerdictResult:
    cfg = base_cfg.merged(req.config_overrides)
    scores, confs = _maps(req)
    profile: StudentProfile = req.profile
    weights = {Dimension(k): v for k, v in cfg.weights[profile.goal.value].items()}
    conf = confidence(req.scores, req.gates.n_sources)
    common = dict(
        confidence=round(conf, 3),
        weights={str(d): weights[d] for d in DIMENSIONS},
        thresholds={"T_go": cfg.thresholds.T_go, "T_no": cfg.thresholds.T_no,
                    "floor": cfg.thresholds.floor},
        scores=req.scores, versions=cfg.versions)
    total = weighted_score(scores, weights)

    gates = run_gates(req.gates, scores, cfg)
    if gates.failed:
        verdict = Verdict.INSUFFICIENT if gates.failed == "evidence" or gates.missing else Verdict.NO_GO
        reason = gates.reasons[gates.failed]
        change = []
        if gates.failed == "feasibility" and not gates.missing:
            change = [WhatWouldMakeGo(change="Cut the scope or extend the schedule until the "
                                      "estimate fits your hours: " + reason)]
        if gates.failed == "duplicate":
            change = [WhatWouldMakeGo(change="Differentiate until Differentiation reaches "
                                      f"{cfg.duplicate_exempt_differentiation:g}, or pick another niche")]
        return VerdictResult(verdict=verdict, stability="STABLE", score=round(total, 2),
                             gates=gates.status, gate_reasons=gates.reasons, reason=reason,
                             missing=gates.missing, what_would_make_go=change,
                             sensitivity={"runs": 0, "flipped": 0, "flips": []}, **common)

    abstained = [s for s in req.scores if s.abstained]
    if abstained or conf < cfg.min_confidence - EPS:
        missing = [f"{LABEL[s.dimension]}: scorer abstained (no cited evidence)" for s in abstained]
        if not abstained:
            missing.append(f"overall confidence {conf:.2f} is below {cfg.min_confidence:.2f}")
        return VerdictResult(
            verdict=Verdict.INSUFFICIENT, stability="STABLE", score=round(total, 2),
            gates=gates.status, gate_reasons={}, missing=missing,
            reason="; ".join(missing), sensitivity={"runs": 0, "flipped": 0, "flips": []}, **common)

    verdict, total = score_verdict(scores, weights, cfg)
    weak = weakest(scores)
    stab, sens = _stability(scores, weights, confs, verdict, cfg)
    options = what_would_make_go(scores, weights, confs, verdict, cfg) if verdict != Verdict.GO else []
    if verdict == Verdict.GO:
        reason = f"score {total:.1f} >= T_go {cfg.thresholds.T_go:g} and no dimension below the floor"
    elif verdict == Verdict.PIVOT:
        below = scores[weak] < cfg.thresholds.floor - EPS
        reason = (f"{LABEL[weak]} is below the floor ({scores[weak]:g} < {cfg.thresholds.floor:g})"
                  if below and total >= cfg.thresholds.T_go - EPS else
                  f"score {total:.1f} is between T_no and T_go; weakest dimension: {LABEL[weak]}")
    else:
        reason = f"score {total:.1f} is below T_no {cfg.thresholds.T_no:g}"
    return VerdictResult(
        verdict=verdict, stability=stab, score=round(total, 2),  # type: ignore[arg-type]
        gates=gates.status, gate_reasons={}, reason=reason, weakest_dimension=weak,
        what_would_make_go=options, sensitivity=sens, **common)


def what_if(req: WhatIfRequest, cfg: VerdictConfig) -> VerdictResult:
    """Apply `changes` (dimension -> new score) and recompute everything."""
    changed = [s.model_copy(update={"score": min(5.0, max(0.0, req.changes.get(s.dimension, s.score)))})
               for s in req.scores]
    base = VerdictRequest(scores=changed, profile=req.profile, gates=req.gates,
                          config_overrides=req.config_overrides)
    return evaluate(base, cfg)
