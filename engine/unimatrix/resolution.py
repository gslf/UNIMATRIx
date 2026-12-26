"""Estimate paired accuracy sensitivity on measured precision sheets, offline."""

from math import sqrt
from random import Random

from .precision_study import compare_sheets, sign_flip, verified


def wilson(successes, n):
    """95% interval for Monte Carlo uncertainty, conditional on the measured blocks."""
    z = 1.96
    proportion = successes / n
    scale = 1 + z * z / n
    center = (proportion + z * z / (2 * n)) / scale
    half = z * sqrt(proportion * (1 - proportion) / n + z * z / (4 * n * n)) / scale
    return [max(0.0, center - half), min(1.0, center + half)]


def inject(pairs, count, rng, clustered):
    """Return left minus right gaps, with a known number of right successes removed."""
    gaps = [a - b for a, b in pairs]
    if not count:
        return gaps
    if sum(b for _, b in pairs) < count:
        return None
    if clustered:
        # Draw whole seeds until the last, possibly partial, block.
        for idx in rng.sample(range(len(pairs)), len(pairs)):
            drop = min(count, pairs[idx][1])
            gaps[idx] += drop
            count -= drop
            if count == 0:
                break
    else:
        slots = [idx for idx, (_, b) in enumerate(pairs) for _ in range(b)]
        for idx in rng.sample(slots, count):
            gaps[idx] += 1
    return gaps


def calibrate_blocks(blocks, total, target_pp, trials):
    """Shared resamples across scenarios. Keep both configurations and all repeats together."""
    losses = round(total * target_pp / 100)
    if not 0 < losses < total:
        raise ValueError("target must represent at least one error and less than the entire sample")
    scenarios = {"null": (0, False), "uniform": (losses, False), "clustered": (losses, True)}
    stats = {key: dict(feasible=0, detections=0) for key in scenarios}
    draw_rng = Random("UMX-paired-null-v1")
    fault_rng = {k: Random("UMX-loss-" + k) for k in scenarios}
    for _ in range(trials):
        draw = [
            pair[:: draw_rng.choice((-1, 1))] for pair in draw_rng.choices(blocks, k=len(blocks))
        ]
        for name, (lost, clustered) in scenarios.items():
            gaps = inject(draw, lost, fault_rng[name], clustered)
            if gaps is None:
                continue
            stats[name]["feasible"] += 1
            if (not lost or sum(gaps) > 0) and sign_flip(gaps) < 0.05:
                stats[name]["detections"] += 1
    for result in stats.values():
        hits = result["detections"]
        good = result["feasible"] == trials
        result.update(
            rate=hits / trials if good else None, mc95=wilson(hits, trials) if good else None
        )
    return dict(trials=trials, losses=losses, actual_pp=100 * losses / total, **stats)


def paired_resolution(left, right, target_pp=1.9, trials=2000):
    """Report measurement resolution, separately from any observed endpoint difference."""
    if not (0 < target_pp < 100 and 1 <= trials <= 10000):
        raise ValueError("invalid target or trial count")
    result = compare_sheets(left, right)
    a, b = verified(left), verified(right)

    def hits(side, s):
        return sum(sum(side[s, i]["hits"].values()) for i in range(left["repeats"]))

    blocks = [(hits(a, s), hits(b, s)) for s in sorted(left["seeds"])]
    observed = result["all"]
    power = calibrate_blocks(blocks, observed["pairs"], target_pp, trials)
    mde = observed["approx_mde80_pp"]
    bounds = power["uniform"]["mc95"]
    comparable = all(
        result[k] for k in ("same_declared_snapshot", "same_reported_model", "same_single_provider")
    )
    distinct = all(result["quantizations"]) and len(set(result["quantizations"])) == 2
    checks = dict(
        matched_model_and_provider=comparable,
        distinct_precisions=distinct and "unknown" not in result["quantizations"],
        replicated=left["repeats"] >= 2,
        sufficient_trials=trials >= 2000,
        estimate_under_two=mde is not None and mde < 2,
        simulated_loss_under_two=power["actual_pp"] < 2,
        uniform_power=bounds is not None and bounds[0] >= 0.8,
        null_control=power["null"]["rate"] < 0.065,
    )
    return dict(
        comparison=result, calibration=power, checks=checks, uniform_sub_two=all(checks.values())
    )
