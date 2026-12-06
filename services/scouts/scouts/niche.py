"""Crude keyword niche tagger shared by every source. M7 clusters properly later; this just
gives each card the tags the filters and the niche statistics need."""

from __future__ import annotations

import re

# Original substring rules (kept as they were so existing behaviour does not change).
_SUBSTRING = {"education": ("student", "flashcard", "course", "learn", "anki"),
              "devtools": ("cli", "api", "debug", "logs", "devops", "kubernetes"),
              "health": ("health", "medical", "patient", "symptom"),
              "finance": ("payment", "invoice", "bank", "budget"),
              "accessibility": ("accessib", "screen reader", "a11y"),
              "climate": ("carbon", "climate", "energy")}
# Added rules use whole words so short words like "ai" cannot match inside other words.
_WORDS = {"ai": ("ai", "llm", "gpt", "machine learning", "chatbot"),
          "productivity": ("productivity", "notes", "todo", "calendar", "planner"),
          "security": ("security", "privacy", "encryption", "password"),
          "ecommerce": ("ecommerce", "shop", "store", "marketplace"),
          "gaming": ("game", "games", "gaming"),
          "social": ("social", "community", "chat", "messaging"),
          "data": ("database", "analytics", "dashboard", "dataset"),
          "design": ("design", "figma", "ui kit", "icons")}
_WORD_RES = {n: re.compile(r"\b(?:" + "|".join(re.escape(w) for w in ws) + r")\b") for n, ws in _WORDS.items()}


def niche_of(text: str) -> list[str]:
    t = text.lower()
    tags = [n for n, words in _SUBSTRING.items() if any(w in t for w in words)]
    tags += [n for n, rx in _WORD_RES.items() if rx.search(t)]
    return tags or ["general"]
