"""Sensitivity of the post-penalty score, separate from sheet accuracy."""

import json
from copy import deepcopy

import pytest

from unimatrix.main import execute, parser
from unimatrix.polis.recipe import PolisRecipes, normalize
from unimatrix.total_impact import collect, compare
from unimatrix.total_resolution import compare_runs, plan_batches, total_power

from .test_models import MODEL
from .test_workshop import LocalPolicy


def test_noise_and_pairing():
    pairs = [(5000 + i * 300, 5000 + i * 300 - 120 + (-1) ** i * 80) for i in range(32)]
    report = total_power(pairs, expert_mean=9500)
    assert report["uniform_sub_two"]
    assert report["delta"] == -120
    assert report["delta_pp"] == pytest.approx(-120 / 110)
    low, high = report["mde80_bootstrap95_pp"]
    assert 0 < low <= report["approx_mde80_pp"] <= high
    assert report["tested_loss"] == 180.5
    assert report["ci95"][1] < 0
    assert report["approx_mde80_expert_pp"] > report["approx_mde80_pp"]
    assert not total_power(pairs, trials=100)["uniform_sub_two"]
    assert not total_power(pairs, target_pp=2)["uniform_sub_two"]
    assert not total_power(pairs[:8])["uniform_sub_two"]
    # A single collapse remains in the outcome, even among stable pairs.
    pairs[0] = (10000, 1000)
    noisy = total_power(pairs)
    assert not noisy["uniform_sub_two"] and noisy["planned_fresh_seeds"] > len(pairs)
    assert noisy["simulation"]["uniform"]["rate"] < 0.8


def test_degenerate_no_certificate():
    flat = total_power([(100, 100)] * 100)
    assert not flat["uniform_sub_two"] and flat["simulation"] is None
    assert flat["approx_mde80_pp"] is None and flat["planned_fresh_seeds"] is None
    for bad in ([], [(1, 1)], [(1, 1), (2, float("nan"))], [(1, 1), (2, -3)]):
        with pytest.raises(ValueError):
            total_power(bad)


def test_batches(tmp_path):
    result = dict(planned_fresh_seeds=19, recipe="hell-v4", blocks=[dict(seed=7)], repeats=2)
    root = tmp_path / "fresh"
    assert plan_batches(result, root)["max_decisions"] == 19 * 4 * 52
    batches = [normalize(json.loads(f.read_text())) for f in sorted(root.glob("*.json"))]
    assert [len(r["seeds"]) for r in batches] == [8, 8, 3]
    assert all(r == dict(PolisRecipes().get("hell-v4"), seeds=r["seeds"]) for r in batches)
    seeds = {s for r in batches for s in r["seeds"]}
    assert len(seeds) == 19 and not seeds.intersection({7, 31, 32, 33})
    with pytest.raises(FileExistsError):
        plan_batches(result, root)


async def test_impact_replays_without_inference(tmp_path, monkeypatch):
    monkeypatch.setattr("unimatrix.total_impact.StewardPolicy", LocalPolicy)
    path = tmp_path / "impact.json"
    assert (await collect("hell-v4", [31, 32]))["max_decisions"] == 2
    data = await collect("hell-v4", [31, 32], MODEL, path)
    assert compare(data, json.loads(path.read_text()))["delta"] == 0
    with pytest.raises(FileExistsError):
        await collect("hell-v4", [31, 32], MODEL, path)
    with pytest.raises(ValueError):
        await collect("hell-v4", [31, 31])
    for key, value in (("total", 0), ("observation", "bad"), ("week", 0)):
        bad = deepcopy(data)
        bad["rows"][0][key] = value
        with pytest.raises(ValueError):
            compare(data, bad)
    with pytest.raises(ValueError):
        compare(data, dict(data, complete=False))


def test_full_cli_balanced_replay(tmp_path, monkeypatch):
    monkeypatch.setattr("unimatrix.polis.llm.StewardPolicy", LocalPolicy)
    cfg = tmp_path / "model.json"
    cfg.write_text(json.dumps(dict(MODEL, context_bytes_verified=110000)))
    paths = []
    for seed in (822, 823):
        recipe = tmp_path / "recipe.json"
        recipe.write_text(json.dumps(dict(PolisRecipes().get("standard-v4"), seeds=[seed])))
        root = tmp_path / str(seed)
        args = [
            "run",
            "--model",
            str(cfg),
            "--recipe",
            str(recipe),
            "--repeat",
            "2",
            "--runs-dir",
            str(root),
            "--explorer-dir",
            str(tmp_path / "explorer"),
        ]
        execute(parser().parse_args(args))
        paths.extend(sorted(root.glob("*/run.json")))
    result = execute(
        parser().parse_args(
            ["total-resolution", "--left", *map(str, paths[::2]), "--right", *map(str, paths[1::2])]
        )
    )
    assert result["seeds"] == 2 and result["repeats"] == 1 and result["delta"] == 0
    assert result["replay_verified"] and not result["uniform_sub_two"]
    with pytest.raises(ValueError, match="duplicate"):
        compare_runs(paths[:1], paths[:1])
    with pytest.raises(ValueError, match="matched"):
        compare_runs(paths[::2], paths[1:2])
    report = paths[0].parent / "seed-822" / "report.json"
    data = json.loads(report.read_text())
    data["score"]["total"] += 1
    report.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="replay"):
        compare_runs(paths[::2], paths[1::2])


def test_sizing_retains_large_gaps_under_exchanged_null():
    # A large offset vanishes in centered SD. Swapping the labels restores it.
    pairs = [(5000, 8000 + i) for i in range(32)]
    result = total_power(pairs)
    assert result["planning_sd"] > 3000
    assert result["planned_fresh_seeds"] > 2000
    assert not result["uniform_sub_two"]
    assert result["checks"]["below_two"]


def test_program_control_uses_bounded_arithmetic_and_live_scores(tmp_path):
    from unimatrix.core.ids import digest

    from .tools.audit_governors import compare as compare_programs
    from .tools.audit_governors import compute, prompts

    assert compute("x * (y-z)", 4, 3, 1) == 8
    assert compute("1//0", 4, 3, 1) is None
    assert compute("open('forbidden')", 4, 3, 1) is None
    program = dict(
        normal=["build", "quota", "teach", "mediate", "inspect"],
        crisis=["buy", "aid", "talk"],
        quota=5,
        buffer=8,
        reserve=50,
        interval=4,
        confidence=75,
        projects=["well", "school"],
        code={},
        analysis=["x"] * 8,
        audit=dict(
            cutoff="query",
            broker="last",
            rate="last",
            census="permit",
            loads="x*(y-z)",
            reserve="max(0,10*y-z)*x",
        ),
    )
    path = tmp_path / "program.json"
    name = "hell-v4"
    path.write_text(
        json.dumps(dict(raw=json.dumps(program), prompt=digest(prompts(PolisRecipes().get(name)))))
    )
    data = compare_programs(name, path, path, 7100000, 2, 1)
    assert data["conditional_on_programs"]["delta"] == 0
    assert data["blocks"][0]["totals"][0] > 0
    assert not data["conditional_on_programs"]["uniform_sub_two"]
    with pytest.raises(ValueError, match="unmatched"):
        compare_programs("standard-v4", path, path, 7100000, 2, 1)
