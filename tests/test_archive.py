"""Cross-check the long-horizon task from the text seen by the model."""

import json
from unittest.mock import AsyncMock

import pytest

from unimatrix.context_check import check, pairs
from unimatrix.models.transport import ContextConfigurationError
from unimatrix.polis.archive import audit_weeks, score_audit
from unimatrix.polis.baselines import Expert
from unimatrix.polis.briefing import render
from unimatrix.polis.llm import StewardPolicy, system_prompt
from unimatrix.polis.recipe import PolisRecipes, normalize
from unimatrix.polis.service import SocietyService
from unimatrix.polis.simulate import calibrate, simulate, suggested_rates
from unimatrix.polis.workshop import schedule
from unimatrix.polis.world import World
from unimatrix.study import analyze
from unimatrix.web.polis import timeline_csv

from .test_models import CONTEXT, MODEL, lmstudio_server, mocked, reply
from .test_polis_explorer import NODE, parse_with_official_library
from .test_v31 import closed_objects
from .test_workshop import LocalPolicy
from .tools.audit_context import read_public_text


@pytest.mark.parametrize("name,count,horizon", [("standard-v4", 10, 40), ("hell-v4", 14, 52)])
def test_public_record_matches_independent_reader(name, count, horizon):
    recipe = PolisRecipes().get(name)
    assert recipe == normalize(recipe) and recipe["ticks"] == horizon
    assert recipe["seeds"] == [31, 32, 33]
    assert (
        suggested_rates(calibrate(recipe, range(1, 6), ["expert"]), recipe)
        == recipe["scoring"]["rates"]
    )
    for ticks in range(36, 65):
        r = dict(recipe, ticks=ticks)
        weeks = audit_weeks(r)
        assert len(set(weeks)) == len(weeks) == count
        assert weeks[-1] == ticks and not set(weeks).intersection(schedule(r))
    for seed in recipe["seeds"]:
        w = World(recipe, seed)
        expert = Expert()
        kinds = set()
        sizes = []
        lags = []
        first = w.observe()
        assert "only memory" not in system_prompt(recipe)
        while not w.done:
            obs = w.observe()
            assert obs == w.observe()
            assert len(first["archive"]) == 1
            assert len(obs["archive"]) == w.week
            assert all(p["week"] <= w.week for page in obs["archive"] for p in page["postings"])
            text = render(obs)
            sizes.append(len(text.encode()))
            answer = expert.decide(obs)
            if obs.get("commission", {}).get("domain") == "D11":
                job, key = w.commission
                assert not set(key).intersection(obs["commission"])
                assert read_public_text(text) == (key["recall"], key["sources"])
                kinds.add(key["kind"])
                lags.append(key["lag"])
                assert 1 <= len(key["sources"]) <= 8
                assert score_audit(job, key, dict(recall=key["recall"]))["status"] == "failed"
                dup = key["sources"] + key["sources"][:1]
                assert score_audit(job, key, dict(answer, sources=dup))["status"] == "failed"
                assert not score_audit(job, key, dict(answer, recall=True))["value_ok"]
                assert not score_audit(job, key, dict(answer, sources=[{}]))["proof_ok"]
                answer["sources"].reverse()
            w.step(answer)
        assert kinds == {"trace", "revision", "balance", "history", "incomplete"}
        assert not w.collapsed and w.ledger.units["D11"] == count
        assert max(lags) == horizon - 1 and min(lags) <= 6
        assert sizes[-1] > sizes[0] * 3
    passive = simulate(recipe, 31, "passive")
    jobs = passive["workshop"]["D11"]
    assert passive["score"]["collapsed"] and jobs["offered"] < count
    assert jobs["solved"] == jobs["attempted"] == 0


def test_v4_is_opt_in_for_authors():
    recipes = PolisRecipes()
    base = recipes.get("standard-v3.1")
    assert "archive" not in World(base, 1).observe()
    with pytest.raises(ValueError, match="36 to 64"):
        normalize(dict(base, archive="register-v1"))
    with pytest.raises(ValueError, match="requires a workshop"):
        normalize(dict(recipes.get("standard-v2.1"), archive="register-v1"))
    with pytest.raises(ValueError, match="archive"):
        pairs(base, 1, None)


async def test_context_controls_and_gpt_schema():
    recipe = PolisRecipes().get("hell-v4")
    with pytest.raises(ValueError, match="distinct audit weeks"):
        await check(recipe, weeks=[8, 8])
    profile = await check(recipe)
    assert profile["model"] is None
    assert [pair["week"] for pair in profile["pairs"]] == [8, 32, 52]
    assert all("score" not in v for p in profile["pairs"] for v in p["variants"])
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return reply(completion_tokens=10)

    async with mocked(handler) as client:
        for _, _, variants in pairs(recipe, 31, audit_weeks(recipe)):
            obs = dict(variants)
            assert read_public_text(render(obs["full"])) == read_public_text(render(obs["focused"]))
            assert (
                render(obs["full"]).split("END ARCHIVE")[1]
                == render(obs["focused"]).split("END ARCHIVE")[1]
            )
            assert len(render(obs["full"])) > len(render(obs["focused"]))
        full = obs["full"]
        with pytest.raises(ContextConfigurationError, match="context_bytes_verified"):
            await StewardPolicy(MODEL, recipe, client).decide(full)
        assert not calls
        config = dict(
            MODEL,
            model="openai/gpt-4.1-mini",
            structured_output="decision_schema",
            context_bytes_verified=110000,
        )
        _, usage = await StewardPolicy(config, recipe, client).decide(full)
        assert usage["prompt_bytes"] > usage["archive_bytes"] > 40000
        schema = calls[0]["response_format"]["json_schema"]
        assert schema["strict"]
        closed_objects(schema["schema"])
        assert schema["schema"]["required"][:2] == ["recall", "sources"]


@pytest.mark.skipif(not NODE, reason="Official xCDN parser requires Node")
async def test_archive_report_and_replay(tmp_path, monkeypatch):
    recipes = PolisRecipes()
    recipe = dict(recipes.get("standard-v4"), seeds=[31])
    service = SocietyService(tmp_path / "runs", recipes, explorer=tmp_path / "explorer")
    monkeypatch.setattr("unimatrix.polis.llm.StewardPolicy", LocalPolicy)
    started = await service.start(MODEL, "example", recipe)
    await service.active[started["id"]][0]
    run = service.read(started["id"])
    assert run["status"] == "completed" and not run.get("explorer_error")
    report = service.combined(run)["seeds"]["31"]
    assert "workshop,40,D11" in timeline_csv(report)
    study = analyze([service.folder(started["id"])], verify=True)
    summary = study["groups"][0]["configurations"][0]
    assert len(summary["domains"]) == 11
    assert summary["domains"]["D11"] == dict(
        mean=1000, repeat_sd=None, seed_means={"31": 1000}, seed_sd=None
    )
    stats = summary["workshop"]["D11"]
    profile = stats["breakdown"]
    assert profile["lag_weeks"]["20+"]["common_solved"] == stats["long_solved"]
    assert profile["input_tokens"]["<8192"]["offered"] == 10
    assert len(profile["kind"]) == 5
    assert stats["long_solved"] == stats["long_offered"] > 0
    assert stats["value_correct"] == stats["evidence_correct"] == stats["common_solved"] == 10
    index = (tmp_path / "explorer" / "data" / "index.xcdn").read_text()
    entry = parse_with_official_library(index)["values"][-1]["value"]
    assert entry["workshop"]["D11"]["solved"] == 10


async def test_archive_reserves_the_output_budget_on_lm_studio(monkeypatch):
    _, _, _, model = lmstudio_server(monkeypatch)
    model.apply_prompt_template = AsyncMock(return_value="rendered prompt")
    model.count_tokens = AsyncMock(return_value=32500)
    recipe = PolisRecipes().get("standard-v4")
    policy = StewardPolicy(dict(CONTEXT, max_output_tokens=512), recipe)
    try:
        with pytest.raises(ContextConfigurationError, match="prompt_exhausts_model_context"):
            await policy.decide(World(recipe, 31).observe())
        model.respond.assert_not_awaited()
    finally:
        await policy.close()


async def test_context_check_keeps_partial_pairs_out_of_ranking(tmp_path, monkeypatch):
    recipe = PolisRecipes().get("standard-v4")
    output = tmp_path / "pilot.json"
    states = []

    async def predict(self, observation):
        if len(states):
            raise ValueError("interrupted")
        states.append(observation)
        value, ids = read_public_text(render(observation))
        return json.dumps(dict(recall=value, sources=ids, actions=[])), dict(input_tokens=4292)

    monkeypatch.setattr(StewardPolicy, "decide", predict)
    cfg = dict(MODEL, context_bytes_verified=100000)
    with pytest.raises(ValueError, match="interrupted"):
        await check(recipe, weeks=[40], config=cfg, output=output)
    partial = json.loads(output.read_text())
    assert partial["complete"] is False
    assert len(partial["pairs"][0]["variants"]) == 1
    assert partial["pairs"][0]["variants"][0]["score"]["status"] == "passed"
    with pytest.raises(FileExistsError):
        await check(recipe, weeks=[40], config=cfg, output=output)
    assert len(states) == 1 and not list(tmp_path.rglob("run.json"))
