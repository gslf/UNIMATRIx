"""Fixed trajectories, quantization contrasts and field regressions."""

import json
from copy import deepcopy
from itertools import product

import pytest

from unimatrix.main import execute, parser
from unimatrix.panel import (
    HARD_ORDERS,
    ORDERS,
    cases,
    compare_panels,
    evidence_profile,
    paired_counts,
    run_panel,
    score_case,
)
from unimatrix.polis.briefing import render
from unimatrix.polis.llm import StewardPolicy, system_prompt
from unimatrix.polis.recipe import PolisRecipes
from unimatrix.polis.workshop import expression
from unimatrix.polis.world import World

from .test_models import MODEL


def test_evidence_tracks_partial_recall_and_penalizes_duplicate_citations():
    rows = [
        {"evidence": ["A", "B"], "sources": ["A", "A", "C"]},
        {"evidence": ["X"], "sources": []},
    ]
    assert evidence_profile(rows) == dict(
        matched=1, cited=3, required=3, precision=1 / 3, recall=1 / 3, f1=1 / 3
    )
    assert evidence_profile(rows[1:])["f1"] == 0
    assert evidence_profile(rows[1:])["precision"] is None


def test_rejected_festival_has_no_cooldown_or_hidden_cost():
    world = World(PolisRecipes().get("standard-v4"), 31)
    world.observe()
    world.stores.update(granary=0, treasury=20)
    festival = dict(do="gather", kind="festival")
    from unimatrix.polis.actions import apply_decision

    assert apply_decision(world, dict(actions=[festival]))[0]["status"] == "rejected"
    assert world.stores["treasury"] == 20 and "festival" not in world.gatherings
    world.stores["granary"] = len(world.present()) / 2
    action = apply_decision(world, dict(actions=[festival]))[0]
    assert action["status"] == "done" and "weaker" not in action["text"]
    assert world.stores["treasury"] == 5 and world.stores["granary"] == 0
    assert "A festival costs 15 coins" in system_prompt(world.recipe)


@pytest.mark.parametrize("orders", [ORDERS, HARD_ORDERS])
def test_transfer_programs_exhaustive(orders):
    hard = orders is HARD_ORDERS
    ferry, kiln = [expression(job.solution) for job in orders]
    for x, y, z in product(range(31), repeat=3):
        passengers = min(x, z)
        income = sum(y for seat in range(1, passengers + 1) if seat % 4)
        tolls = 7 * len(range(0, passengers, 5))
        extra = len(range(11, passengers + 1)) if hard else 0
        assert ferry(x, y, z) == max(0, income - tolls - extra)
        left = max(0, x - y)
        batches, singles = divmod(left, z) if z else (0, left)
        assert kiln(x, y, z) == batches * (z + 2) + singles - (left // 5 if hard else 0)


@pytest.mark.parametrize("name", ["standard-v4", "hell-v4"])
def test_reference_tasks_and_trajectory_isolation(name):
    recipe = PolisRecipes().get(name)
    seen = []
    for obs, world in cases(recipe, 31, True):
        job, key = world.commission
        seen.append((obs["week"], job["domain"]))
        if job["domain"] == "D9":
            hard = name == "hell-v4"
            late = obs["week"] > 1
            plans = []
            for x, y in product(range(1, 20), repeat=2):
                if (
                    2 * x + 3 * y > 19 + 2 * late + 5 * hard
                    or 6 * x + 5 * y + 4 * (x >= 3) > 41 + 6 * late + 5 * hard
                ):
                    continue
                results = [11 * x + 4 * y, 3 * x + 12 * y]
                if hard:
                    results.append(7 * x + 5 * y - 6 * (y > 3))
                plans.append(min(results) - 2 * abs(x - y))
            answer = dict(analysis=max(plans))
        elif job["domain"] == "D10":
            answer = dict(code=key[0].solution)
        else:
            assert len(key["sources"]) <= 8
            ids = {r["id"] for page in obs["archive"] for r in page["postings"]}
            ids.update(f"W{p['week']:02d}" for p in obs["archive"])
            assert set(key["sources"]) <= ids
            assert (
                key["recall"]
                == (
                    {"standard-v4": [-32, -336], "hell-v4": [-153, 162]}[name][
                        int(world.week == recipe["ticks"])
                    ]
                )
            )
            answer = dict(recall=key["recall"], sources=key["sources"])
        result = score_case(world, answer)
        assert result["status"] == "passed"
        if job["domain"] == "D10":
            assert result["fixed_passes"] == result["fixed_tests"] == 31
    assert len(seen) == 6 and seen[-1] == (recipe["ticks"], "D11")
    assert [d for _, d in seen] == ["D9", "D10", "D11"] * 2
    ordinary = list(cases(recipe, 31))
    assert len(ordinary) == (22 if name == "standard-v4" else 30)
    for obs, _ in ordinary:
        if obs["commission"]["domain"] == "D10":
            text = render(obs)
            assert "Counts cannot be negative" in text
            assert ("even if scrap pays more" in text) == (obs["commission"]["title"] == "Workshop")


def test_preview_is_offline_and_unscored(tmp_path):
    path = tmp_path / "a.json"
    args = parser().parse_args(["panel", "--stretch", "--output", str(path)])
    p = execute(args)
    assert p == json.loads(path.read_text())
    assert p["complete"] and all("score" not in row for row in p["items"])
    with pytest.raises(ValueError, match="scored panels"):
        compare_panels(p, p)
    with pytest.raises(FileExistsError):
        execute(args)
    with pytest.raises(ValueError, match="public archive"):
        execute(parser().parse_args(["panel", "--recipe", "standard-v3.1"]))


async def test_matched_comparison_counts_and_rejects_mismatches(tmp_path, monkeypatch):
    recipe = PolisRecipes().get("hell-v4")

    async def predict(self, obs):
        answer = {"actions": []}
        if obs["week"] == 1 and self.config["quantization"] == "fp8":
            answer["analysis"] = next(
                c
                for _, c in [w.commission for _, w in cases(recipe, 31, True)]
                if isinstance(c, int)
            )
        return json.dumps(answer), dict(provider_name="Example", finish_reason="stop")

    monkeypatch.setattr(StewardPolicy, "decide", predict)

    async def run(quant):
        cfg = dict(MODEL, context_bytes_verified=110000, quantization=quant)
        return await run_panel(recipe, 31, True, cfg, tmp_path / (quant + ".json"))

    a, b = await run("fp8"), await run("fp4")
    result = compare_panels(a, b)
    assert result["same_snapshot"] and result["same_provider"]
    assert result["discordant_weeks"] == [1]
    assert result["all"]["left_only"] == 1 and result["all"]["delta_pp"] == -16.67
    assert result["domains"]["D11"]["floor"]
    assert result["audit_value"]["floor"] and result["audit_evidence"]["floor"]
    assert result["audit_records"][0]["required"] > 0
    assert result["audit_records"][0]["recall"] == 0
    assert result["program_checks"] == [{"fixed_tests": 62, "fixed_passes": 0}] * 2
    mixed = deepcopy(b)
    mixed["items"][0]["provider_name"] = "Second"
    assert not compare_panels(a, mixed)["same_provider"]
    assert result["identical_responses"] == 5
    b["items"].reverse()
    assert compare_panels(a, b) == result
    for field in ("controls", "engine", "seed", "recipe_hash", "protocol"):
        with pytest.raises(ValueError, match="protocols"):
            compare_panels(a, dict(b, **{field: "different"}))
    for field in ("prompt_hash", "response_format_hash"):
        other = deepcopy(b)
        other["items"][0][field] = "different"
        with pytest.raises(ValueError, match="prompts"):
            compare_panels(a, other)
    with pytest.raises(ValueError, match="complete"):
        compare_panels(a, dict(b, complete=False))
    with pytest.raises(ValueError, match="duplicate"):
        compare_panels(a, dict(b, items=b["items"][:1] * 6))
    assert paired_counts([(True, True)])["ceiling"]
    with pytest.raises(ValueError):
        paired_counts([])


def test_field_disagreements_are_detectable_on_identical_worlds():
    """The three observed Hell disagreements, independent of provider labels and sampling."""
    recipe = PolisRecipes().get("hell-v4")
    contrasts = [
        (32, 1, {"analysis": 10}, {"analysis": 9}),
        (
            31,
            49,
            {"code": "min(x//y,z)*6 + (x - min(x//y,z)*y) if y>0 else x"},
            {"code": "(x//y)*6 + (x%y) + (x if y==0 else 0)"},
        ),
        (
            33,
            35,
            {"recall": -1, "sources": ["R31.12", "R32.06"]},
            {"recall": -1, "sources": ["R31.12", "R32.06", "R32.09"]},
        ),
    ]
    for seed, week, correct, faulty in contrasts:
        world = next(w for obs, w in cases(recipe, seed) if obs["week"] == week)
        left = score_case(deepcopy(world), json.dumps(correct))
        right = score_case(deepcopy(world), json.dumps(faulty))
        assert left["status"] == "passed"
        assert not right["parse_error"] and right["status"] in {"invalid", "failed"}
        if "code" in faulty:
            # CPython versions describe integer division by zero differently.
            assert "division" in right["failure"] and "by zero" in right["failure"]
            assert right["fixed_passes"] < left["fixed_passes"]
        elif "recall" in faulty:
            assert right["value_ok"] and not right["proof_ok"]
        else:
            assert right["expected"] == 10
