"""Public contract, functional grading, deterministic replay and version isolation."""

import json
import statistics

import httpx
import pytest

from unimatrix.models.config import model_card, validate_model
from unimatrix.polis.actions import parse_decision
from unimatrix.polis.baselines import Expert, workshop_answer
from unimatrix.polis.briefing import render
from unimatrix.polis.explorer import entry_value, run_document
from unimatrix.polis.llm import StewardPolicy, system_prompt
from unimatrix.polis.recipe import PolisRecipes, normalize
from unimatrix.polis.runner import ReplayMismatch, read_log, replay_seed, run_seed
from unimatrix.polis.service import SocietyService
from unimatrix.polis.simulate import calibrate, simulate, suggested_rates
from unimatrix.polis.workshop import analysis, expression
from unimatrix.polis.world import World
from unimatrix.web.polis import timeline_csv

from .test_polis_explorer import NODE, parse_with_official_library
from .tools.audit_workshop import counterexample

MODEL = dict(
    model="local",
    snapshot="s1",
    endpoint="http://localhost:1234",
    context_tokens=8192,
    budget_track="opaque_compute",
    architecture="MoE",
    parameters_b=8.5,
    active_parameters_b=2.1,
    quantization="Q4",
    structured_output="decision_schema",
    api_key_env="PRIVATE_TOKEN",
)


@pytest.mark.parametrize("recipe_id,count,calls", [("standard-v3", 6, 72), ("hell-v3", 8, 96)])
def test_v3_calibration_and_validation(recipe_id, count, calls):
    recipe = PolisRecipes().get(recipe_id)
    assert recipe == normalize(recipe)
    assert recipe["seeds"] == [1, 2, 19]
    assert recipe["ticks"] * len(recipe["seeds"]) == calls
    assert (
        suggested_rates(calibrate(recipe, range(1, 6), ["expert"]), recipe)
        == recipe["scoring"]["rates"]
    )
    for seed in range(6, 11):
        report = simulate(recipe, seed)
        assert not report["score"]["collapsed"]
        assert list(report["score"]["domains"]) == [f"D{i}" for i in range(1, 11)]
        for d in ("D9", "D10"):
            assert report["workshop"][d] == dict(
                scheduled=count, offered=count, attempted=count, solved=count
            )
        assert all(
            len(f["commission"]["cases"]) == 32
            for f in report["frames"]
            if f.get("commission", {}).get("domain") == "D10"
        )
    passive = simulate(recipe, 1, "passive")
    assert passive["score"]["total"] < report["score"]["total"]
    assert passive["workshop"]["D10"]["attempted"] == 0
    if recipe_id == "hell-v3":
        assert passive["score"]["collapsed"]
        assert passive["workshop"]["D10"]["offered"] < count


@pytest.mark.parametrize(
    "source",
    [
        "x.__class__",
        "open('file')",
        "1 if x else __import__('os')",
        "x[0]",
        "2 ** 10000",
        "sum([1])",
        "x + 1.0",
        "True",
        "y" * 161,
        "max(x, z, key=y)",
        "λ",
        None,
        {},
        "10000*10000*10000",
    ],
)
def test_workshop_language_is_closed(source):
    with pytest.raises((ValueError, SyntaxError)):
        expression(source)(1, 2, 3)


def test_contract_and_no_example_only_reward():
    recipe = PolisRecipes().get("standard-v3")
    world = World(recipe, 1)
    policy = StewardPolicy(MODEL, recipe)
    obs = world.observe()
    assert "analysis" in policy.response_schema(obs)["properties"]
    assert "expected" not in obs["commission"] and "WORKSHOP" in render(obs)
    world.step(dict(analysis=True))
    assert world.frames[-1]["commission"]["status"] == "failed"
    world.step({})
    obs = world.observe()
    assert "code" in policy.response_schema(obs)["properties"]
    assert "solution" not in render(obs) and "cases" not in obs["commission"]
    constant = str(obs["commission"]["example"])
    world.step(dict(actions=[dict(do="inspect", target="lake")], code=constant))
    job = world.frames[-1]["commission"]
    assert job["status"] == "failed" and 0 < job["passed"] < 32 and "failure" in job
    assert "impact" not in job and world.ledger.units["D10"] == 0
    assert world.frames[-1]["actions"][0]["status"] == "done"
    assert world.observe()["results"][0]["status"] == "done"
    legacy = PolisRecipes().get("standard-v2.1")
    assert "WORKSHOP" not in system_prompt(legacy)
    assert len(World(legacy, 1).ledger.units) == 8


@pytest.mark.parametrize("recipe_id", ["standard-v3", "hell-v3"])
async def test_required_workshop_field_on_wire_only_when_offered(recipe_id):
    recipe = PolisRecipes().get(recipe_id)
    world = World(recipe, 1)
    fields = ["analysis", None, "code", None]
    sent = []

    def handler(request):
        body = json.loads(request.content)
        field = fields[len(sent)]
        schema = body["response_format"]["json_schema"]["schema"]
        expected = [field, "actions"] if field else ["actions"]
        assert schema["required"] == expected
        assert list(schema["properties"])[:len(expected)] == expected
        assert set(schema["properties"]) == {"actions", "forecasts", "note", *expected}
        prompt = body["messages"][-1]["content"]
        assert ("WORKSHOP" in prompt) == bool(field)
        if field:
            assert 'Start your JSON with {"' + field + '"' in prompt
        sent.append(field)
        # A schema-valid reply can still fail the task. Its actions must proceed.
        reply = {"actions": [{"do": "inspect", "target": "lake"}]}
        if field:
            reply[field] = -1 if field == "analysis" else "0"
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(reply)}}]})

    config = {k: v for k, v in MODEL.items() if k not in {"api_key_env", "context_tokens"}}
    config["context_bytes_verified"] = 24000
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        policy = StewardPolicy(config, recipe, client=client)
        try:
            for field in fields:
                raw, _ = await policy.decide(world.observe())
                decision, error = parse_decision(raw)
                assert error is None
                world.step(decision, raw)
                frame = world.frames[-1]
                assert frame["actions"][0]["status"] == "done"
                if field:
                    assert frame["commission"]["status"] == "failed"
                else:
                    assert "commission" not in frame
        finally:
            await policy.close()
    assert sent == fields


def test_program_effects_and_side_effect_isolation():
    recipe = PolisRecipes().get("standard-v3")

    def play(code, visits=None):
        w = World(recipe, 1)
        for week in range(1, 8):
            w.step(dict(code=code if week == 3 else visits))
        return w

    invalid = play("x//y")
    absent = play(None)
    assert invalid.frames[3]["commission"]["status"] == "invalid"
    assert invalid.stores == absent.stores and invalid.residents == absent.residents
    valid = play("z * (x-y) if x>y else 0")
    assert valid.frames[3]["stores"]["treasury"] == pytest.approx(
        absent.frames[3]["stores"]["treasury"] + 12
    )
    social = play("z * (x-y) if x>y else 0", "min(z*y,x)")
    targets = social.frames[7]["commission"]["targets"]
    assert targets and social.ledger.units["D10"] == 2
    assert sum(social.residents[t]["loneliness"] for t in targets) < sum(
        valid.residents[t]["loneliness"] for t in targets
    )


def test_offline_audit_detects_unseen_capacity_limit_and_arithmetic_failures():
    reference = "min(z,max(0,x-y+1)//4)"
    assert counterexample(reference, "max(0,(x-y+1)//4)") == {
        "inputs": [3, 0, 0], "expected": 0, "actual": 1
    }
    assert counterexample(reference, "min(max(0,(x-y+1)//4),z)") is None
    assert counterexample("x", "x//y")["actual"] == "ZeroDivisionError"


@pytest.mark.parametrize("hard,expected", [(False, 106), (True, 101)])
def test_survey_counts_two_future_catches_after_the_last_observation(hard, expected):
    title, task, key = analysis(2, 33, 8, 5, hard)
    assert "25, 33, 41" in task
    assert key == expected  # Next catches are 49 and 57 before the one-time loss.
    assert workshop_answer(dict(domain="D9", title=title, task=task)) == {"analysis": expected}


def test_cold_store_rejects_program_ignoring_capacity_before_deployment():
    recipe = PolisRecipes().get("hell-v3")
    world = World(recipe, 1)
    steward = Expert()
    for _ in range(10):
        world.step(steward.decide(world.observe()))
    assert world.observe()["commission"]["title"] == "Cold store"
    code = "max(0, (x-y)//4 + (1 if (x-y)%4 >= 3 else 0))"
    order, cases, solve = world.commission[1]
    run = expression(code)
    assert all(run(*xyz) == solve(*xyz) for xyz in cases)
    world.step({"actions": [], "code": code})
    job = world.frames[-1]["commission"]
    assert job["status"] == "failed" and job["passed"] == 31
    assert job["cases"][-1] == dict(inputs=[3, 0, 0], actual=1, expected=0)
    assert job["points"] == 0 and "impact" not in job


def test_validation_of_profiles_contract_and_card():
    raw = PolisRecipes().raw("standard-v2.1")
    with pytest.raises(ValueError, match="workshop"):
        normalize(dict(raw, workshop="unknown"))
    with pytest.raises(ValueError, match="advanced"):
        normalize(
            dict(raw, workshop="advanced", ticks=12, story={"nodes": []}, facts=[], merchants=[])
        )
    validate_model(MODEL)
    for invalid in [
        dict(parameters_b=True),
        dict(active_parameters_b=9),
        dict(architecture=""),
        dict(parameters_b=float("nan")),
    ]:
        with pytest.raises(ValueError):
            validate_model(MODEL | invalid)
    assert not {"api_key_env", "endpoint"} & model_card(MODEL).keys()
    assert parse_decision('{"analysis":1e999}')[1] == "invalid_json"
    world = World(PolisRecipes().get("standard-v3"), 1)
    world.step(
        {
            "actions": [{"do": "give", "to": {}}, {"do": "inspect", "target": "lake"}],
            "forecasts": [{"probe": {}}],
        }
    )
    assert [a["status"] for a in world.frames[-1]["actions"]] == ["rejected", "done"]


class LocalPolicy:
    def __init__(self, *args, **kwargs):
        self.steward = Expert()

    async def decide(self, obs):
        return json.dumps(self.steward.decide(obs)), dict(input_tokens=42, generated_tokens=7)

    async def close(self):
        pass


async def test_replay_terminal_event_before_briefing(tmp_path):
    recipe = PolisRecipes().get("standard-v3")
    ending = next(n for n in recipe["story"]["nodes"]
                  if (n["outcome"] or {}).get("type") == "collapse")
    recipe["story"]["nodes"] = [dict(ending, trigger={"at": 2})]
    report, world = await run_seed(recipe, 1, LocalPolicy(), tmp_path)
    assert report["score"]["collapsed"]["week"] == 2
    assert len(world.decisions) == 1
    assert not world.frames[-1]["actions"] and not world.frames[-1].get("commission")
    assert replay_seed(recipe, 1, tmp_path).frames == world.frames
    (tmp_path / "decisions.jsonl").write_text("")
    with pytest.raises(ReplayMismatch):
        replay_seed(recipe, 1, tmp_path)


async def test_torn_log_resume_without_extra_calls(tmp_path):
    recipe = PolisRecipes().get("standard-v3")
    report, w = await run_seed(recipe, 1, LocalPolicy(), tmp_path)
    log = tmp_path / "decisions.jsonl"
    original = log.read_bytes().splitlines(keepends=True)
    assert render(read_log(log)[0]["observation"]) == render(World(recipe, 1).observe())
    log.write_bytes(b"".join(original[:-1]) + b'{"week":24,"raw":"\xe2')
    calls = []

    class LastOnly:
        async def decide(self, obs):
            calls.append(obs["week"])
            return json.loads(original[-1])["raw"], {}

    resumed, _ = await run_seed(recipe, 1, LastOnly(), tmp_path)
    assert calls == [24] and resumed == report
    assert replay_seed(recipe, 1, tmp_path).frames == w.frames
    log.write_bytes(original[0] + b"{broken}\n" + original[-1])
    with pytest.raises(ReplayMismatch):
        read_log(log, resume=True)


@pytest.mark.skipif(not NODE, reason="Official xCDN parser requires Node")
async def test_parallel_service_card_and_replay_export(tmp_path, monkeypatch):
    recipes = PolisRecipes()
    recipe = recipes.get("standard-v3")
    service = SocietyService(tmp_path / "runs", recipes, explorer=tmp_path / "explorer")
    monkeypatch.setattr("unimatrix.polis.llm.StewardPolicy", LocalPolicy)
    started = await service.start(MODEL, "local", recipe, parallelism=3)
    await service.active[started["id"]][0]
    run = service.read(started["id"])
    assert run["status"] == "completed" and not run.get("explorer_error")
    assert run["usage"]["calls"] == 72 and run["usage"]["input_tokens"] == 72 * 42
    score = run["score"]
    assert score["dispersion"]["sd"] == round(statistics.stdev(score["totals"]), 3)
    assert score["workshop"]["D9"]["solved"] == 18
    assert service.leaderboard("standard-v3")[0]["card"] == model_card(MODEL)
    reports = service.combined(run)["seeds"]
    assert "workshop,3,D10" in timeline_csv(reports["1"])
    entry = entry_value(run, recipe, reports, {}, "file").value
    assert entry["card"]["architecture"] == "MoE" and len(entry["seed_scores"]) == 3
    stream = run_document(run, recipe, reports, {})
    assert "PRIVATE_TOKEN" not in stream and "localhost:1234" not in stream
    values = parse_with_official_library(stream)["values"]
    assert values[0]["value"]["card"]["parameters_b"] == 8.5
    assert values[4]["value"]["commission"]["passed"] == 32
    assert len(values[4]["value"]["commission"]["cases"]) == 32
