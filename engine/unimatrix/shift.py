"""Secondary signed-rank diagnostic for broad shifts of paired final scores."""

from functools import lru_cache
from itertools import accumulate, groupby
from math import erfc, sqrt
from random import Random

from .resolution import wilson


@lru_cache(maxsize=256)
def tails(weights):
    """CDF of summed positive ranks under independent sign swaps, including ties."""
    counts = [1]
    for w in weights:
        counts.extend([0] * w)
        for i in range(len(counts) - 1, w - 1, -1):
            counts[i] += counts[i - w]
    return tuple(accumulate(counts))


def signed_rank(gaps):
    """Direction and two-sided Wilcoxon probability. Omit only exact zeros."""
    ordered = sorted((abs(x), x > 0) for x in gaps if x)
    if not ordered:
        return 0, 1.0
    ranks = []
    positive = 0
    for _, group in groupby(ordered, key=lambda x: x[0]):
        flags = [flag for _, flag in group]
        weight = 2 * len(ranks) + len(flags) + 1  # twice the midrank
        positive += sum(flags) * weight
        ranks.extend([weight] * len(flags))
    n = len(ranks)
    negative = n * (n + 1) - positive
    if n <= 32:
        p = min(1.0, 2 * tails(tuple(ranks))[min(positive, negative)] / 2**n)
    else:
        p = erfc(abs(positive - negative) / sqrt(2 * sum(w * w for w in ranks)))
    return (positive > negative) - (negative > positive), p


def shift_check(pairs, loss, trials):
    """Power under the same exchanged null as total_power. No change to the mean test."""
    diffs = [round(1000 * (b - a)) for a, b in pairs]
    signed = diffs + [-x for x in diffs]
    n = len(pairs)
    # Millipoints match the final ledger. Use an integer scale for exact ties.
    units = round(1000 * loss)
    quarter = (n + 3) // 4
    rng = Random("UMX-total-block-v1")
    counts = dict(null=0, uniform=0, concentrated=0)
    for _ in range(trials):
        sample = rng.choices(signed, k=n)
        counts["null"] += signed_rank(sample)[1] < 0.05
        direction, p = signed_rank([d + units for d in sample])
        counts["uniform"] += direction > 0 and p < 0.05
        direction, p = signed_rank(
            [d * quarter + (units * n if i < quarter else 0) for i, d in enumerate(sample)]
        )
        counts["concentrated"] += direction > 0 and p < 0.05
    return dict(
        test="paired-signed-rank",
        loss=units / 1000,
        trials=trials,
        **{k: dict(rate=v / trials, mc95=wilson(v, trials)) for k, v in counts.items()},
    )
