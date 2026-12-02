"""Verdict rules: weights, thresholds, floor, confidence limit. They live in a ConfigMap
(k8s/base/configmap.yaml, mounted as a JSON file), never in code, so tuning (Guide section 10)
is a config change with a new `versions.profile_weights`, not a rebuild."""

from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path
from typing import Any

from idv_common.schemas import DIMENSIONS, Goal
from pydantic import BaseModel, Field, model_validator

DEFAULT_WEIGHTS: dict[str, dict[str, float]] = {
    # description 5.3 starting presets; order: demand, competition, differentiation,
    # feasibility, risk, learning. You may change them and must justify it (ADR).
    "startup":        dict(zip(map(str, DIMENSIONS), (25, 20, 20, 15, 15, 5))),
    "portfolio":      dict(zip(map(str, DIMENSIONS), (15, 15, 15, 25, 10, 20))),
    "course_project": dict(zip(map(str, DIMENSIONS), (10, 10, 15, 35, 10, 20))),
}


class Thresholds(BaseModel):
    T_go: float = 70.0
    T_no: float = 50.0
    floor: float = 1.5

    @model_validator(mode="after")
    def _order(self) -> Thresholds:
        if self.T_no > self.T_go:
            raise ValueError("T_no must not exceed T_go")
        return self


class VerdictConfig(BaseModel):
    weights: dict[str, dict[str, float]] = Field(default_factory=lambda: deepcopy(DEFAULT_WEIGHTS))
    thresholds: Thresholds = Field(default_factory=Thresholds)
    min_confidence: float = 0.5
    min_sources: int = 3
    min_platforms: int = 2
    duplicate_exempt_differentiation: float = 3.0
    weight_shift: float = 0.2          # sensitivity: each weight moved up and down by 20 %
    score_shift: float = 1.0           # sensitivity: least confident score moved by one point
    whatif_step: float = 0.5
    versions: dict[str, str] = Field(
        default_factory=lambda: {"engine": "m11@v1", "rubrics": "r1", "profile_weights": "w1"})

    @model_validator(mode="after")
    def _weights(self) -> VerdictConfig:
        for goal in Goal:
            w = self.weights.get(goal.value)
            if w is None or set(w) != {str(d) for d in DIMENSIONS}:
                raise ValueError(f"weights for {goal.value} must name all six dimensions")
            if abs(sum(w.values()) - 100) > 1e-6:
                raise ValueError(f"weights for {goal.value} must add to 100, got {sum(w.values())}")
        return self

    def merged(self, overrides: dict[str, Any] | None) -> VerdictConfig:
        """A copy with `overrides` applied (used by the tuning harness, never by users)."""
        if not overrides:
            return self
        data = _deep_merge(self.model_dump(), overrides)
        return VerdictConfig.model_validate(data)


def _deep_merge(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: str | None = None) -> VerdictConfig:
    path = path or os.environ.get("VERDICT_CONFIG_PATH", "")
    if path and Path(path).is_file():
        return VerdictConfig.model_validate(json.loads(Path(path).read_text()))
    return VerdictConfig()
