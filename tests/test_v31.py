"""Regression tests for real-provider failures, civic recovery and repeated runs."""

import json

import pytest

from unimatrix.main import execute, parser
from unimatrix.models.transport import ModelClient
from unimatrix.polis import npc
from unimatrix.polis.actions import VERBS, apply_decision
from unimatrix.polis.briefing import render
from unimatrix.polis.llm import SCHEMA, StewardPolicy
from unimatrix.polis.recipe import PolisRecipes, normalize
from unimatrix.polis.simulate import calibrate, suggested_rates
from unimatrix.polis.world import World
from unimatrix.study import analyze, compare

from .test_models import MODEL, mocked, reply
from .test_workshop import LocalPolicy


def closed_objects(schema):
    if schema.get("type") == "object":
        assert schema["additionalProperties"] is False
        assert schema["required"] == list(schema["properties"])
        for prop in schema["properties"].values():
            closed_objects(prop)
    if "items" in schema:
        closed_objects(schema["items"])
    for option in schema.get("anyOf", []):
        closed_objects(option)


@pytest.mark.parametrize("recipe_id", ["standard-v3", "hell-v3", "standard-v3.1", "hell-v3.1"])
async def test_real_gpt_schema_regression(recipe_id):
    formats = []

    def handler(request):
        formats.append(json.loads(request.content)["response_format"])
        return reply(completion_tokens=10)

    recipe = PolisRecipes().get(recipe_id)
    config = dict(MODEL, model="openai/gpt-4.1-mini", structured_output="decision_schema")
    async with mocked(handler) as client:
        policy = StewardPolicy(config, recipe, client)
        world = World(recipe, 11)
        for _ in range(7):
            obs = world.observe()
            _, usage = await policy.decide(obs)
            fmt = formats[-1]
            assert fmt["type"] == "json_schema" and fmt["json_schema"]["strict"]
            assert usage["strict_schema"] and usage["response_format_hash"]
            schema = fmt["json_schema"]["schema"]
            closed_objects(schema)
            fields = schema["properties"]
            assert set(fields["forecasts"]["properties"]) == {p["id"] for p in obs["probes"]}
            actions = fields["actions"]
            assert actions["maxItems"] == 6
            assert [v["properties"]["do"]["enum"][0] for v in actions["items"]["anyOf"]] == list(
                VERBS
            )
            assert ("analysis" in fields) == (world.week in (1, 5))
            assert ("code" in fields) == (world.week in (3, 7))
            world.step({})
        assert any(
            f["json_schema"]["schema"]["properties"]["forecasts"]["properties"] for f in formats
        )
        assert ModelClient(config, client).response_format({}) == {"type": "json_object"}
        assert (
            StewardPolicy(dict(config, model="openai/gpt-oss-20b"), recipe, client).strict_openai()
            is False
        )


async def test_local_grammar_isolation_and_bypass():
    recipe = PolisRecipes().get("standard-v3.1")
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return reply(completion_tokens=2)

    async with mocked(handler) as client:
        cfg = dict(MODEL, structured_output="decision_schema")
        schema = StewardPolicy(cfg, recipe, client).response_schema({"probes": [{"id": "p1"}]})
        assert list(schema["properties"]["forecasts"]["properties"]) == ["p1"]
        assert schema["properties"]["actions"]["items"]["additionalProperties"]
        assert schema["properties"]["note"]["maxLength"] == 320
        assert "maxLength" not in SCHEMA["properties"]["note"]
        cfg.update(model="gpt-4.1-mini", constrain_output=False)
        _, usage = await StewardPolicy(cfg, recipe, client).decide(World(recipe, 11).observe())
        assert "response_format" not in bodies[-1] and usage["response_format"] == "text"


@pytest.mark.parametrize("name", ["standard-v3.1", "hell-v3.1"])
def test_reference_difficulty(name):
    recipe = PolisRecipes().get(name)
    assert recipe["seeds"] == [11, 12, 13]
    assert normalize(recipe) == recipe
    assert (
        suggested_rates(calibrate(recipe, range(1, 6), ["expert"]), recipe)
        == recipe["scoring"]["rates"]
    )
    rows = calibrate(recipe, policies=["passive", "expert"])
    assert all(not r["collapsed"] for r in rows[3:])
    assert min(r["total"] for r in rows[3:]) > max(r["total"] for r in rows[:3])
    assert sum(bool(r["collapsed"]) for r in rows[:3]) >= 2


def test_recovery_requires_food_and_contact():
    recipe = PolisRecipes().get("hell-v3.1")
    with pytest.raises(ValueError, match="civic_recovery"):
        normalize(dict(recipe, civic_recovery=1))

    def measure(fed, contacted, rate):
        w = World(dict(recipe, civic_recovery=rate), 11)
        obs = w.observe()
        assert "SQUARE" in render(obs) and obs["square"]["streak"] == 0
        r = w.present()[0]
        r.update(hungry=not fed, grievance=0.6, last_contact=w.week if contacted else None)
        npc.psychology_one(w, r)
        return r["grievance"]

    for fed, contact in [(True, False), (False, True), (True, True)]:
        delta = measure(fed, contact, 0) - measure(fed, contact, 0.065)
        assert delta == pytest.approx(0.6 * 0.065 if fed and contact else 0)
    w = World(recipe, 11)
    w.observe()
    before = w.stores.copy()
    apply_decision(w, {"actions": [{"do": "give", "to": "all", "amount": 0.001, "item": "coins"}]})
    assert w.stores == before and not w.ledger.gifts


def test_paired_sensitivity_to_one_seed():
    a = dict(
        configuration="a",
        seed_means={"1": 10, "2": 1, "3": 3},
        low=2,
        high=7,
        repeats=3,
        formats=["strict"],
    )
    b = dict(a, configuration="b", seed_means={"1": 2, "2": 4, "3": 3}, formats=["json_schema"])
    diff = compare(a, b)
    assert diff["gap"] > 0 and not diff["lead_survives_omission"]
    assert diff["repeat_ranges_overlap"] and not diff["same_wire_format"]


def test_cli_repeat_and_verified_study(tmp_path, monkeypatch):
    cfg = tmp_path / "model.json"
    cfg.write_text(json.dumps(MODEL))
    recipe = tmp_path / "recipe.json"
    recipe.write_text(json.dumps(dict(PolisRecipes().get("standard-v3.1"), seeds=[11])))
    runs = tmp_path / "runs"
    monkeypatch.setattr("unimatrix.polis.llm.StewardPolicy", LocalPolicy)
    args = parser().parse_args(
        [
            "run",
            "--model",
            str(cfg),
            "--recipe",
            str(recipe),
            "--repeat",
            "2",
            "--runs-dir",
            str(runs),
            "--explorer-dir",
            str(tmp_path / "explorer"),
        ]
    )
    result = execute(args)
    assert result["status"] == "completed" and len(result["runs"]) == 2
    paths = sorted(runs.glob("*/run.json"))
    with pytest.raises(ValueError, match="Duplicate"):
        analyze(paths * 2)
    study = execute(parser().parse_args(["study", "--verify", *map(str, paths)]))
    row = study["groups"][0]["configurations"][0]
    assert study["replay_verified"] and row["repeats"] == 2
    assert row["repeat_sd"] == row["within_seed_sd"] == 0
    assert len(row["domains"]) == 10 and all(d["repeat_sd"] == 0 for d in row["domains"].values())
    assert row["workshop"]["D10"]["all_repeats_solved"] == 6
    assert row["workshop"]["D10"]["common_solved"] == 12
    data = json.loads(paths[0].read_bytes())
    data["candidate"]["max_output_tokens"] = 123
    paths[0].write_text(json.dumps(data))
    assert len(analyze(paths)["groups"]) == 2
    data["status"] = "failed"
    paths[0].write_text(json.dumps(data))
    with pytest.raises(ValueError, match="incomplete"):
        analyze(paths)


def relief_world():
    recipe = PolisRecipes().get("hell-v3.1")
    recipe["story"]["nodes"] = [
        node for node in recipe["story"]["nodes"] if node["id"].startswith("relief_")
    ]
    w = World(recipe, 11)
    for r in w.present():
        r.update(grievance=0.5, food=1)
    w.week = 5
    w.stores["treasury"] = 60
    w.story.advance()
    assert w.story.status()["relief_petition"]["status"] == "active"
    return w


@pytest.mark.parametrize("project", ["well", "clinic", "granary"])
def test_relief_last_week_and_no_double_payment(project):
    w = relief_world()
    w.projects[project]["status"] = "done"
    w.stores["treasury"] = 59
    w.week = 10
    w.story.advance()
    assert "relief_paid" not in w.story.status()
    w.stores["treasury"] = 60
    w.week = 11
    w.story.advance()
    assert w.stores["treasury"] == 0
    assert "relief_paid" in w.story.status() and "relief_expired" not in w.story.status()
    w.stores["treasury"] = 100
    w.week = 12
    w.story.advance()
    assert w.stores["treasury"] == 100
    assert all(r["food"] == 2 and r["grievance"] == pytest.approx(0.32) for r in w.present())


@pytest.mark.parametrize("blocked", ["hunger", "project", "treasury"])
def test_petition_expires_if_requirements_fail(blocked):
    w = relief_world()
    if blocked != "project":
        w.projects["well"]["status"] = "done"
    if blocked == "hunger":
        for r in w.present():
            r["hungry"] = True
    if blocked == "treasury":
        w.stores["treasury"] = 59
    w.week = 11
    w.story.advance()
    assert "relief_expired" in w.story.status() and "relief_paid" not in w.story.status()
    assert all(r["food"] == 1 for r in w.present())
