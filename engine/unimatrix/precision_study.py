"""Regrade precision sheets and compare whole seed blocks, including every replicate."""

import re
from collections import Counter, defaultdict
from math import sqrt
from random import Random
from statistics import fmean, stdev

from .core.ids import digest
from .precision import SYSTEM, grade_sheet, prompt, protocol, sheet
from .precision_compact import compact_hash, compact_protocol


def sign_flip(differences):
    """Two-sided paired randomization under exchangeable labels within each seed."""
    gaps = [v for v in differences if v]
    target = abs(sum(gaps))
    if not target:
        return 1.0
    # A sign assignment is a subset of magnitudes to subtract twice. Count
    # the upper tail and double by symmetry. Pack the coefficients of
    # product(1 + x**abs(gap)) into integers with enough bits to avoid carries.
    width = len(gaps) + 1
    cutoff = (sum(map(abs, gaps)) - target) // 2
    mask = (1 << ((cutoff + 1) * width)) - 1
    counts = 1
    for gap in gaps:
        if abs(gap) <= cutoff:
            counts = (counts + (counts << (abs(gap) * width))) & mask
    # Reduction modulo base - 1 sums the coefficients, each assignment once.
    tail = counts % ((1 << width) - 1)
    return 2 * tail / (1 << len(gaps))


def paired_blocks(rows):
    """Map seed -> equally many paired binary outcomes. Positive deltas favor the right."""
    sizes = {len(v) for v in rows.values()}
    if len(sizes) != 1 or not all(sizes):
        raise ValueError("nonempty balanced blocks required")
    per_seed = sizes.pop()
    outcomes = Counter(pair for pairs in rows.values() for pair in pairs)
    diffs = [sum(int(b) - int(a) for a, b in rows[s]) for s in sorted(rows)]
    n = len(diffs)
    intervals = None
    resolution = None
    if n >= 2 and len(set(diffs)) > 1:
        rng = Random(1701)
        draws = sorted(sum(rng.choices(diffs, k=n)) for _ in range(10000))
        intervals = [round(100 * draws[i] / (per_seed * n), 3) for i in [249, 9749]]
        # Two-sided alpha .05, power .80, normal planning approximation, observed variability.
        resolution = round((1.96 + 0.842) * 100 * stdev(diffs) / per_seed / sqrt(n), 3)
    return dict(
        blocks=n,
        pairs=per_seed * n,
        both=outcomes[True, True],
        neither=outcomes[False, False],
        losses=outcomes[True, False],
        gains=outcomes[False, True],
        left=outcomes[True, True] + outcomes[True, False],
        right=outcomes[True, True] + outcomes[False, True],
        delta_pp=round(100 * fmean(diffs) / per_seed, 3),
        ci95_pp=intervals,
        sign_flip_p=sign_flip(diffs),
        approx_mde80_pp=resolution,
        seed_delta_pp={
            s: round(100 * v / per_seed, 3) for s, v in zip(sorted(rows), diffs, strict=True)
        },
    )


def verified(data):
    seeds = data["seeds"]
    repeats = data["repeats"]
    if not (
        data.get("complete")
        and seeds
        and len(set(seeds)) == len(seeds)
        and all(type(s) is int for s in seeds)
        and type(repeats) is int
        and 1 <= repeats <= 20
        and len(data["items"]) == len(seeds) * repeats
    ):
        raise ValueError("complete sheets with distinct seeds required")
    compact = data["protocol"] == compact_protocol()
    if not compact and data["protocol"] != protocol():
        raise ValueError("wrong precision protocol")
    expected = {(s, i) for s in seeds for i in range(repeats)}
    rows = {}
    for item in data["items"]:
        s, rep = item["seed"], item["repeat"]
        key = (s, rep)
        if key not in expected or key in rows:
            raise ValueError("unexpected or repeated observation")
        expected_hash = compact_hash(s) if compact else digest([SYSTEM, prompt(s)])
        if item["prompt_hash"] != expected_hash:
            raise ValueError("unexpected prompt")
        grade = grade_sheet(s, item["raw"])
        if any(grade[k] != item[k] for k in grade):
            raise ValueError("replay does not match stored score")
        rows[key] = item
    return rows


def final_object(seed, row):
    """Secondary analysis only. Accept one complete, unambiguous trailing object."""
    raw = row["raw"]
    if row["malformed"] and raw.count("{") == 1 and raw.count("}") == 1:
        match = re.search(r"(\{[^{}]*\})\s*(?:```)?\s*\Z", raw)
        if match:
            grade = grade_sheet(seed, match[1])
            if not grade["malformed"]:
                return grade
    return row


def compare_sheets(a, b):
    left, right = verified(a), verified(b)
    if (
        a["protocol"] != b["protocol"]
        or left.keys() != right.keys()
        or a["controls"] != b["controls"]
        or any(left[k]["response_format_hash"] != right[k]["response_format_hash"] for k in left)
    ):
        raise ValueError("different seeds, repeats, schemas or decoding controls")
    providers = {r.get("provider_name") for side in [left, right] for r in side.values()}
    actual = {r.get("provider_model") for side in [left, right] for r in side.values()}
    sets = defaultdict(lambda: defaultdict(list))
    extracted = [{k: final_object(k[0], row) for k, row in side.items()} for side in (left, right)]
    for seed, rep in sorted(left):
        key = seed, rep
        for q, (skill, _, _) in sheet(seed).items():
            pair = (left[key]["hits"][q], right[key]["hits"][q])
            sets["all"][seed].append(pair)
            sets[skill][seed].append(pair)
            sets["final_object"][seed].append(tuple(side[key]["hits"][q] for side in extracted))

    def quality(rows):
        changes = [
            v != rows[s, 0]["hits"][q]
            for (s, i), r in rows.items()
            if i
            for q, v in r["hits"].items()
        ]
        return dict(
            malformed=sum(v["malformed"] for v in rows.values()),
            missing=sum(v["missing"] for v in rows.values()),
            truncated=sum(
                v.get("finish_reason") in {"length", "max_tokens", "maxPredictedTokens"}
                for v in rows.values()
            ),
            repeat_disagreement_pp=round(100 * fmean(changes), 3) if changes else None,
        )

    return dict(
        models=[a["model"], b["model"]],
        quantizations=[a["quantization"], b["quantization"]],
        same_declared_snapshot=bool(a["snapshot"])
        and (a["model"], a["snapshot"]) == (b["model"], b["snapshot"]),
        same_reported_model=len(actual) == 1
        and not actual.intersection({None, "", "unknown", "unreported"}),
        same_single_provider=len(providers) == 1
        and not providers.intersection({None, "", "unknown", "unreported"}),
        quality=[quality(left), quality(right)],
        recovered_sheets=[
            sum(row["malformed"] and not extra[k]["malformed"] for k, row in rows.items())
            for rows, extra in zip([left, right], extracted, strict=True)
        ],
        **{k: paired_blocks(v) for k, v in sets.items()},
    )


def calibrate_precision(data, trials=500):
    """Estimate sensitivity to uniformly scattered errors using measured repeat noise.

    Resample entire seeds, swap A/B labels under the null, then convert a fixed
    number of successes on side B to failures without replacement. This simulates
    score corruption, not model quantization. Additional repeats require a new design.
    """
    rows = verified(data)
    if data["repeats"] != 2 or not 1 <= trials <= 10000:
        raise ValueError("two repeats and 1 to 10000 simulations required")
    seeds = sorted(data["seeds"])
    size = len(sheet(seeds[0])) * len(seeds)

    def simulate(extract):
        blocks = []
        for seed in seeds:
            pair = [rows[seed, i] for i in range(2)]
            if extract:
                pair = [final_object(seed, row) for row in pair]
            blocks.append([sum(row["hits"].values()) for row in pair])
        rng = Random("UMX-repeat-noise-v1")
        results = []
        for fraction in (0, 0.01, 0.02, 0.05, 0.10):
            changed = round(fraction * size)
            detected = 0
            feasible = 0
            for _ in range(trials):
                draw = [pair[:: rng.choice([-1, 1])] for pair in rng.choices(blocks, k=len(blocks))]
                gaps = [a - b for a, b in draw]
                slots = [idx for idx, (_, b) in enumerate(draw) for _ in range(b)]
                if len(slots) < changed:
                    continue
                feasible += 1
                for idx in rng.sample(slots, changed):
                    gaps[idx] += 1
                if (not changed or sum(gaps) > 0) and sign_flip([x for x in gaps if x]) < 0.05:
                    detected += 1
            results.append(
                dict(
                    losses=changed,
                    actual_pp=round(100 * changed / size, 3),
                    trials=trials,
                    feasible=feasible,
                    rejections=detected,
                    rate=detected / trials if feasible == trials else None,
                )
            )
        return results

    return dict(
        blocks=len(seeds), items_per_repeat=size, strict=simulate(False), final=simulate(True)
    )
