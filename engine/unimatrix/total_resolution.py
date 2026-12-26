"""Paired power on complete, post-penalty v4 scores. A block is a world seed."""

from collections import defaultdict
from math import ceil, floor, isfinite, sqrt
from pathlib import Path
from random import Random
from statistics import fmean, stdev

from .core.ids import digest
from .persistence.json_files import read_json, write_json
from .polis.recipe import PolisRecipes
from .polis.simulate import run
from .resolution import wilson
from .study import read_trial

V4 = ("standard-v4", "hell-v4")
POINTS_PER_PP = 110  # 11 domains x 1,000 calibration points / 100, never a ceiling


def critical(n):
    """Two-sided 5% Student critical value, df=n-1."""
    small = (
        12.706,
        4.303,
        3.182,
        2.776,
        2.571,
        2.447,
        2.365,
        2.306,
        2.262,
        2.228,
        2.201,
        2.179,
        2.160,
        2.145,
        2.131,
        2.120,
        2.110,
        2.101,
        2.093,
        2.086,
        2.080,
        2.074,
        2.069,
        2.064,
        2.060,
        2.056,
        2.052,
        2.048,
        2.045,
        2.042,
    )
    if n <= 31:
        return small[n - 2]
    # Cornish-Fisher expansion through third order.
    z, v = 1.959964, n - 1
    return (
        z
        + (z**3 + z) / (4 * v)
        + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * v**2)
        + (3 * z**7 + 19 * z**5 + 17 * z**3 - 15 * z) / (384 * v**3)
    )


def calibrate(gaps, shift, trials):
    """Exchange labels within resampled pairs. Re-estimate dispersion in each draw."""
    n = len(gaps)
    cutoff = critical(n)
    rng = Random("UMX-total-block-v1")
    signed = gaps + [-x for x in gaps]
    hits = dict(null=0, uniform=0, concentrated=0)
    boundaries = []
    count = ceil(n / 4)
    extra = n * shift / count
    for _ in range(trials):
        draw = rng.choices(signed, k=n)
        s = sum(draw)
        sq = sum(x * x for x in draw)
        # Compare the absolute sum to t * sqrt(n) * sample SD.
        threshold = cutoff * sqrt(max(0, n * sq - s * s) / (n - 1))
        hits["null"] += abs(s) > threshold
        hits["uniform"] += s + n * shift > threshold
        # A common shift leaves the paired sample variance unchanged. Invert this
        # exact draw's rejection rule before applying the concentrated shift.
        boundaries.append((threshold - s) / n)
        # The first quarter is random because the draw is iid.
        sq += 2 * extra * sum(draw[:count]) + count * extra**2
        s += n * shift
        hits["concentrated"] += s > cutoff * sqrt(max(0, n * sq - s * s) / (n - 1))
    results = {k: dict(rate=h / trials, mc95=wilson(h, trials)) for k, h in hits.items()}
    if trials >= 2000:
        needed = next(
            k for k in range(ceil(0.8 * trials), trials + 1) if wilson(k, trials)[0] >= 0.8
        )
        # Strict inequality. Round upwards to the next ledger millipoint.
        limit = sorted(boundaries)[needed - 1]
        results["uniform"]["min_loss80"] = max(1, floor(limit * 1000) + 1) / 1000
    return results


def mde_interval(gaps, trials):
    """Percentile bootstrap across villages, with the original arm order preserved."""
    rng = Random("UMX-total-spread-v1")
    n = len(gaps)
    values = []
    # Center once to avoid cancellation for large, almost constant differences.
    mean = fmean(gaps)
    centered = [gap - mean for gap in gaps]
    for _ in range(trials):
        sample = rng.choices(centered, k=n)
        ss = sum(g * g for g in sample) - sum(sample) ** 2 / n
        values.append(2.802 * sqrt(max(0, ss) / (n * (n - 1))) / POINTS_PER_PP)
    values.sort()
    return [values[int((trials - 1) * 0.025)], values[ceil((trials - 1) * 0.975)]]


def total_power(pairs, *, target_pp=1.9, trials=4000, expert_mean=None):
    """Estimate sensitivity at the observed sample size. Positive differences favor right."""
    n = len(pairs)
    if n < 2 or not 0 < target_pp < 100 or not 1 <= trials <= 10000:
        raise ValueError("need at least two seeds, a valid target and 1 to 10000 trials")
    if any(not isfinite(x) or x < 0 for pair in pairs for x in pair):
        raise ValueError("invalid total")
    gaps = [b - a for a, b in pairs]
    a, b = map(fmean, zip(*pairs))
    delta, sd = fmean(gaps), stdev(gaps)
    se = sd / sqrt(n)
    half = critical(n) * se
    effect = 2.802 * se
    target = POINTS_PER_PP * target_pp
    if expert_mean is not None and (not isfinite(expert_mean) or expert_mean <= 0):
        raise ValueError("invalid expert reference")
    # Also test the smaller shift on the benchmark's existing expert-relative scale.
    tested = min(target, expert_mean * target_pp / 100) if expert_mean else target
    simulation = calibrate(gaps, tested, trials) if sd else None
    minimum = simulation["uniform"].get("min_loss80") if simulation else None
    checks = dict(
        distinct_seeds=n >= 16,
        nonzero_spread=sd > 0,
        sufficient_trials=trials >= 2000,
        below_two=target_pp < 2 and 0 < effect < tested,
        null_control=bool(simulation and simulation["null"]["rate"] <= 0.065),
        uniform_power=bool(simulation and simulation["uniform"]["mc95"][0] >= 0.8),
    )
    # Plan a separate fixed-size confirmation at ~90% nominal power, with a 10% SD margin.
    # Swapping the two arms retains any large systematic difference in null draws.
    # A plan based on centered SD alone could fail its own power check.
    planning_sd = max(sd, sqrt(fmean(g * g for g in gaps)))
    planned = max(16, ceil((3.242 * 1.1 * planning_sd / tested) ** 2)) if sd else None
    return dict(
        seeds=n,
        left=a,
        right=b,
        delta=delta,
        delta_pp=delta / POINTS_PER_PP,
        ci95=[delta - half, delta + half] if sd else None,
        paired_sd=sd,
        different_totals=sum(x != 0 for x in gaps),
        planning_sd=planning_sd,
        mde80_bootstrap95_pp=mde_interval(gaps, trials) if sd and trials >= 2000 else None,
        approx_mde80=effect if sd else None,
        approx_mde80_pp=effect / POINTS_PER_PP if sd else None,
        simulated_mde80_pp=minimum / POINTS_PER_PP if minimum else None,
        approx_mde80_pct_left=100 * effect / a if a and sd else None,
        expert_mean=expert_mean,
        approx_mde80_expert_pp=100 * effect / expert_mean if sd and expert_mean else None,
        target_pp=target_pp,
        tested_loss=tested,
        trials=trials,
        simulation=simulation,
        checks=checks,
        uniform_sub_two=all(checks.values()),
        planned_fresh_seeds=planned,
    )


def compare_runs(left, right, *, target_pp=1.9, trials=4000):
    """Replay all full runs, pooling disjoint seed batches only under the same protocol."""
    seen = set()
    recipes = PolisRecipes(None)

    def arm(paths):
        scores = defaultdict(list)
        identities = set()
        conditions = set()
        collapsed = 0
        if not paths:
            raise ValueError("empty arm")
        for path in map(Path, paths):
            path = path / "run.json" if path.is_dir() else path
            record = read_json(path)
            recipe = record["recipe"]
            name = recipe["id"]
            if name not in V4 or recipe != dict(recipes.get(name), seeds=recipe["seeds"]):
                raise ValueError("only unmodified Standard or Hell v4 with custom seeds")
            row = read_trial(path, verify=True)
            if row["id"] in seen:
                raise ValueError("duplicate run")
            seen.add(row["id"])
            conditions.add(
                digest(
                    {k: v for k, v in row["conditions"].items() if k not in ("seeds", "revision")}
                )
            )
            identities.add((row["identity"], digest(record["candidate"])))
            for seed, total in row["scores"].items():
                scores[int(seed)].append(total)
            collapsed += len(row["collapses"])
        if len(identities) != 1 or len(conditions) != 1:
            raise ValueError("mixed configurations or protocols within arm")
        info = dict(
            model=row["model"],
            snapshot=row["snapshot"],
            providers=row["providers"],
            quantization=row["quantization"],
            collapsed=collapsed,
            runs=len(paths),
        )
        return scores, conditions, name, info

    a, ca, name, ia = arm(left)
    b, cb, _, ib = arm(right)
    if ca != cb or a.keys() != b.keys() or len({len(v) for v in [*a.values(), *b.values()]}) != 1:
        raise ValueError("expected matched recipes, seeds, protocols and balanced repeats")
    seeds = sorted(a)
    recipe = recipes.get(name)
    expert = fmean(run(recipe, s).ledger.final["total"] for s in seeds)
    pairs = [(fmean(a[s]), fmean(b[s])) for s in seeds]
    result = total_power(pairs, target_pp=target_pp, trials=trials, expert_mean=expert)
    return dict(
        recipe=name,
        arms=[ia, ib],
        repeats=len(a[seeds[0]]),
        replay_verified=True,
        blocks=[dict(seed=s, left=a[s], right=b[s]) for s in seeds],
        **result,
    )


def plan_batches(result, directory):
    """Create new recipe files only. No inference and no changes to bundled recipes."""
    count = result["planned_fresh_seeds"]
    if not count or count > 100000:
        raise ValueError("no usable variance estimate or excessively large plan")
    root = Path(directory)
    recipe = PolisRecipes(None).get(result["recipe"])
    used = {row["seed"] for row in result["blocks"]} | set(recipe["seeds"])
    rng = Random(digest([result["recipe"], sorted(used), "UMX-confirm-v1"]))
    seeds = []
    while len(seeds) < count:
        seed = rng.randrange(10000000, 2**31)
        if seed not in used:
            used.add(seed)
            seeds.append(seed)
    root.mkdir(parents=True, exist_ok=False)
    for i in range(0, count, 8):
        write_json(root / f"batch-{i // 8 + 1:05d}.json", dict(recipe, seeds=seeds[i : i + 8]))
    return dict(
        directory=str(root),
        batches=ceil(count / 8),
        max_decisions=2 * result["repeats"] * count * recipe["ticks"],
    )
