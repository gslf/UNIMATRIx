"""Fully autonomous weekly inference, paired only through random seed inputs."""

import json
from itertools import count

import pytest

from unimatrix import autonomous
from unimatrix.main import execute, parser
from unimatrix.paired_sampling import turn_seed
from unimatrix.polis.llm import StewardPolicy

from .test_models import MODEL

CFG = dict(MODEL, context_bytes_verified=110000, temperature=0, seed=8)


def test_preview_is_offline_and_uses_separate_streams():
    args = parser().parse_args(["autonomous", "--recipe", "hell-v4", "--seeds", "91", "92"])
    assert execute(args)["max_decisions"] == 208
    seeds = {
        turn_seed(m, k, s, w)
        for m in (1, 2)
        for k in ("standard-v4", "hell-v4")
        for s in (91, 92)
        for w in (1, 2)
    }
    assert len(seeds) == 16 and min(seeds) >= 0 and max(seeds) < 2**31
    for invalid in ([3], [3, 3], [-1, 0]):
        with pytest.raises(ValueError):
            autonomous.schedule("standard-v4", invalid, 3)


async def test_live_pair_verified_streams_and_resume(tmp_path, monkeypatch):
    calls = []
    ids = count()

    async def decide(self, obs):
        seed = self.config["seed"]
        calls.append(seed)
        return '{"actions":[]}', dict(
            sampling_requested=dict(seed=seed, temperature=0),
            purpose="decision",
            provider_request_id=f"req-{next(ids)}",
            system_prompt=self.system_prompt(),
        )

    monkeypatch.setattr(StewardPolicy, "decide", decide)
    args = ("standard-v4", [91, 92], 123, [CFG, CFG], tmp_path)
    await autonomous.collect(*args, parallelism=2)
    result = autonomous.analyze(tmp_path)
    assert result["distinct_receipts"] == len(calls) == 2 * len(set(calls))
    assert CFG["seed"] == 8 and result["replay_verified"]
    assert all(v["collapsed"] for b in result["blocks"] for v in b["scores"])
    assert not result["uniform_sub_two"]
    await autonomous.collect(*args)
    assert len(calls) == result["distinct_receipts"]
    with pytest.raises(ValueError, match="changed study"):
        await autonomous.collect("standard-v4", [91, 92], 4321, [CFG, CFG], tmp_path)
    log = tmp_path / "A" / "91" / "decisions.jsonl"
    original = log.read_text().splitlines()

    def change(field, v):
        row = json.loads(original[0])
        row["usage"][field] = v
        log.write_text("\n".join([json.dumps(row), *original[1:]]) + "\n")

    change("sampling_requested", {"seed": -1})
    with pytest.raises(ValueError, match="sampling stream"):
        autonomous.analyze(tmp_path)
    change("provider_request_id", json.loads(original[1])["usage"]["provider_request_id"])
    with pytest.raises(ValueError, match="duplicate inference"):
        autonomous.analyze(tmp_path)
    log.write_text("\n".join(original[:-1]) + "\n")
    with pytest.raises(ValueError, match="missing decision"):
        autonomous.analyze(tmp_path)


async def test_incompatible_controls_fail_before_inference(tmp_path):
    with pytest.raises(ValueError, match="matching sampling"):
        await autonomous.collect("hell-v4", [1, 2], 123, [CFG, dict(CFG, temperature=1)], tmp_path)
    assert not list(tmp_path.iterdir())


def test_signed_rank_tied_exact_two_sided_and_symmetry():
    from unimatrix.shift import shift_check, signed_rank

    assert signed_rank([0, 0]) == (0, 1)
    assert signed_rank([2, 2, 2, 0]) == (1, 0.25)
    assert signed_rank([-2, -2, -2]) == (-1, 0.25)
    assert signed_rank([1, 2, -3]) == (0, 1)
    assert signed_rank([4, -1, 2, 2])[1] == signed_rank([-4, 1, -2, -2])[1]
    result = shift_check([(20, 20 + i % 2) for i in range(16)], 2, 250)
    assert result["uniform"]["rate"] == 1


def test_confirmation_fresh_reproducible_offline(tmp_path):
    pilot = dict(autonomous.schedule("hell-v4", [91, 92], 1), arms=[autonomous.arm_config(CFG)] * 2)
    result = dict(plan=pilot, planned_fresh_seeds=32)
    plan = autonomous.confirmation(result)
    assert len(set(plan["seeds"])) == 32 and not set(plan["seeds"]).intersection(pilot["seeds"])
    assert plan == autonomous.confirmation(result)
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    preview = execute(parser().parse_args(["autonomous", "--confirm", str(path)]))
    assert preview["max_decisions"] == 32 * 52 * 2
    with pytest.raises(ValueError, match="already specifies"):
        execute(parser().parse_args(["autonomous", "--confirm", str(path), "--master", "5"]))
    with pytest.raises(ValueError, match="unusable"):
        autonomous.confirmation(dict(result, planned_fresh_seeds=None))


def test_inverted_power_uses_whole_pairs_and_retains_large_offsets():
    from unimatrix.total_resolution import calibrate, total_power

    gaps = [1100 + i % 3 for i in range(100)]
    result = total_power([(2000, 2000 + d) for d in gaps])
    minimum = result["simulation"]["uniform"]["min_loss80"]
    assert result["approx_mde80_pp"] < 0.01 < 2 < result["simulated_mde80_pp"]
    assert not result["uniform_sub_two"]
    assert calibrate(gaps, minimum, 4000)["uniform"]["mc95"][0] >= 0.8
    assert calibrate(gaps, minimum - 0.001, 4000)["uniform"]["mc95"][0] < 0.8
    assert total_power([(1, 1)] * 16)["simulated_mde80_pp"] is None


def test_replay_allows_only_equivalent_workshop_exception_text():
    def report(actual):
        return dict(frames=[dict(commission=dict(cases=[dict(expected=0, actual=actual)]))])

    old = report("integer division or modulo by zero")
    new = report("division by zero")
    assert autonomous.replay_matches(old, new)
    assert autonomous.replay_matches(new, old)
    assert not autonomous.replay_matches(new, report(0))
    assert not autonomous.replay_matches(old, dict(new, score=0))
    assert not autonomous.replay_matches(new, report("wrong answer"))
