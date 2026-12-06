"""M2 service layer: the rules (ownership, caching, versions, compare). Routes call these; these call
the repository and the orchestrator. Nothing here knows about HTTP status codes except ApiError."""

from __future__ import annotations

import asyncio
import copy
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from idv_common.appkit import ApiError
from idv_common.schemas import Claim, IdeaIn, StudentProfile
from idv_common.trace import new_run_id

from .cache import VerdictCache, verdict_key
from .repositories import Repo
from .security import hash_password, make_token, read_token, verify_password

log = logging.getLogger("gateway.services")

DIMENSIONS = ["demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"]
OrchCall = Callable[..., Awaitable[httpx.Response]]


class Accounts:
    def __init__(self, repo: Repo, secret: str) -> None:
        self.repo, self.secret = repo, secret

    def register(self, email: str, password: str) -> dict[str, str]:
        user = self.repo.create_user(email, hash_password(password))
        if user is None:
            raise ApiError(409, "exists", "that email is already registered")
        return {"user_id": user["id"], "token": make_token(self.secret, user["id"])}

    def login(self, email: str, password: str) -> dict[str, str]:
        u = self.repo.user_by_email(email)
        if not u or not verify_password(password, u["hash"]):
            raise ApiError(401, "bad_credentials", "wrong email or password")
        return {"user_id": u["id"], "token": make_token(self.secret, u["id"])}

    def user_of(self, authorization: str | None) -> str:
        uid = read_token(self.secret, (authorization or "").removeprefix("Bearer ").strip())
        if not uid:
            raise ApiError(401, "unauthorized", "log in first")
        return uid

    def profile(self, uid: str) -> tuple[StudentProfile, int]:
        got = self.repo.get_profile(uid)
        return got if got else (StudentProfile(user_id=uid), 0)

    def save_profile(self, uid: str, profile: StudentProfile) -> StudentProfile:
        self.repo.save_profile(uid, profile)
        return self.profile(uid)[0]


class Ideas:
    def __init__(self, repo: Repo, cache: VerdictCache, accounts: Accounts, orch: OrchCall,
                 versions: dict[str, str], poll_seconds: float = 1.0, watch_seconds: float = 900.0) -> None:
        self.repo, self.cache, self.accounts, self.orch = repo, cache, accounts, orch
        self.versions, self.poll, self.watch_seconds = versions, poll_seconds, watch_seconds
        self._tasks: set[asyncio.Task] = set()
        self._lock = asyncio.Lock()

    # -- starting runs -----------------------------------------------------------------------
    async def start_validate(self, uid: str, idea: IdeaIn) -> dict[str, str]:
        profile, pv = self.accounts.profile(uid)
        key = verdict_key(idea, profile, pv, self.versions)
        payload = {"idea": idea.model_dump(), "cache_key": key, "profile_version": pv}
        hit = await self.cache.get(key)
        if hit is not None:
            run_id = new_run_id()
            self.repo.create_run(run_id, uid, "validate", cached=True, payload=payload)
            self.repo.complete_run(run_id, "done", result=hit)
            self._persist(self.repo.get_run(run_id))
            return {"run_id": run_id, "cache": "hit"}
        run_id = await self._start_in_orchestrator("validate", uid, profile,
                                                   {"idea": idea.model_dump(), "versions": self.versions}, payload)
        return {"run_id": run_id, "cache": "miss"}

    async def start_discover(self, uid: str, niche: str | None) -> dict[str, str]:
        profile, _ = self.accounts.profile(uid)
        run_id = await self._start_in_orchestrator("discover", uid, profile, {"niche": niche}, {"niche": niche})
        return {"run_id": run_id, "cache": "miss"}

    async def _start_in_orchestrator(self, kind: str, uid: str, profile: StudentProfile,
                                     extra: dict[str, Any], payload: dict[str, Any]) -> str:
        run_id = new_run_id()
        r = await self.orch("POST", "/runs", json={"run_id": run_id, "kind": kind,
                                                   "profile": profile.model_dump(mode="json"), **extra})
        if r.status_code >= 400:
            raise ApiError(r.status_code, "run_rejected", r.text[:200])
        self.repo.create_run(run_id, uid, kind, payload=payload)
        task = asyncio.create_task(self._watch(run_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return run_id

    async def _watch(self, run_id: str) -> None:
        """Save the result as soon as the run ends, even if nobody is looking at it."""
        deadline = time.monotonic() + self.watch_seconds
        while time.monotonic() < deadline:
            await asyncio.sleep(self.poll)
            view = await self.sync(run_id)
            if view is None or view["status"] in ("done", "failed"):
                return

    # -- reading runs ------------------------------------------------------------------------
    def owned_run(self, run_id: str, uid: str) -> dict[str, Any]:
        run = self.repo.get_run(run_id)
        if run is None or run["user_id"] != uid:
            raise ApiError(404, "not_found", "no such run")
        return run

    @staticmethod
    def _view(run: dict[str, Any], events: int = 0) -> dict[str, Any]:
        return {"run_id": run["run_id"], "kind": run["kind"], "status": run["status"], "error": run["error"],
                "result": run["result"], "events": events, "cached": run["cached"]}

    async def sync(self, run_id: str) -> dict[str, Any] | None:
        run = self.repo.get_run(run_id)
        if run is None:
            return None
        if run["status"] in ("done", "failed"):
            return self._view(run, len((run["result"] or {}).get("evidence", [])) if run["cached"] else 0)
        try:
            r = await self.orch("GET", f"/runs/{run_id}")
        except ApiError:
            return self._view(run)                      # orchestrator unreachable: say what we know
        if r.status_code == 404:
            async with self._lock:
                self.repo.complete_run(run_id, "failed", error="run lost: the orchestrator restarted")
            return self._view(self.repo.get_run(run_id))     # type: ignore[arg-type]
        if r.status_code >= 400:
            return self._view(run)
        st = r.json()
        if st["status"] in ("done", "failed"):
            async with self._lock:
                if self.repo.get_run(run_id)["status"] not in ("done", "failed"):   # type: ignore[index]
                    self.repo.complete_run(run_id, st["status"], error=st.get("error"), result=st.get("result"))
                    await self._after_done(self.repo.get_run(run_id))                # type: ignore[arg-type]
            return self._view(self.repo.get_run(run_id), st.get("events", 0))        # type: ignore[arg-type]
        return {**self._view(run, st.get("events", 0)), "status": st["status"]}

    async def _after_done(self, run: dict[str, Any]) -> None:
        self._persist(run)
        if run["kind"] == "validate" and run["status"] == "done" and run["result"] and not run["cached"]:
            await self.cache.set(run["payload"]["cache_key"], run["result"])

    def _persist(self, run: dict[str, Any] | None) -> None:
        """A finished Validate run becomes an idea with version 1."""
        if not run or run["kind"] != "validate" or run["status"] != "done" or not run["result"]:
            return
        idea = run["payload"]["idea"]
        self.repo.save_version(run["run_id"], run["user_id"], version=1, title=idea["title"],
                               description=idea["description"], source=idea.get("source", "own"),
                               niche=idea.get("niche"), changes=None, result=run["result"])

    # -- ideas, versions, compare (U9) -------------------------------------------------------
    def owned_idea(self, idea_id: str, uid: str) -> dict[str, Any]:
        idea = self.repo.get_idea(idea_id)
        if idea is None or idea["user_id"] != uid:
            raise ApiError(404, "not_found", "no such idea")
        return idea

    def history(self, uid: str) -> dict[str, Any]:
        runs = [{"run_id": r["run_id"], "kind": r["kind"], "status": r["status"], "cached": r["cached"],
                 "created_at": r["created_at"]} for r in self.repo.list_runs(uid)]
        return {"runs": runs, "ideas": self.repo.list_ideas(uid)}

    def versions_of(self, idea_id: str, uid: str) -> dict[str, Any]:
        idea = self.owned_idea(idea_id, uid)
        return {"idea": idea, "versions": self.repo.list_versions(idea_id)}

    def _pick(self, ref: str, uid: str) -> dict[str, Any]:
        """`ref` is an idea id, or `idea_id@2` for one version. Without @ the latest version is used."""
        idea_id, _, ver = ref.partition("@")
        idea = self.owned_idea(idea_id, uid)
        if ver and not ver.isdigit():
            raise ApiError(400, "validation_error", f"bad version in {ref!r}")
        version = self.repo.get_version(idea_id, int(ver) if ver else idea["latest_version"])
        if version is None:
            raise ApiError(404, "not_found", f"no version {ver} of that idea")
        return {"idea": idea, "version": version}

    def compare(self, uid: str, a: str, b: str) -> dict[str, Any]:
        left, right = self._pick(a, uid), self._pick(b, uid)

        def scores(side: dict[str, Any]) -> dict[str, dict[str, Any]]:
            rows = (side["version"]["result"] or {}).get("verdict", {}).get("scores") or []
            return {str(s["dimension"]): s for s in rows}

        sl, sr = scores(left), scores(right)
        rows = []
        for dim in DIMENSIONS:
            x, y = sl.get(dim), sr.get(dim)
            rows.append({"dimension": dim, "a": x["score"] if x else None, "b": y["score"] if y else None,
                         "a_confidence": x["confidence"] if x else None, "b_confidence": y["confidence"] if y else None,
                         "difference": round(y["score"] - x["score"], 2) if x and y else None})

        def head(side: dict[str, Any]) -> dict[str, Any]:
            v = side["version"]
            return {"idea_id": side["idea"]["id"], "title": side["idea"]["title"], "version": v["version"],
                    "verdict": v["verdict"], "score": v["score"], "confidence": v["confidence"],
                    "stability": v["stability"]}

        return {"a": head(left), "b": head(right), "dimensions": rows}

    # -- what-if (U7) and challenge (U8) -----------------------------------------------------
    async def whatif(self, uid: str, idea_id: str, changes: dict[str, float], apply: bool) -> dict[str, Any]:
        idea = self.owned_idea(idea_id, uid)
        latest = self.repo.get_version(idea_id, idea["latest_version"])
        result = (latest or {}).get("result") or {}
        if not result.get("inputs"):
            raise ApiError(409, "not_ready", "this idea has no verdict to change yet")
        r = await self.orch("POST", "/whatif", json={"inputs": result["inputs"], "changes": changes})
        if r.status_code >= 400:
            raise ApiError(r.status_code, "whatif_failed", r.text[:200])
        verdict = r.json()
        out: dict[str, Any] = {**verdict, "applied": False, "version": None}
        if apply:
            new = copy.deepcopy(result)
            new["verdict"] = verdict
            new["scores"] = verdict["scores"]
            new["inputs"] = {**result["inputs"], "scores": verdict["scores"]}
            number = idea["latest_version"] + 1
            self.repo.save_version(idea_id, uid, version=number, title=idea["title"], description=idea["description"],
                                   source=idea["source"], niche=idea["niche"], changes=changes, result=new)
            out.update(applied=True, version=number)
        return out

    async def challenge(self, uid: str, idea_id: str, claim: Claim) -> dict[str, Any]:
        idea = self.owned_idea(idea_id, uid)
        latest = self.repo.get_version(idea_id, idea["latest_version"])
        result = copy.deepcopy((latest or {}).get("result") or {})
        r = await self.orch("POST", "/challenge", json={"claim": claim.model_dump(), "evidence": result.get("evidence", [])})
        if r.status_code >= 400:
            raise ApiError(r.status_code, "challenge_failed", r.text[:200])
        out = r.json()
        result.setdefault("challenges", []).append({"claim": claim.model_dump(), "outcome": out["outcome"],
                                                    "reason": out["check"]["reason"]})
        self.repo.save_version(idea_id, uid, version=idea["latest_version"], title=idea["title"],
                               description=idea["description"], source=idea["source"], niche=idea["niche"],
                               changes=(latest or {}).get("changes"), result=result)
        return out
