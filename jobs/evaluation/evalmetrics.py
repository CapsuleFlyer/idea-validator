"""Pure metric helpers shared by the eval harness and the tuning script (no network, no httpx)."""

from __future__ import annotations

from collections import Counter

CLASSES = ["GO", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE"]


def confusion(pairs: list[tuple[str, str]]) -> dict[str, dict[str, int]]:
    """rows = human verdict, columns = system verdict."""
    m = {h: {p: 0 for p in CLASSES} for h in CLASSES}
    for human, pred in pairs:
        m[human][pred] += 1
    return m


def summarise(pairs: list[tuple[str, str]]) -> dict:
    n = len(pairs) or 1
    return {
        "n": len(pairs), "agreement": round(sum(h == p for h, p in pairs) / n, 3),
        # calling GO on an idea the humans marked NO-GO is worse than missing a good idea (Guide 10.3)
        "false_go": sum(1 for h, p in pairs if p == "GO" and h == "NO-GO"),
        "missed_go": sum(1 for h, p in pairs if h == "GO" and p != "GO"),
        "confusion": confusion(pairs), "predicted": dict(Counter(p for _, p in pairs)),
    }


def format_confusion(m: dict[str, dict[str, int]], title: str = "") -> str:
    """Plain-text matrix for the terminal / report appendix. Rows: human. Columns: system."""
    short = {"GO": "GO", "PIVOT": "PIVOT", "NO-GO": "NO-GO", "INSUFFICIENT_EVIDENCE": "INSUFF"}
    w = 8
    lines = [title] if title else []
    lines.append("human \\ system".ljust(16) + "".join(short[c].rjust(w) for c in CLASSES))
    for h in CLASSES:
        lines.append(short[h].ljust(16) + "".join(str(m[h][p]).rjust(w) for p in CLASSES))
    return "\n".join(lines)
