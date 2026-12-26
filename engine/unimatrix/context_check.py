"""Measure archive interference on a frozen expert path without affecting a run."""

from .core.ids import digest
from .persistence.json_files import write_json
from .polis.actions import parse_decision
from .polis.archive import audit_weeks, resolve, score_audit
from .polis.archive import render as archive_text
from .polis.baselines import make
from .polis.briefing import render
from .polis.llm import StewardPolicy, system_prompt
from .polis.runner import decide, engine_fingerprint
from .polis.world import World


def focus(pages, job):
    """Keep census rows and the entire file, including obsolete and post-cutoff entries."""
    keys = {job["permit"]}
    for kind in ("permit", "broker"):
        keys.update(
            e["value"]
            for page in pages
            for e in page["postings"]
            if e["kind"] == kind and e["key"] in keys
        )
    return [
        dict(
            page,
            summary=page["summary"].splitlines()[0],
            postings=[e for e in page["postings"] if e["key"] in keys],
        )
        for page in pages
    ]


def pairs(recipe, seed, weeks):
    schedule = audit_weeks(recipe)
    if not schedule:
        raise ValueError("context-check requires a recipe with a public archive")
    if weeks is None:
        weeks = [schedule[0], schedule[len(schedule) // 2], schedule[-1]]
    if not weeks or len(set(weeks)) != len(weeks) or not set(weeks) <= set(schedule):
        raise ValueError(f"choose distinct audit weeks from {schedule}")
    world = World(recipe, seed)
    expert = make("expert", world, seed)
    cases = []
    while not world.done and len(cases) < len(weeks):
        obs = world.observe()
        if obs is None:
            break
        if world.week in weeks:
            job, key = world.commission
            filtered = focus(obs["archive"], job)
            if resolve(filtered, job) != key:
                raise ValueError("focused archive changed the audit")
            variants = [("full", obs), ("focused", dict(obs, archive=filtered))]
            if (seed + schedule.index(world.week)) % 2:
                variants.reverse()
            cases.append((job, key, variants))
        world.step(expert.decide(obs))
    if len(cases) < len(weeks):
        raise ValueError("reference trajectory ended before the requested audit")
    return cases


async def check(recipe, seed=None, weeks=None, config=None, output=None):
    seed = recipe["seeds"][0] if seed is None else seed
    cases = pairs(recipe, seed, weeks)
    model = StewardPolicy(config, recipe) if config is not None else None
    result = dict(
        recipe=recipe["id"],
        recipe_hash=digest(recipe),
        engine=engine_fingerprint(),
        seed=seed,
        model=config["model"] if model else None,
        complete=False,
        pairs=[],
    )
    try:
        system = model.system_prompt() if model else system_prompt(recipe)
        if model:
            result.update(snapshot=config["snapshot"], configuration_hash=model.fingerprint)
            for _, _, variants in cases:
                for _, obs in variants:
                    model.prompt_sizes(obs)
        if output is not None:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.touch(exist_ok=False)
            write_json(output, result)
        for job, key, variants in cases:
            pair = dict(
                week=variants[0][1]["week"],
                task=job["task"],
                lag=key["lag"],
                kind=key["kind"],
                variants=[],
            )
            result["pairs"].append(pair)
            for name, obs in variants:
                prompt = render(obs)
                row = dict(
                    condition=name,
                    prompt_hash=digest([system, prompt]),
                    prompt_bytes=len(system.encode()) + len(prompt.encode()),
                    archive_bytes=len(archive_text(obs["archive"]).encode()),
                )
                if model:
                    raw, usage = await decide(model, obs, attempts=1)
                    answer, error = parse_decision(raw)
                    row.update(
                        score=score_audit(job, key, answer),
                        parse_error=error,
                        cost_usd=usage.get("provider_usage", {}).get("cost"),
                        **{
                            k: usage.get(k)
                            for k in (
                                "input_tokens",
                                "generated_tokens",
                                "finish_reason",
                                "latency",
                                "provider_name",
                            )
                        },
                    )
                pair["variants"].append(row)
                if output is not None:
                    write_json(output, result)
        result["complete"] = True
        if output is not None:
            write_json(output, result)
        return result
    finally:
        if model:
            await model.close()
