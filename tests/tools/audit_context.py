"""Offline retrieval ablations. The text reader does not import the engine's resolver."""

import json
import re
from collections import Counter, defaultdict

from unimatrix.core.ids import digest
from unimatrix.polis.baselines import Expert
from unimatrix.polis.briefing import render
from unimatrix.polis.llm import system_prompt
from unimatrix.polis.recipe import PolisRecipes
from unimatrix.polis.world import World


def read_public_text(prompt, *, recent=None, ignore_cutoff=False):
    """Independent forward pass over text. No structured pages, hidden key or engine solver."""
    permit, date = re.search(r"Settle (P\d+) as of the end of W(\d+)", prompt).groups()
    week_now = int(re.search(r"WEEK (\d+) of ", prompt).group(1))
    earliest = week_now - recent + 1 if recent else 1
    census = {}
    files = {}
    net = defaultdict(int)
    receipts = defaultdict(list)
    for line in prompt.split("END ARCHIVE")[0].splitlines():
        if match := re.match(r"W(\d+) .* population (\d+), coins \d+, food (\d+)", line):
            week, pop, food = match.groups()
            census[week] = int(pop), int(food)
        if not re.match(r"R\d+\.", line):
            continue
        record, kind, key, value = line.split()
        if int(record[1:3]) < earliest or (not ignore_cutoff and record[1:3] > date):
            continue
        if kind in {"delivery", "return"}:
            net[key] += int(value) * (1 if kind == "delivery" else -1)
            receipts[key].append(record)
        else:
            files[key] = (record, value)
    if permit not in files:
        return None, []
    issue, lot = files[permit]
    proof = [issue]
    if lot.startswith("B"):
        broker, lot = files[lot]
        proof.append(broker)
    if lot not in files:
        return -1, sorted(proof)
    rate, price = files[lot]
    proof.append(rate)
    task = prompt.split("Council audit · ")[-1]
    units = 1
    if "all deliveries" in task:
        units = net[lot]
        proof += receipts[lot]
    if "opening population" in task or "opening census" in task:
        proof.append("W" + issue[1:3])
        pop, food = census[issue[1:3]]
        units = pop if "opening population" in task else max(0, 10 * pop - food)
    return int(price) * units, sorted(proof)


def audit(name, seeds):
    recipe = PolisRecipes().get(name)
    system = system_prompt(recipe)
    counts, kinds, lags = Counter(), Counter(), Counter()
    paths = []
    for seed in seeds:
        world, expert = World(recipe, seed), Expert()
        sizes = []
        while not world.done:
            obs = world.observe()
            if obs is None:
                break
            prompt = render(obs)
            sizes.append(len(system.encode()) + len(prompt.encode()))
            answer = expert.decide(obs)
            world.step(answer)
            job = world.frames[-1].get("commission", {})
            if job.get("domain") != "D11":
                continue
            expected = (job["expected"], job["evidence"])
            counts["offered"] += 1
            kinds[job["kind"]] += 1
            lag = job["lag"]
            lags["0-7" if lag < 8 else "8-19" if lag < 20 else "20+"] += 1
            for key, options in [
                ("complete", {}),
                ("recent_8", {"recent": 8}),
                ("ignore_cutoff", {"ignore_cutoff": True}),
            ]:
                result = read_public_text(prompt, **options)
                counts[key] += int(result == expected)
                if key == "complete" and result != expected:
                    raise ValueError(f"{name}, seed {seed}, week {obs['week']}: inconsistent key")
        paths.append(
            dict(
                seed=seed,
                first_bytes=sizes[0],
                last_bytes=sizes[-1],
                peak_bytes=max(sizes),
                cumulative_bytes=sum(sizes),
                decisions=len(sizes),
                collapsed=bool(world.collapsed),
            )
        )
    return dict(recipe_hash=digest(recipe), counts=counts, kinds=kinds, lags=lags, paths=paths)


if __name__ == "__main__":
    print(
        json.dumps(
            {
                name: {"public": audit(name, [31, 32, 33]), "validation": audit(name, range(6, 11))}
                for name in ("standard-v4", "hell-v4")
            },
            indent=2,
        )
    )
