"""Drift report (Guide section 7): after each ingestion, data freshness, niche coverage and a
shift in the verdict distribution. Pure functions over numbers the kb and eval already have,
so it is cheap to test and to run as a Job step."""

from __future__ import annotations

from collections import Counter


def distribution(verdicts: list[str]) -> dict[str, float]:
    n = len(verdicts) or 1
    return {k: v / n for k, v in Counter(verdicts).items()}


def total_variation(a: dict[str, float], b: dict[str, float]) -> float:
    """Half the L1 distance between two verdict distributions: 0 = same, 1 = disjoint."""
    keys = set(a) | set(b)
    return 0.5 * sum(abs(a.get(k, 0.0) - b.get(k, 0.0)) for k in keys)


def drift_report(stats: dict, baseline_verdicts: list[str], current_verdicts: list[str],
                 max_age_days: float = 2.0, min_niche_cards: int = 3, max_shift: float = 0.2) -> dict:
    thin = sorted(n for n, c in stats.get("by_niche", {}).items() if c < min_niche_cards)
    shift = total_variation(distribution(baseline_verdicts), distribution(current_verdicts))
    age = stats.get("freshness_age_days")
    flags = []
    if age is not None and age > max_age_days:
        flags.append(f"data is {age:.1f} days old (limit {max_age_days:g})")
    if thin:
        flags.append(f"{len(thin)} niche(s) below {min_niche_cards} cards")
    if shift > max_shift:
        flags.append(f"verdict distribution moved by {shift:.2f} (limit {max_shift:g})")
    return {"freshness_age_days": age, "cards": stats.get("cards"), "thin_niches": thin,
            "verdict_shift": round(shift, 3), "flags": flags, "ok": not flags}
