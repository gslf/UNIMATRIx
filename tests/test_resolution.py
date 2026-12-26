"""Paired power, compatible scoring and preservation of the historical format."""

import json
from collections import Counter
from copy import deepcopy
from random import Random

import pytest

from unimatrix.main import execute, parser
from unimatrix.precision import Clerk, collect, grade_sheet, prompt, sheet
from unimatrix.precision_compact import collect_compact, compact_prompt, compact_protocol
from unimatrix.precision_study import compare_sheets, sign_flip
from unimatrix.resolution import calibrate_blocks, inject, paired_resolution, wilson

from .test_models import MODEL


def test_sign_flip_matches_reference_on_realistic_blocks():
    rng = Random(87)
    for count in (1, 4, 20, 48, 192):
        gaps = [rng.randint(-9, 8) for _ in range(count)]
        freq = Counter({0: 1})
        for d in gaps:
            tmp = Counter()
            for score, v in freq.items():
                tmp[score + d] += v
                tmp[score - d] += v
            freq = tmp
        want = sum(v for k, v in freq.items() if abs(k) >= abs(sum(gaps))) / 2**count
        assert sign_flip(gaps) == want
        assert sign_flip([-v for v in gaps]) == want
    assert sign_flip([1] * 48) == 2 / 2**48
    assert sign_flip([0] * 100) == 1.0


def test_compact_preview_preserves_items_and_grader():
    args = parser().parse_args(["precision", "--seeds", "12", "11", "--compact"])
    preview = execute(args)
    assert preview["protocol"] == compact_protocol()
    assert preview["calls"] == 4
    for s, text in zip([12, 11], preview["prompts"], strict=True):
        assert text == compact_prompt(s) and text.startswith(prompt(s))
        values = {k: v for k, (_, _, v) in sheet(s).items()}
        assert all(grade_sheet(s, json.dumps(values))["hits"].values())
        assert grade_sheet(s, "preface " + json.dumps(values))["missing"] == 24


def test_injection_conserves_losses_without_replacement():
    pairs = [(3, 5), (0, 0), (6, 2), (4, 9)]
    for clustered in (False, True):
        for loss in range(17):
            gaps = inject(pairs, loss, Random(9), clustered)
            assert sum(gaps) == sum(a - b for a, b in pairs) + loss
            assert all(a - b <= g <= a for (a, b), g in zip(pairs, gaps, strict=True))
        assert inject(pairs, 17, Random(8), clustered) is None
    assert inject([(5, 5)] * 8, 5, Random(3), True).count(5) == 1
    assert wilson(1600, 2000)[0] < 0.8 < wilson(1600, 2000)[1]
    result = calibrate_blocks([(0, 0)] * 12, 576, 1.9, 100)
    assert result["uniform"]["rate"] is None
    assert result["null"]["rate"] == 0
    with pytest.raises(ValueError, match="one error"):
        calibrate_blocks([(1, 1)], 24, 0.1, 10)


async def test_resolution_replays_all_responses_and_rejects_mixed_formats(monkeypatch, tmp_path):
    async def predict(self, s):
        values = {k: v for k, (_, _, v) in sheet(s).items()}
        if self.config["quantization"] == "fp8" and s % 4 == 0:
            values["Q02"] += 1
        return json.dumps(values), dict(provider_name="Example", provider_model="test")

    monkeypatch.setattr(Clerk, "decide", predict)
    seeds = list(range(64))
    files = []
    for q in ["fp32", "fp8", "old"]:
        path = tmp_path / (q + ".json")
        method = collect if q == "old" else collect_compact
        await method(dict(MODEL, quantization=q), seeds, path)
        files.append(json.loads(path.read_text()))
    a, b, old = files
    with pytest.raises(ValueError, match="different"):
        compare_sheets(a, old)
    with pytest.raises(FileExistsError):
        await collect_compact(MODEL, seeds, tmp_path / "fp8.json")
    out = paired_resolution(a, b)
    assert out["uniform_sub_two"]
    assert out["comparison"]["all"]["pairs"] == 3072
    assert out["calibration"]["losses"] == 58
    assert out["calibration"]["clustered"]["rate"] < out["calibration"]["uniform"]["rate"]
    assert not paired_resolution(a, b, 1.9, 25)["uniform_sub_two"]
    assert not paired_resolution(a, a)["uniform_sub_two"]
    mixed = deepcopy(b)
    mixed["items"][3]["provider_name"] = "Other"
    assert not paired_resolution(a, mixed)["uniform_sub_two"]
    with pytest.raises(ValueError, match="invalid"):
        paired_resolution(a, b, target_pp=float("nan"))
    with pytest.raises(ValueError, match="unexpected prompt"):
        variant = deepcopy(b)
        variant["items"][1]["prompt_hash"] = "replaced"
        paired_resolution(a, variant)
