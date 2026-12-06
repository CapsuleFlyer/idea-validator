"""M2 repositories: the ONLY place that knows how data is stored (Guide figure 1).

`Repo` is the interface the services use. `MemoryRepo` (this file) is for tests and for running with
no database; `SqlRepo` (sqlrepo.py) is the real one on Postgres. Both pass the same contract tests
(tests/test_repositories.py), so a service never knows which one it has.

Identity rule: the id of an idea is the run id of the Validate run that created it. Each later
version (a what-if the user applied) is a new row in idea_versions under the same idea id.
"""

from __future__ import annotations

import copy
import secrets
from datetime import UTC, datetime
from typing import Any, Protocol

from idv_common.schemas import StudentProfile


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def verdict_summary(result: dict[str, Any] | None) -> dict[str, Any]:
    """The few numbers history and compare show, taken from a stored Validate result."""
    v = (result or {}).get("verdict") or {}
    return {"verdict": v.get("verdict"), "score": v.get("score"), "confidence": v.get("confidence"),
            "stability": v.get("stability")}


class Repo(Protocol):
    # users and profiles
    def create_user(self, email: str, pw_hash: str) -> dict[str, Any] | None: ...
    def user_by_email(self, email: str) -> dict[str, Any] | None: ...
    def get_profile(self, user_id: str) -> tuple[StudentProfile, int] | None: ...
    def save_profile(self, user_id: str, profile: StudentProfile) -> int: ...
    # runs
    def create_run(self, run_id: str, user_id: str, kind: str, *, cached: bool = False,
                   payload: dict[str, Any] | None = None) -> None: ...
    def get_run(self, run_id: str) -> dict[str, Any] | None: ...
    def list_runs(self, user_id: str) -> list[dict[str, Any]]: ...
    def complete_run(self, run_id: str, status: str, *, error: str | None = None,
                     result: dict[str, Any] | None = None) -> None: ...
    # ideas and versions
    def save_version(self, idea_id: str, user_id: str, *, version: int, title: str, description: str,
                     source: str, niche: str | None, changes: dict[str, float] | None,
                     result: dict[str, Any]) -> None: ...
    def get_idea(self, idea_id: str) -> dict[str, Any] | None: ...
    def list_ideas(self, user_id: str) -> list[dict[str, Any]]: ...
    def list_versions(self, idea_id: str) -> list[dict[str, Any]]: ...
    def get_version(self, idea_id: str, version: int) -> dict[str, Any] | None: ...
    # approvals (U4) and the clarifying conversation (U5)
    def add_approval(self, run_id: str, action: str, decision: str) -> None: ...
    def list_approvals(self, run_id: str) -> list[dict[str, Any]]: ...
    def add_turn(self, run_id: str, question: str) -> int: ...
    def answer_turn(self, run_id: str, idx: int, answer: str) -> bool: ...
    def list_turns(self, run_id: str) -> list[dict[str, Any]]: ...
    def ping(self) -> bool: ...


class MemoryRepo:
    def __init__(self) -> None:
        self.users: dict[str, dict[str, Any]] = {}
        self.profiles: dict[str, tuple[StudentProfile, int]] = {}
        self.runs: dict[str, dict[str, Any]] = {}
        self.ideas: dict[str, dict[str, Any]] = {}
        self.versions: dict[str, dict[int, dict[str, Any]]] = {}
        self.approvals: list[dict[str, Any]] = []
        self.turns: dict[str, list[dict[str, Any]]] = {}

    def create_user(self, email, pw_hash):
        if email in self.users:
            return None
        self.users[email] = {"id": f"u_{secrets.token_hex(4)}", "email": email, "hash": pw_hash, "created_at": now()}
        return dict(self.users[email])

    def user_by_email(self, email):
        u = self.users.get(email)
        return dict(u) if u else None

    def get_profile(self, user_id):
        got = self.profiles.get(user_id)
        return (got[0].model_copy(deep=True), got[1]) if got else None

    def save_profile(self, user_id, profile):
        version = (self.profiles[user_id][1] + 1) if user_id in self.profiles else 1
        self.profiles[user_id] = (profile.model_copy(update={"user_id": user_id}, deep=True), version)
        return version

    def create_run(self, run_id, user_id, kind, *, cached=False, payload=None):
        self.runs[run_id] = {"run_id": run_id, "user_id": user_id, "kind": kind, "status": "queued", "error": None,
                             "cached": cached, "payload": copy.deepcopy(payload or {}), "result": None, "created_at": now(), "finished_at": None}

    def get_run(self, run_id):
        r = self.runs.get(run_id)
        return copy.deepcopy(r) if r else None

    def list_runs(self, user_id):
        return [copy.deepcopy(r) for r in self.runs.values() if r["user_id"] == user_id]

    def complete_run(self, run_id, status, *, error=None, result=None):
        r = self.runs[run_id]
        r.update(status=status, error=error, result=copy.deepcopy(result), finished_at=now())

    def save_version(self, idea_id, user_id, *, version, title, description, source, niche, changes, result):
        self.ideas.setdefault(idea_id, {"id": idea_id, "user_id": user_id, "title": title, "description": description,
                                        "source": source, "niche": niche, "created_at": now()})
        self.versions.setdefault(idea_id, {})[version] = {
            "idea_id": idea_id, "version": version, "text": description, "changes": changes or {},
            "result": copy.deepcopy(result), "created_at": now(), **verdict_summary(result)}

    def get_idea(self, idea_id):
        i = self.ideas.get(idea_id)
        return {**i, "latest_version": max(self.versions[idea_id])} if i else None

    def list_ideas(self, user_id):
        out = []
        for i in self.ideas.values():
            if i["user_id"] == user_id:
                latest = self.versions[i["id"]][max(self.versions[i["id"]])]
                out.append({**i, "latest_version": latest["version"], **verdict_summary(latest["result"])})
        return sorted(out, key=lambda x: x["created_at"], reverse=True)

    def list_versions(self, idea_id):
        return [{k: v for k, v in ver.items() if k != "result"} for _, ver in sorted(self.versions.get(idea_id, {}).items())]

    def get_version(self, idea_id, version):
        v = self.versions.get(idea_id, {}).get(version)
        return copy.deepcopy(v) if v else None

    def add_approval(self, run_id, action, decision):
        self.approvals.append({"run_id": run_id, "action": action, "decision": decision, "created_at": now()})

    def list_approvals(self, run_id):
        return [dict(a) for a in self.approvals if a["run_id"] == run_id]

    def add_turn(self, run_id, question):
        turns = self.turns.setdefault(run_id, [])
        turns.append({"idx": len(turns), "question": question, "answer": None})
        return len(turns) - 1

    def answer_turn(self, run_id, idx, answer):
        turns = self.turns.get(run_id, [])
        if idx < 0 or idx >= len(turns) or turns[idx]["answer"] is not None:
            return False
        turns[idx]["answer"] = answer
        return True

    def list_turns(self, run_id):
        return [dict(t) for t in self.turns.get(run_id, [])]

    def ping(self):
        return True
