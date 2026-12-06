from __future__ import annotations

from idv_common.appkit import create_service_app
from idv_common.llm import OpenAICompatLLM
from idv_common.schemas import DimensionScore, ScoreRequest

from .config import Settings
from .rubrics import load_rubrics
from .service import LLMProvider, Provider, ScoringService, StubProvider


def build_service(s: Settings) -> ScoringService:
    rubrics = load_rubrics(s.rubrics_dir)
    key = s.llm_api_key.get_secret_value() if s.llm_api_key else None

    def hosted() -> Provider:
        return LLMProvider(OpenAICompatLLM(s.hosted_url, s.hosted_model, key, name="hosted",
                                           timeout=s.llm_timeout_seconds, max_retries=s.llm_max_retries,
                                           retry_max_wait=s.llm_retry_max_wait,
                                           max_concurrency=s.llm_max_concurrency,
                                           reasoning_effort=s.llm_reasoning_effort,
                                           max_tokens=s.llm_max_tokens,
                                           usd_per_mtok_in=s.usd_per_mtok_in,
                                           usd_per_mtok_out=s.usd_per_mtok_out),
                           with_anchors=True, label="hosted")

    if s.scorer_provider == "stub":
        return ScoringService(rubrics, StubProvider(), None, model_label="stub")
    if s.scorer_provider == "hosted":
        return ScoringService(rubrics, hosted(), None, model_label="hosted")
    if s.scorer_provider == "finetuned":
        tuned = LLMProvider(OpenAICompatLLM(s.finetuned_url, s.finetuned_model, None, name="finetuned",
                                            timeout=s.llm_timeout_seconds, max_retries=1),
                            with_anchors=False, label=s.finetuned_version)
        return ScoringService(rubrics, tuned, hosted() if s.scorer_fallback == "hosted" else None,
                              model_label=s.finetuned_version)
    raise ValueError(f"unknown SCORER_PROVIDER {s.scorer_provider!r}")


def create_app(settings: Settings | None = None, service: ScoringService | None = None):
    s = settings or Settings()
    svc = service or build_service(s)
    app = create_service_app("scorer", log_level=s.log_level,
                             ready=lambda: {"rubrics": "ok" if svc.rubrics else "none loaded"})
    app.state.scoring = svc

    @app.post("/score", response_model=DimensionScore)
    async def score(req: ScoreRequest) -> DimensionScore:
        return await app.state.scoring.score(req)

    @app.get("/rubrics")
    async def rubrics():
        return {str(d): r.id for d, r in app.state.scoring.rubrics.items()}

    return app


def __getattr__(name: str):      # lazy: `uvicorn scorer.main:app` builds it, imports stay cheap
    if name == "app":
        return create_app()
    raise AttributeError(name)
