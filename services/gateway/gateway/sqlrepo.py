"""The Postgres (or SQLite) implementation of the repository interface."""

from __future__ import annotations

import json
import secrets
from typing import Any

from idv_common.schemas import StudentProfile
from sqlalchemy import create_engine, delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from .models import (
    Approval,
    Base,
    Conversation,
    DimensionScoreRow,
    Idea,
    IdeaVersion,
    Profile,
    Run,
    User,
    Verdict,
)
from .repositories import now, verdict_summary


def _loads(s: str | None, default: Any) -> Any:
    return json.loads(s) if s else default


class SqlRepo:
    def __init__(self, url: str) -> None:
        kw: dict[str, Any] = {"pool_pre_ping": True}
        if url.startswith("sqlite") and (":memory:" in url or url.endswith("sqlite://")):
            kw.update(connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.engine = create_engine(url, **kw)

    def create_tables(self) -> None:
        """For SQLite in tests and local runs. On Postgres the Alembic migration does this."""
        Base.metadata.create_all(self.engine)

    def ping(self) -> bool:
        try:
            with self.engine.connect() as c:
                c.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    # -- users and profiles ------------------------------------------------------------------
    def create_user(self, email, pw_hash):
        uid, created = f"u_{secrets.token_hex(4)}", now()
        try:
            with Session(self.engine) as s, s.begin():
                if s.scalar(select(User).where(User.email == email)):
                    return None
                s.add(User(id=uid, email=email, pw_hash=pw_hash, created_at=created))
        except IntegrityError:
            return None
        return {"id": uid, "email": email, "hash": pw_hash, "created_at": created}

    def user_by_email(self, email):
        with Session(self.engine) as s:
            u = s.scalar(select(User).where(User.email == email))
            return {"id": u.id, "email": u.email, "hash": u.pw_hash, "created_at": u.created_at} if u else None

    def get_profile(self, user_id):
        with Session(self.engine) as s:
            p = s.get(Profile, user_id)
            return (StudentProfile.model_validate_json(p.data), p.version) if p else None

    def save_profile(self, user_id, profile):
        data = profile.model_copy(update={"user_id": user_id}).model_dump_json()
        with Session(self.engine) as s, s.begin():
            p = s.get(Profile, user_id)
            if p is None:
                s.add(Profile(user_id=user_id, data=data, version=1, updated_at=now()))
                return 1
            p.data, p.version, p.updated_at = data, p.version + 1, now()
            return p.version

    # -- runs --------------------------------------------------------------------------------
    @staticmethod
    def _run(r: Run) -> dict[str, Any]:
        return {"run_id": r.run_id, "user_id": r.user_id, "kind": r.kind, "status": r.status, "error": r.error,
                "cached": bool(r.cached), "payload": _loads(r.payload, {}), "result": _loads(r.result, None), "created_at": r.created_at,
                "finished_at": r.finished_at}

    def create_run(self, run_id, user_id, kind, *, cached=False, payload=None):
        with Session(self.engine) as s, s.begin():
            s.add(Run(run_id=run_id, user_id=user_id, kind=kind, status="queued", cached=cached,
                      payload=json.dumps(payload or {}), created_at=now()))

    def get_run(self, run_id):
        with Session(self.engine) as s:
            r = s.get(Run, run_id)
            return self._run(r) if r else None

    def list_runs(self, user_id):
        with Session(self.engine) as s:
            return [self._run(r) for r in s.scalars(select(Run).where(Run.user_id == user_id).order_by(Run.created_at))]

    def complete_run(self, run_id, status, *, error=None, result=None):
        with Session(self.engine) as s, s.begin():
            r = s.get(Run, run_id)
            r.status, r.error, r.finished_at = status, error, now()
            r.result = json.dumps(result) if result is not None else None

    # -- ideas and versions ------------------------------------------------------------------
    def save_version(self, idea_id, user_id, *, version, title, description, source, niche, changes, result):
        summ = verdict_summary(result)
        with Session(self.engine) as s, s.begin():
            if s.get(Idea, idea_id) is None:
                s.add(Idea(id=idea_id, user_id=user_id, title=title, description=description, source=source,
                           niche=niche, created_at=now()))
                s.flush()
            s.merge(IdeaVersion(idea_id=idea_id, version=version, text=description,
                                changes=json.dumps(changes or {}), created_at=now()))
            s.flush()
            s.merge(Verdict(idea_id=idea_id, version=version, verdict=summ["verdict"], score=summ["score"],
                            confidence=summ["confidence"], stability=summ["stability"], result=json.dumps(result)))
            s.flush()
            s.execute(delete(DimensionScoreRow).where(DimensionScoreRow.idea_id == idea_id,
                                                      DimensionScoreRow.version == version))
            for sc in (result.get("scores") or []):
                s.add(DimensionScoreRow(idea_id=idea_id, version=version, dimension=str(sc["dimension"]),
                                        score=float(sc["score"]), confidence=float(sc.get("confidence", 0)),
                                        evidence=json.dumps(sc.get("evidence_ids", []))))

    def _latest(self, s: Session, idea_id: str) -> int:
        return s.scalar(select(func.max(IdeaVersion.version)).where(IdeaVersion.idea_id == idea_id)) or 0

    def get_idea(self, idea_id):
        with Session(self.engine) as s:
            i = s.get(Idea, idea_id)
            if i is None:
                return None
            return {"id": i.id, "user_id": i.user_id, "title": i.title, "description": i.description,
                    "source": i.source, "niche": i.niche, "created_at": i.created_at,
                    "latest_version": self._latest(s, idea_id)}

    def list_ideas(self, user_id):
        with Session(self.engine) as s:
            out = []
            for i in s.scalars(select(Idea).where(Idea.user_id == user_id).order_by(Idea.created_at.desc())):
                latest = self._latest(s, i.id)
                v = s.get(Verdict, (i.id, latest))
                out.append({"id": i.id, "user_id": i.user_id, "title": i.title, "description": i.description,
                            "source": i.source, "niche": i.niche, "created_at": i.created_at,
                            "latest_version": latest,
                            **(verdict_summary(_loads(v.result, None)) if v else verdict_summary(None))})
            return out

    def list_versions(self, idea_id):
        with Session(self.engine) as s:
            out = []
            for v in s.scalars(select(IdeaVersion).where(IdeaVersion.idea_id == idea_id).order_by(IdeaVersion.version)):
                vd = s.get(Verdict, (idea_id, v.version))
                out.append({"idea_id": idea_id, "version": v.version, "text": v.text,
                            "changes": _loads(v.changes, {}), "created_at": v.created_at,
                            **(verdict_summary(_loads(vd.result, None)) if vd else verdict_summary(None))})
            return out

    def get_version(self, idea_id, version):
        with Session(self.engine) as s:
            v = s.get(IdeaVersion, (idea_id, version))
            if v is None:
                return None
            vd = s.get(Verdict, (idea_id, version))
            result = _loads(vd.result, None) if vd else None
            return {"idea_id": idea_id, "version": version, "text": v.text, "changes": _loads(v.changes, {}),
                    "created_at": v.created_at, "result": result, **verdict_summary(result)}

    # -- approvals and conversation ----------------------------------------------------------
    def add_approval(self, run_id, action, decision):
        with Session(self.engine) as s, s.begin():
            s.add(Approval(run_id=run_id, action=action, decision=decision, created_at=now()))

    def list_approvals(self, run_id):
        with Session(self.engine) as s:
            return [{"run_id": a.run_id, "action": a.action, "decision": a.decision, "created_at": a.created_at}
                    for a in s.scalars(select(Approval).where(Approval.run_id == run_id).order_by(Approval.id))]

    def add_turn(self, run_id, question):
        with Session(self.engine) as s, s.begin():
            idx = s.scalar(select(func.count()).select_from(Conversation).where(Conversation.run_id == run_id)) or 0
            s.add(Conversation(run_id=run_id, idx=idx, question=question))
            return idx

    def answer_turn(self, run_id, idx, answer):
        with Session(self.engine) as s, s.begin():
            t = s.get(Conversation, (run_id, idx))
            if t is None or t.answer is not None:
                return False
            t.answer = answer
            return True

    def list_turns(self, run_id):
        with Session(self.engine) as s:
            return [{"idx": t.idx, "question": t.question, "answer": t.answer}
                    for t in s.scalars(select(Conversation).where(Conversation.run_id == run_id).order_by(Conversation.idx))]
