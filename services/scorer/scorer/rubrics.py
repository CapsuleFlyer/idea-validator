"""Versioned rubric files (one per dimension, anchors for every score 0-5). A change to a
rubric means a new `version:` and a new evaluation run; every verdict records the versions."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from idv_common.schemas import Dimension


@dataclass(frozen=True)
class Rubric:
    dimension: Dimension
    version: int
    anchors: dict[int, str]
    features: list[str]
    examples: list[dict[str, Any]]

    @property
    def id(self) -> str:
        return f"{self.dimension}@v{self.version}"

    def anchor_text(self) -> str:
        return "\n".join(f"{level}: {self.anchors[level]}" for level in sorted(self.anchors, reverse=True))


def load_rubrics(directory: str) -> dict[Dimension, Rubric]:
    out: dict[Dimension, Rubric] = {}
    for path in sorted(Path(directory).glob("*.yaml")):
        raw = yaml.safe_load(path.read_text())
        dim = Dimension(raw["dimension"])
        anchors = {int(k): str(v) for k, v in raw["anchors"].items()}
        if set(anchors) != {0, 1, 2, 3, 4, 5}:
            raise ValueError(f"{path.name}: needs an anchor for every score 0-5")
        out[dim] = Rubric(dim, int(raw["version"]), anchors, list(raw.get("features", [])),
                          list(raw.get("examples", [])))
    missing = set(Dimension) - set(out)
    if missing:
        raise ValueError(f"missing rubrics: {sorted(map(str, missing))}")
    return out
