"""Independent answer checks, controlled loss, paired inference and integrity."""

import json
import re
from copy import deepcopy
from itertools import product
from math import ceil

import pytest

from unimatrix.main import execute, parser
from unimatrix.precision import Clerk, collect, grade_sheet, prompt, sheet
from unimatrix.precision_study import compare_sheets, final_object, paired_blocks, sign_flip

from .test_models import MODEL


def test_generated_keys_independently():
    for seed in range(60):
        assert len(sheet(seed)) == 24
        assert {k for k, _, _ in sheet(seed).values()} == {"trace", "allocation", "records"}
        for skill, text, answer in sheet(seed).values():
            nums = list(map(int, re.findall(r"\d+", text)))
            if skill == "allocation":
                stock, keep, size = nums[:3]
                loads, spare = divmod(stock - keep, size)
                expected = spare if "left over" in text else loads * nums[3] - 2 * ceil(loads / 3)
            elif skill == "trace":
                x, y, z = nums[:3]
                if "sum(" in text:
                    expected = sum((v + y) % z for v in range(x - 5, x + 1) if v % 2)
                else:
                    expected = min(x // y, z) * y + (x % y if x // y < z else 0)
            else:
                target, cutoff, qty = nums[-3:]
                active = {}
                for i in range(0, len(nums) - 3, 3):
                    w, k, v = nums[i : i + 3]
                    if w <= cutoff:
                        active[k] = v
                expected = active[target] * qty
            assert answer == expected


def test_parser_and_extraction_are_separate():
    answers = {k: v for k, (_, _, v) in sheet(1).items()}
    text = json.dumps(answers)
    assert not grade_sheet(1, text)["malformed"]
    assert grade_sheet(1, '{"Q01":4,"Q01":5}')["missing"] == 24
    assert grade_sheet(1, json.dumps(dict(answers, Q02=True)))["missing"] == 1
    for raw, ok in [
        ("preface\n```json\n" + text + "\n```", True),
        (text + text, False),
        (text + " trailing", False),
        (text[:-1], False),
        ("[]", False),
    ]:
        row = dict(raw=raw, **grade_sheet(1, raw))
        assert row["malformed"]
        assert all(final_object(1, row)["hits"].values()) == ok


def test_exact_sign_flip_and_degenerate_data():
    for diffs in ([0], [-1, 0, 1], [1, 1, 1, 1, 1, 1], [-3, 1, -1, 2, -2]):
        outcomes = [
            sum(a * b for a, b in zip(s, diffs, strict=True))
            for s in product([-1, 1], repeat=len(diffs))
        ]
        p = sum(abs(x) >= abs(sum(diffs)) for x in outcomes) / len(outcomes)
        assert sign_flip(diffs) == p
    assert paired_blocks({1: [(True, True)]})["approx_mde80_pp"] is None
    with pytest.raises(ValueError, match="balanced"):
        paired_blocks({1: [(True, True)], 2: []})


def test_preview_does_not_infer():
    a = execute(parser().parse_args(["precision", "--seeds", "31", "32"]))
    assert a["calls"] == 4 and a["prompts"] == [prompt(s) for s in (31, 32)]
    with pytest.raises(ValueError, match="distinct"):
        execute(parser().parse_args(["precision", "--seeds", "31", "31"]))


async def test_measured_difference_is_blocked_by_seed(tmp_path, monkeypatch):
    async def predict(self, s):
        values = {k: v for k, (_, _, v) in sheet(s).items()}
        if self.config["quantization"] == "fp8" and s % 4 == 0:
            values["Q01"] += 1
        return json.dumps(values), dict(provider_name="one", provider_model="test")

    monkeypatch.setattr(Clerk, "decide", predict)
    data = []
    for q in ["fp32", "fp8"]:
        path = tmp_path / (q + ".json")
        await collect(dict(MODEL, quantization=q), list(range(48)), path)
        data.append(json.loads(path.read_text()))
    a, b = data
    b["items"].reverse()
    result = compare_sheets(a, b)
    assert result["same_single_provider"] and result["same_declared_snapshot"]
    assert result["all"]["blocks"] == 48 and result["all"]["pairs"] == 2304
    assert result["all"]["delta_pp"] == -1.042 and result["all"]["losses"] == 24
    assert result["all"]["sign_flip_p"] == 2 / 2**12
    assert result["all"]["ci95_pp"][1] < 0
    assert compare_sheets(a, a)["all"]["sign_flip_p"] == 1
    for edit in (dict(controls="bad"), dict(items=b["items"][:-1]), dict(protocol="wrong")):
        with pytest.raises(ValueError):
            compare_sheets(a, dict(b, **edit))
    for edit in (dict(raw="{}"), dict(prompt_hash="bad"), dict(response_format_hash="other")):
        variant = deepcopy(b)
        variant["items"][0].update(edit)
        with pytest.raises(ValueError):
            compare_sheets(a, variant)


async def test_noise_calibration_has_null_and_handles_a_floor(tmp_path, monkeypatch):
    from unimatrix.precision_study import calibrate_precision

    async def predict(self, s):
        return "{}", {}

    monkeypatch.setattr(Clerk, "decide", predict)
    path = tmp_path / "floor.json"
    await collect(MODEL, list(range(10)), path)
    data = json.loads(path.read_text())
    result = calibrate_precision(data, 20)
    assert result["strict"][0]["rate"] == 0
    assert result["final"][-1]["rate"] is None
    assert result["strict"][-1]["feasible"] == 0
    with pytest.raises(ValueError, match="two repeats"):
        calibrate_precision(dict(data, repeats=1, items=data["items"][:10]), 20)
