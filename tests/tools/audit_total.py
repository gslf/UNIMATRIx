"""Reproduce the v4 end-to-end positive control without a model or network."""

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from random import Random
from statistics import fmean

from unimatrix.polis.baselines import Expert
from unimatrix.polis.recipe import PolisRecipes
from unimatrix.polis.simulate import run
from unimatrix.total_resolution import total_power

# Chosen on a separate pilot. An omission is a missing decision, not a score deduction.
RATES = {"standard-v4": 0.025, "hell-v4": 0.01}


class Intermittent:
    def __init__(self, seed, rate):
        self.policy = Expert()
        self.rng = Random(f"UMX-miss-random-1/{seed}")
        self.rate = rate
        self.skipped = 0

    def decide(self, observation):
        if self.rng.random() < self.rate:
            self.skipped += 1
            return {}
        return self.policy.decide(observation)


@lru_cache
def recipe(name):
    return PolisRecipes().get(name)


def play(case):
    name, seed = case
    impaired = Intermittent(seed, RATES[name])
    a, b = [run(recipe(name), seed, p).ledger.final for p in (Expert(), impaired)]
    return dict(
        seed=seed,
        totals=[a["total"], b["total"]],
        skipped=impaired.skipped,
        collapsed=[bool(a["collapsed"]), bool(b["collapsed"])],
    )


def audit(workers, count):
    results = {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for name, rate in RATES.items():
            blocks = list(pool.map(play, ((name, s) for s in range(6400000, 6400000 + count))))
            pairs = [row["totals"] for row in blocks]
            stats = total_power(pairs, expert_mean=fmean(a for a, _ in pairs))
            results[name] = dict(omission_probability=rate, blocks=blocks, **stats)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--count", type=int, default=512)
    args = parser.parse_args()
    print(json.dumps(audit(args.workers, args.count), indent=2))
