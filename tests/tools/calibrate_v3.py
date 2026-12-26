"""Reproduce the workshop reference audit as JSON, without model or network access."""

import json
from statistics import mean, stdev

from unimatrix.core.ids import digest
from unimatrix.polis.recipe import PolisRecipes
from unimatrix.polis.simulate import calibrate, suggested_rates


def audit(name):
    recipe = PolisRecipes().get(name)
    training = list(range(1, 6))
    validation = list(range(6, 11))
    rates = suggested_rates(calibrate(recipe, training, ["expert"]), recipe)
    rows = calibrate(recipe, validation)
    references = {}
    for policy in dict.fromkeys(row["policy"] for row in rows):
        results = [r for r in rows if r["policy"] == policy]
        scores = [r["total"] for r in results]
        references[policy] = dict(
            mean=round(mean(scores), 2),
            sd=round(stdev(scores), 2),
            collapses=sum(bool(r["collapsed"]) for r in results),
            scores=scores,
            domains={d: round(mean(r["domains"][d] for r in results), 2) for d in rates},
        )
    return dict(
        recipe_hash=digest(recipe), calibration=training, validation=validation,
        suggested=rates, rates_match=rates == recipe["scoring"]["rates"], references=references,
    )


if __name__ == "__main__":
    print(json.dumps({key: audit(key) for key in ("standard-v4", "hell-v4", "standard-v3.1", "hell-v3.1", "standard-v3", "hell-v3")}, indent=2))
