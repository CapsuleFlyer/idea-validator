"""Card store: JSONL snapshot on a volume (the 'snapshot of your card data so the system does
not depend on a website being up', Guide section 5), dedupe by normalised URL then name, and
an ingestion-run log (added / updated / dropped)."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from idv_common.schemas import IdeaCard, now_iso


def normalise_url(url: str) -> str:
    p = urlsplit(url.strip().lower())
    return f"{p.netloc}{p.path.rstrip('/')}" + (f"?{p.query}" if "item" in p.query or "id=" in p.query else "")


def normalise_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())


class CardStore:
    def __init__(self, directory: str = "") -> None:
        self.dir = Path(directory) if directory else None
        self.cards: dict[str, IdeaCard] = {}
        self._by_url: dict[str, str] = {}
        self._by_name: dict[tuple[str, str], str] = {}
        if self.dir:
            self.dir.mkdir(parents=True, exist_ok=True)
            self._load()

    def _load(self) -> None:
        path = self.dir / "cards.jsonl"        # type: ignore[operator]
        if path.exists():
            for line in path.read_text().splitlines():
                if line.strip():
                    self._index(IdeaCard.model_validate_json(line))

    def _index(self, c: IdeaCard) -> None:
        self.cards[c.id] = c
        self._by_url[normalise_url(c.url)] = c.id
        self._by_name[(c.source, normalise_name(c.name))] = c.id

    def find_duplicate(self, c: IdeaCard) -> str | None:
        return self._by_url.get(normalise_url(c.url)) or self._by_name.get((c.source, normalise_name(c.name)))

    def add(self, cards: list[IdeaCard]) -> dict:
        """Returns {'added': [cards], 'dropped': [(id, reason)]}. Repeatable without duplicates."""
        added: list[IdeaCard] = []
        dropped: list[tuple[str, str]] = []
        for c in cards:
            if not c.text.strip() and not c.summary.strip():
                dropped.append((c.id, "empty text"))
            elif dup := self.find_duplicate(c):
                dropped.append((c.id, f"duplicate of {dup}"))
            else:
                c = c.model_copy(update={"fetched_at": c.fetched_at or now_iso()})
                self._index(c)
                added.append(c)
        if self.dir and added:
            with (self.dir / "cards.jsonl").open("a") as fh:
                for c in added:
                    fh.write(c.model_dump_json() + "\n")
        return {"added": added, "dropped": dropped}

    def log_run(self, source: str, added: int, dropped: int) -> dict:
        run = {"run_id": f"ing_{now_iso()}", "source": source, "added": added, "dropped": dropped,
               "total_cards": len(self.cards)}
        if self.dir:
            with (self.dir / "ingestion_runs.jsonl").open("a") as fh:
                fh.write(json.dumps(run) + "\n")
        return run

    def filter_ids(self, niche: str | None = None, source: str | None = None,
                   date_from: str | None = None, date_to: str | None = None) -> set[str]:
        out = set()
        for c in self.cards.values():
            if niche and niche not in c.niche_tags:
                continue
            if source and c.source != source:
                continue
            d = (c.published_at or "")[:10]
            if date_from and d and d < date_from:
                continue
            if date_to and d and d > date_to:
                continue
            out.add(c.id)
        return out

    def stats(self) -> dict:
        by_source = Counter(c.source for c in self.cards.values())
        by_niche: Counter[str] = Counter(t for c in self.cards.values() for t in c.niche_tags)
        fetched = sorted(c.fetched_at for c in self.cards.values() if c.fetched_at)
        return {"cards": len(self.cards), "by_source": dict(by_source), "by_niche": dict(by_niche),
                "latest_fetch": fetched[-1] if fetched else None,
                "oldest_fetch": fetched[0] if fetched else None}
