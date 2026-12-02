#!/usr/bin/env python3
"""Write services/kb/data/seed_cards.jsonl: a SMALL SYNTHETIC set of idea cards so the whole
system (and the eval harness) runs end to end before the scouts have collected real data.

These cards are invented. Their URLs use the reserved `.invalid` TLD on purpose, so nothing
here can be mistaken for real evidence. The submission needs >= 1,500 REAL cards from >= 3
sources (description M6i): run the scouts (services/scouts) to get them, then delete the seed.
"""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "services/kb/data/seed_cards.jsonl"

# (niche, name, summary, problem, source, stage, funding_usd, published)
ROWS = [
    # education: strong demand, several platforms, one big competitor
    ("education", "SlideCards", "Turns lecture slides into spaced-repetition flashcards.", "Students retype slides into flashcards by hand and give up after week three.", "hackernews", "launched", 0, "2026-03-02"),
    ("education", "Ask HN: slides to flashcards?", "Thread asking for a tool that makes flashcards from PDF slides.", "Exporting slides to flashcards is slow; existing tools mangle formulas and diagrams.", "hackernews", "unknown", None, "2026-05-11"),
    ("education", "r/GradSchool flashcard pain", "Reddit thread on flashcard fatigue before exams.", "Making flashcards takes longer than studying; people want automatic card generation from notes.", "reddit", "unknown", None, "2026-06-20"),
    ("education", "StudyLoop", "Funded study app with AI flashcards for medical students.", "Medical students need cards from lecture recordings; incumbent apps are expensive.", "producthunt", "seed", 1500000, "2026-02-14"),
    ("education", "open-flashcards", "Open-source CLI that converts markdown notes to Anki decks.", "Anki import formats are painful; no support for slide decks.", "github", "launched", 0, "2026-01-09"),
    ("education", "r/Anki import complaints", "Users complain Anki cannot import slide decks with images.", "Image occlusion and slide import are manual and break formatting.", "reddit", "unknown", None, "2026-07-02"),
    # devtools: moderate demand, crowded
    ("devtools", "LogLens", "Hosted log search for small teams.", "Small teams cannot afford enterprise log tools and grep stops scaling.", "producthunt", "launched", 4000000, "2025-11-05"),
    ("devtools", "tailscope", "Open-source log viewer for containers.", "kubectl logs is awkward for many pods.", "github", "launched", 0, "2026-02-21"),
    ("devtools", "Show HN: grep for k8s", "A CLI to search logs across pods.", "Searching across pods requires stern, scripts or paid tools.", "hackernews", "launched", 0, "2026-04-18"),
    ("devtools", "Datadog alternatives thread", "Thread about cheaper observability.", "Observability bills grow faster than usage; teams look for cheap logs.", "reddit", "unknown", None, "2026-05-30"),
    ("devtools", "ObserveCo", "Funded observability platform with AI triage.", "Incident triage still manual.", "hackernews", "series_a", 25000000, "2025-09-12"),
    # health: risky domain
    ("health", "SymptomBuddy", "App that stores symptom diaries and shares them with clinics.", "Patients forget symptom details at appointments.", "producthunt", "launched", 800000, "2026-01-28"),
    ("health", "Ask HN: building health apps", "Thread on HIPAA and GDPR obligations for symptom trackers.", "Storing health data triggers legal obligations most students underestimate.", "hackernews", "unknown", None, "2026-03-15"),
    ("health", "r/ChronicIllness tracking", "Posts asking for simple symptom trackers.", "Existing trackers are complicated and leak data to advertisers.", "reddit", "unknown", None, "2026-06-04"),
    # campus mobility: strong gap, small
    ("campus", "ShuttleSpot", "Live bus tracking for one university.", "Campus shuttle apps break and show wrong arrival times.", "github", "launched", 0, "2026-02-02"),
    ("campus", "r/university shuttle rants", "Students complain about shuttle arrival times.", "No reliable live ETA for campus shuttles; every campus builds its own.", "reddit", "unknown", None, "2026-04-09"),
    ("campus", "Show HN: GTFS for campuses", "A hobby project turning shuttle GPS into GTFS-realtime.", "Small campuses lack GTFS feeds so Google Maps cannot show shuttles.", "hackernews", "launched", 0, "2026-05-05"),
    ("campus", "CampusRide", "Funded shuttle platform for large universities.", "Large universities buy fleet software; small ones are ignored.", "producthunt", "seed", 2200000, "2026-01-17"),
    # finance: regulated
    ("finance", "SplitEasy", "Expense splitting for roommates.", "Roommates argue about shared bills.", "producthunt", "launched", 3000000, "2025-08-01"),
    ("finance", "payments API thread", "Thread about card payments compliance.", "Taking payments requires PCI compliance and a licensed processor.", "hackernews", "unknown", None, "2026-02-26"),
    # thin niche: only one weak mention (insufficient evidence demo)
    ("pottery", "ClayLog", "Glaze recipe notebook for potters.", "Potters track glaze tests on paper.", "reddit", "unknown", None, "2022-09-10"),
    # accessibility
    ("accessibility", "AltTextAI", "Generates alt text for images in documents.", "Documents lack alt text; manual authoring is tedious.", "producthunt", "launched", 600000, "2026-03-22"),
    ("accessibility", "a11y-check", "Open-source linter for accessible slides.", "Slide decks fail accessibility checks.", "github", "launched", 0, "2026-05-14"),
    ("accessibility", "Ask HN: PDF accessibility", "Thread on tagging PDFs for screen readers.", "PDF accessibility tagging is slow and expensive for universities.", "hackernews", "unknown", None, "2026-06-12"),
    ("accessibility", "r/blind document pain", "Posts about untagged PDFs from universities.", "Screen readers cannot read most course PDFs.", "reddit", "unknown", None, "2026-07-19"),
    # climate
    ("climate", "CarbonCart", "Shows carbon cost of grocery baskets.", "Shoppers cannot see product footprints.", "producthunt", "seed", 900000, "2026-01-05"),
    ("climate", "open-footprint", "Open dataset of product footprints.", "Footprint data is scattered and incomplete.", "github", "launched", 0, "2026-03-30"),
    ("climate", "r/zerowaste data wish", "People want a shared dataset of product footprints.", "No trustworthy per-product footprint API.", "reddit", "unknown", None, "2026-05-27"),
]


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w") as fh:
        for i, (niche, name, summary, problem, source, stage, funding, published) in enumerate(ROWS):
            card = {
                "id": f"seed_{i:03d}", "name": name, "summary": summary, "problem": problem,
                "customer": "students" if niche in ("education", "campus") else "small teams",
                "niche_tags": [niche], "stage": stage, "funding_usd": funding, "source": source,
                "url": f"https://seed.invalid/{source}/{i:03d}", "published_at": published,
                "fetched_at": "2026-11-30T00:00:00Z",
                "text": f"{summary} {problem}",
            }
            fh.write(json.dumps(card) + "\n")
    print(f"wrote {len(ROWS)} synthetic cards to {OUT}")


if __name__ == "__main__":
    main()
