from __future__ import annotations

import pytest
from agents import analyst, ideation
from agents import features as F
from agents.main import create_app
from agents.validators import ValidateRequest, run_scorer
from httpx import ASGITransport, AsyncClient
from idv_common.schemas import (
    SCORER_GROUPS,
    DimensionScore,
    EvidenceItem,
    IdeaCard,
    IdeaIn,
    ScoreRequest,
    StudentProfile,
)
from idv_common.schemas import (
    Dimension as D,
)

IDEA = IdeaIn(title="SlideCards", description="A web app that turns lecture slides into flashcards for students using python")
PROFILE = StudentProfile(skills=["python"], interests=["education"], hours_per_week=10, weeks_available=12, team_size=2)


def ev(i, source="reddit", quote="people complain it is manual", stage="unknown", funding=None, name=None, pub="2026-05-01"):
    return EvidenceItem(evidence_id=f"c{i}#c0", card_id=f"c{i}", quote=quote, source=source, url="https://x.invalid",
                        name=name or f"Card {i}", stage=stage, funding_usd=funding, published_at=pub)


class FakeScorer:
    def __init__(self): self.requests: list[ScoreRequest] = []
    async def score(self, req):
        self.requests.append(req)
        return DimensionScore(dimension=req.dimension, score=3, confidence=0.7, evidence_ids=[req.evidence[0].evidence_id])


# ---- features --------------------------------------------------------------------------

def test_source_counts():
    assert F.source_counts([ev(1), ev(2, source="github"), ev(3, source="github")]) == (3, 2)


def test_competitors_are_products_not_threads():
    e = [ev(1), ev(2, stage="launched", name="StudyLoop"), ev(3, stage="seed", name="Other", funding=1e6)]
    assert [c.name for c in F.competitors(e, IDEA)] == ["StudyLoop", "Other"]


def test_own_title_is_not_a_competitor():
    assert not F.competitors([ev(1, stage="launched", name="SlideCards")], IDEA)


def test_duplicate_detected_when_a_product_matches_closely():
    twin = ev(1, stage="launched", name="SlideCards Pro", quote="A web app that turns lecture slides into flashcards for students using python")
    g = F.gate_inputs([twin, ev(2), ev(3, source="github")], IDEA, PROFILE)
    assert g.duplicate_product == "SlideCards Pro"
    assert F.gate_inputs([ev(1), ev(2)], IDEA, PROFILE).duplicate_product is None


def test_effort_grows_with_capabilities():
    plain = F.estimate_effort_hours(IDEA)
    heavy = F.estimate_effort_hours(IdeaIn(title="X app", description=IDEA.description + " with machine learning and mobile and payments"))
    assert heavy > plain + 100


def test_feasibility_gate_inputs_use_team_hours():
    f = F.feasibility_features(IDEA, PROFILE)
    assert f["available_hours"] == 240 and 0 < f["effort_ratio"] < 1
    solo = F.feasibility_features(IDEA, PROFILE.model_copy(update={"team_size": 1, "hours_per_week": 2}))
    assert solo["effort_ratio"] > f["effort_ratio"]


def test_training_on_a_laptop_is_flagged():
    i = IdeaIn(title="Tagger", description="fine-tune a vision model on my own images")
    assert F.feasibility_features(i, PROFILE)["compute_ok"] == 0.0
    assert F.feasibility_features(i, PROFILE.model_copy(update={"compute": "paid"}))["compute_ok"] == 1.0


def test_risk_flags_and_blockers():
    health = IdeaIn(title="Tracker", description="a health symptom tracker for children that stores location")
    assert len(F.risk_flags(health)) >= 3 and F.risk_blocker(health) is None
    bad = IdeaIn(title="Spy", description="scrape private profiles to stalk people")
    assert F.risk_blocker(bad) and "scrape private" in F.risk_blocker(bad)


# ---- analyst / ideation ----------------------------------------------------------------

def card(i, niche, stage="unknown", funding=None, problem="", pub="2026-01-01", source="reddit"):
    return IdeaCard(id=f"k{i}", name=f"N{i}", summary=problem or "s", problem=problem, source=source, url=f"https://x/{i}",
                    niche_tags=[niche], stage=stage, funding_usd=funding, published_at=pub, text=problem)


def test_trend_classification():
    cards = [card(i, "hot", pub=f"2026-0{m}-01") for m, n in [(1, 1), (2, 2), (3, 4), (4, 6)] for i in range(n * 10 + m)]
    cards += [card(900 + i, "cold", pub="2026-02-01") for i in range(2)]
    out = {n["niche"]: n for n in analyst.analyse(cards)["niches"]}
    assert out["hot"]["status"] == "rising" and out["cold"]["status"] == "emerging"


def test_saturated_niche():
    cards = [card(i, "crowded", stage="launched", funding=1e6) for i in range(5)]
    assert analyst.analyse(cards)["niches"][0]["status"] == "saturated"


def test_gaps_cite_their_cards():
    cards = [card(1, "edu", problem="Exporting is slow and manual"), card(2, "edu", problem="Import is broken"),
             card(3, "edu", stage="launched", funding=5e5, problem="a product")]
    g = analyst.analyse(cards)["gaps"][0]
    assert g["niche"] == "edu" and set(g["evidence_ids"]) == {"k1", "k2"} and g["n_funded_competitors"] == 1


def test_ideator_ideas_cite_gap_evidence_and_fit_profile():
    gaps = [{"niche": "edu", "problem": "Exporting is slow.", "evidence_ids": ["k1"], "n_complaints": 1, "n_funded_competitors": 0}]
    out = ideation.ideate(PROFILE, gaps)
    assert out[0].gap_evidence_ids == ["k1"] and out[0].idea.source == "generated" and "python" in out[0].idea.description


def test_skeptic_objections_cite_evidence():
    obj = ideation.skeptic(IDEA, [ev(1, stage="launched", name="StudyLoop", funding=1e6, quote="funded study app"), ev(2, pub="2020-01-01")])
    assert any("StudyLoop" in o.text for o in obj) and all(o.evidence_ids for o in obj)


# ---- validators ------------------------------------------------------------------------

@pytest.mark.parametrize("name", list(SCORER_GROUPS))
async def test_each_scorer_returns_its_dimensions_with_features(name):
    fake = FakeScorer()
    r = await run_scorer(name, ValidateRequest(idea=IDEA, profile=PROFILE, evidence=[ev(1), ev(2, source="github")]), fake)
    assert [s.dimension for s in r.scores] == list(SCORER_GROUPS[name])
    assert all(req.features for req in fake.requests)


async def test_four_scorers_cover_six_dimensions():
    covered = {d for ds in SCORER_GROUPS.values() for d in ds}
    assert covered == set(D) and len(SCORER_GROUPS) == 4


async def test_http_endpoints():
    app = create_app(scorer=FakeScorer())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        body = ValidateRequest(idea=IDEA, profile=PROFILE, evidence=[ev(1), ev(2, source="github")]).model_dump(mode="json")
        r = await c.post("/validate/competition", json=body)
        assert r.status_code == 200 and len(r.json()["scores"]) == 2
        assert (await c.post("/validate/nope", json=body)).status_code == 404
        n = await c.post("/niches", json={"cards": [card(1, "edu", problem="slow and manual").model_dump()]})
        assert n.json()["niches"][0]["niche"] == "edu"
        s = await c.post("/skeptic", json={"idea": IDEA.model_dump(), "evidence": [ev(1, stage="launched", name="X").model_dump()]})
        assert s.json()["objections"]


def test_rule_skeptic_calls_demand_old_only_when_every_item_is_old():
    all_old = [ev(1, pub="2019-01-01"), ev(2, pub="2020-06-01")]
    assert any(c.text.startswith("The only demand signal is old") for c in ideation.skeptic(IDEA, all_old))
    one_recent = [ev(1, pub="2019-01-01"), ev(2, pub="2026-03-01")]
    assert not any("demand signal is old" in c.text for c in ideation.skeptic(IDEA, one_recent))
    undated = [ev(1, pub="2019-01-01"), ev(2, pub=None)]
    assert not any("demand signal is old" in c.text for c in ideation.skeptic(IDEA, undated))
    assert ideation.skeptic(IDEA, []) == []


def test_a_niche_offers_up_to_three_distinct_gaps_so_a_dropped_idea_can_be_replaced():
    def card(i, problem):
        return IdeaCard(id=f"k{i}", name=f"T{i}", summary="complaint thread", problem=problem, customer="students",
                        niche_tags=["education"], stage="unknown", source="hackernews", url=f"https://x.invalid/{i}",
                        published_at="2026-01-01", fetched_at="2026-02-01", text=f"{problem} it is slow and manual, annoying")
    cards = [card(1, "Exporting slides to flashcards is slow."), card(2, "Exporting slides to flashcards is slow."),
             card(3, "Formulas and diagrams get mangled on export."), card(4, "There is no offline mode for studying on trains."),
             card(5, "The pricing of existing tools is confusing.")]
    gaps = [g for g in analyst.analyse(cards)["gaps"] if g["niche"] == "education"]
    assert [g["problem"] for g in gaps] == ["Exporting slides to flashcards is slow.", "Formulas and diagrams get mangled on export.",
                                           "There is no offline mode for studying on trains."]
    assert len({tuple(g["evidence_ids"]) for g in gaps}) == 3 and all(g["evidence_ids"][0] for g in gaps)


def test_gap_problems_are_cleaned_and_unreadable_ones_skipped():
    assert analyst.clean_problem("I started learning.&lt;p&gt;At the time, programming was hard to pick up") == \
        "I started learning. At the time, programming was hard to pick up"
    assert analyst.clean_problem("Ресурсы и литература по тестированию программного обеспечения") == ""      # not English
    assert analyst.clean_problem("too short") == ""
    assert analyst.clean_problem("") == ""
