"""Check accepted D10 expressions over x,y,z in 0..30, offline and without rescoring."""

import argparse
import json
from functools import lru_cache
from itertools import product
from pathlib import Path

from unimatrix.polis.workshop import expression, orders


@lru_cache(maxsize=1024)
def counterexample(reference, answer):
    """Return a witness for an incorrect program, or None after all 31³ cases."""
    expected, actual = expression(reference), expression(answer)
    for xyz in product(range(31), repeat=3):
        target = expected(*xyz)
        try:
            result = actual(*xyz)
        except (ArithmeticError, ValueError) as error:
            result = type(error).__name__
        if type(result) is not int or result != target:
            return dict(inputs=list(xyz), expected=target, actual=result)
    return None


def audit(folder):
    run = json.loads((folder / "run.json").read_bytes())
    profile = run["recipe"].get("workshop")
    if not profile or run["status"] != "completed":
        return None
    by_title = {order.title: order for order in orders(profile)}
    checked, failures = 0, []
    for seed in run["seeds"]:
        report = json.loads((folder / f"seed-{seed}" / "report.json").read_bytes())
        for frame in report["frames"]:
            job = frame.get("commission") or {}
            if job.get("domain") != "D10" or job.get("status") != "passed":
                continue
            order = by_title[job["title"]]
            if order.task != job["task"]:
                raise ValueError(f"{run['id']} · {job['title']} specification changed")
            checked += 1
            witness = counterexample(order.solution, job["answer"])
            if witness is not None:
                failures.append(dict(seed=int(seed), week=frame["week"], title=job["title"],
                                     points=job["points"], impact=job["impact"], **witness))
    return dict(run=run["id"], model=run["model"], recipe=run["recipe_id"],
                checked=checked, counterexamples=failures)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="A run or a tree of society run folders")
    root = parser.parse_args().directory
    results = [row for p in sorted(root.rglob("run.json")) if (row := audit(p.parent))]
    if not results:
        parser.error("No completed workshop runs in this directory")
    print(json.dumps(dict(checked=sum(r["checked"] for r in results),
                          failures=sum(len(r["counterexamples"]) for r in results),
                          runs=results), indent=2))
