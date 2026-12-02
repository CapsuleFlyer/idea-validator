"""M7 Niche and Trend Analyst: cluster cards into named niches, build monthly time series,
classify each niche rising / flat / saturated, and list GAPS (complaints with no funded
product) that feed the Ideator (M8) and the scorers (M9)."""

from __future__ import annotations

from collections import Counter, defaultdict

from idv_common.schemas import IdeaCard

from .features import COMPLAINT_CUES

RISING, FLAT, SATURATED, EMERGING = "rising", "flat", "saturated", "emerging"


def month(card: IdeaCard) -> str | None:
    return (card.published_at or "")[:7] or None


def slope(series: list[float]) -> float:
    """Least-squares slope of a series, relative to its mean (0 = flat, 0.3 = +30 % per month)."""
    n = len(series)
    if n < 2 or not sum(series):
        return 0.0
    xs = range(n)
    mx, my = (n - 1) / 2, sum(series) / n
    den = sum((x - mx) ** 2 for x in xs)
    return sum((x - mx) * (y - my) for x, y in zip(xs, series)) / den / my if den else 0.0


def analyse(cards: list[IdeaCard], months: int = 12) -> dict:
    by_niche: dict[str, list[IdeaCard]] = defaultdict(list)
    for c in cards:
        for tag in c.niche_tags or ["untagged"]:
            by_niche[tag].append(c)
    all_months = sorted({m for c in cards if (m := month(c))})[-months:]
    niches = []
    for name, group in sorted(by_niche.items()):
        counts = Counter(m for c in group if (m := month(c)))
        series = [float(counts.get(m, 0)) for m in all_months]
        sl = slope(series)
        funded = [c for c in group if (c.funding_usd or 0) > 0 or c.stage in ("seed", "series_a", "series_b")]
        products = [c for c in group if c.stage in ("launched", "seed", "series_a", "series_b")]
        platforms = {c.source for c in group}
        if len(products) >= 4 and len(funded) >= 2:
            status = SATURATED
        elif sl > 0.15:
            status = RISING
        elif len(group) < 3:
            status = EMERGING
        else:
            status = FLAT
        niches.append({"niche": name, "size": len(group), "platforms": sorted(platforms),
                       "trend_slope": round(sl, 3), "status": status, "funded_products": len(funded),
                       "series": dict(zip(all_months, series))})
    gaps = find_gaps(by_niche)
    return {"niches": niches, "gaps": gaps, "months": all_months}


def find_gaps(by_niche: dict[str, list[IdeaCard]]) -> list[dict]:
    """A gap = a complaint card (a discussion, not a product) in a niche where no FUNDED
    product addresses it. Each gap lists the card ids it came from, so an idea built on it
    can cite its gap evidence (M8 'Must have')."""
    gaps = []
    for name, group in by_niche.items():
        funded = [c for c in group if (c.funding_usd or 0) > 0]
        complaints = [c for c in group if c.stage in ("unknown", "") and
                      any(cue in f"{c.problem} {c.text}".lower() for cue in COMPLAINT_CUES)]
        if complaints:
            gaps.append({"niche": name, "problem": complaints[0].problem or complaints[0].summary,
                         "evidence_ids": [c.id for c in complaints][:5],
                         "n_complaints": len(complaints), "n_funded_competitors": len(funded)})
    gaps.sort(key=lambda g: (-g["n_complaints"], g["n_funded_competitors"]))
    return gaps
