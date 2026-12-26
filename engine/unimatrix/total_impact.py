"""One randomized intervention per seed, measured on the final ledger. Diagnostic only."""

from statistics import fmean

from .core.ids import digest
from .persistence.json_files import write_json
from .polis.actions import parse_decision
from .polis.baselines import Expert
from .polis.llm import StewardPolicy
from .polis.recipe import PolisRecipes
from .polis.runner import decide, engine_fingerprint
from .polis.simulate import run
from .polis.world import World
from .total_resolution import V4, total_power


def opening(recipe, seed):
    week = 1 + int(digest([recipe["id"], seed]), 16) % recipe["ticks"]
    world = World(recipe, seed)
    policy = Expert()
    obs = None
    while not world.done:
        obs = world.observe()
        if obs is None or world.week == week:
            break
        world.step(policy.decide(obs))
        obs = None
    return world, policy, obs, week


def finish(world, policy, obs, raw):
    if obs is not None:
        decision, error = parse_decision(raw)
        world.step(decision, raw, error)
    while not world.done:
        current = world.observe()
        if current is None:
            break
        world.step(policy.decide(current))
    return world.ledger.final


def header(recipe, seeds):
    if (
        recipe not in V4
        or not seeds
        or len(set(seeds)) != len(seeds)
        or not all(type(s) is int and 0 <= s < 2**31 for s in seeds)
    ):
        raise ValueError("choose a v4 recipe and distinct valid seeds")
    return dict(protocol="single-week-v1", recipe=recipe, seeds=seeds, engine=engine_fingerprint())


async def collect(name, seeds, config=None, output=None):
    data = header(name, seeds)
    recipe = PolisRecipes(None).get(name)
    if config is None:
        return dict(**data, max_decisions=len(seeds))
    if output is None:
        raise ValueError("supply a new output file for the measured arm")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.touch(exist_ok=False)
    model = StewardPolicy(config, recipe)
    data.update(
        model=config["model"],
        snapshot=config.get("snapshot"),
        quantization=config.get("quantization"),
        configuration=digest(config),
        rows=[],
        complete=False,
    )
    try:
        for seed in seeds:
            world, policy, obs, week = opening(recipe, seed)
            raw, usage = await decide(model, obs) if obs is not None else (None, {})
            score = finish(world, policy, obs, raw)
            data["rows"].append(
                dict(
                    seed=seed,
                    week=week,
                    observation=digest(obs),
                    raw=raw,
                    provider=usage.get("provider_name"),
                    total=score["total"],
                )
            )
            write_json(output, data)
        data["complete"] = True
        write_json(output, data)
    finally:
        await model.close()
    return data


def compare(left, right, *, target_pp=1.9, trials=4000):
    name, seeds = left["recipe"], left["seeds"]
    expected = header(name, seeds)
    recipe = PolisRecipes(None).get(name)
    arms = []
    for arm in (left, right):
        if (
            not arm.get("complete")
            or any(arm[k] != v for k, v in expected.items())
            or len(arm["rows"]) != len(seeds)
        ):
            raise ValueError("mismatched or incomplete impact study")
        totals = []
        providers = set()
        collapsed = 0
        reached = 0
        for seed, row in zip(seeds, arm["rows"], strict=True):
            world, policy, obs, week = opening(recipe, seed)
            if (
                (row["seed"], row["week"], row["observation"]) != (seed, week, digest(obs))
                or (obs is None and row["raw"] is not None)
                or (obs is not None and not isinstance(row["raw"], str))
            ):
                raise ValueError("invalid intervention")
            if obs is not None:
                reached += 1
                providers.add(row["provider"] or "unreported")
            score = finish(world, policy, obs, row["raw"])
            if score["total"] != row["total"]:
                raise ValueError("intervention replay mismatch")
            collapsed += bool(score["collapsed"])
            totals.append(score["total"])
        arms.append(
            dict(
                model=arm["model"],
                snapshot=arm["snapshot"],
                quantization=arm["quantization"],
                providers=sorted(providers),
                reached=reached,
                collapsed=collapsed,
                totals=totals,
            )
        )
    expert = fmean(run(recipe, s).ledger.final["total"] for s in seeds)
    power = total_power(
        list(zip(*(a["totals"] for a in arms))),
        target_pp=target_pp,
        trials=trials,
        expert_mean=expert,
    )
    return dict(
        protocol=expected["protocol"],
        recipe=name,
        arms=arms,
        seed_ids=seeds,
        replay_verified=True,
        **power,
    )
