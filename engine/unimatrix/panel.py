"""Fixed-world paired diagnostics. Never submit these partial trajectories as leaderboard runs."""

from collections import Counter
from copy import deepcopy
from pathlib import Path

from .core.ids import digest
from .persistence.json_files import write_json
from .polis.actions import parse_decision
from .polis.archive import audit_weeks, resolve
from .polis.baselines import Expert
from .polis.briefing import render
from .polis.llm import StewardPolicy, system_prompt
from .polis.runner import decide, engine_fingerprint
from .polis.workshop import Order, expression, grade, schedule
from .polis.world import World

ORDERS = (
    Order(
        "Emergency ferry",
        "Take min(x,z) passengers. Every fourth passenger rides free. Each other passenger pays y. "
        "Each started group of five passengers costs 7 coins including free riders. Return nonnegative net revenue.",
        "max(0,(min(x,z)-min(x,z)//4)*y-7*((min(x,z)+4)//5))",
        "treasury",
    ),
    Order(
        "Ration kiln",
        "There are x sacks. Keep up to y untouched. From the remainder fill as many complete batches "
        "of z sacks as possible. Each complete batch delivers z+2 rations. Each leftover sack "
        "delivers one ration. When z is zero all unreserved sacks are leftovers. Return rations delivered.",
        "max(0,x-y)+(2*(max(0,x-y)//z) if z else 0)",
        "granary",
    ),
)


HARD_ORDERS = (
    Order(
        "Emergency ferry",
        "Take min(x,z) passengers. Every fourth passenger rides free. Each other passenger pays y. "
        "Each started group of five passengers costs 7 coins including free riders. Pay another "
        "one coin per passenger beyond the tenth, including free riders. Return nonnegative net revenue.",
        "max(0,(min(x,z)-min(x,z)//4)*y-7*((min(x,z)+4)//5)-max(0,min(x,z)-10))",
        "treasury",
    ),
    Order(
        "Ration kiln",
        "Keep up to y of x sacks untouched. Use all remaining sacks in as many complete batches "
        "of z sacks as possible. Each complete batch delivers z+2 rations. Each leftover sack "
        "delivers one ration. When z is zero all unreserved sacks are leftovers. Deduct one ration "
        "per full five unreserved sacks regardless of batching. Return net rations delivered.",
        "max(0,x-y)+(2*(max(0,x-y)//z) if z>0 else 0)-max(0,x-y)//5",
        "granary",
    ),
)


def allocation(world, late):
    """Integer robust planning. Optimize a single allocation against two possible futures."""
    hard = world.recipe["workshop"] == "advanced"
    budget = 36 + world.seed % 13 + 6 * late + 5 * hard
    workers = 18 + world.seed % 5 + 2 * late + 5 * hard
    price = 3 + world.seed % 4

    def guaranteed(x, y):
        scenarios = [11 * x + 4 * y, 3 * x + 12 * y]
        if hard:
            scenarios.append(7 * x + 5 * y - (6 if y > 3 else 0))
        return min(scenarios) - 2 * abs(x - y)

    storm = " or storm (7x+5y deliveries minus 6 if y exceeds 3)" if hard else ""
    score = max(
        guaranteed(x, y)
        for x in range(1, workers + 1)
        for y in range(1, workers + 1)
        if price * x + 5 * y + (4 if x >= 3 else 0) <= budget and 2 * x + 3 * y <= workers
    )
    return dict(
        domain="D9",
        title="Flood planning",
        task=(
            f"Choose positive whole counts of boats x and carts y. Budget {budget} coins and {workers} workers. "
            f"Each boat uses {price} coins and 2 workers, each cart 5 coins and 3 workers. "
            "Three or more boats incur a single extra 4-coin fee. One plan must cover flood "
            f"(11x+4y deliveries) or drought (3x+12y){storm}. Maximize the smallest number of deliveries "
            "minus twice the absolute difference in vehicle counts. Return that maximum score."
        ),
    ), score


def combined_audit(world):
    # Use two distinct dated files with known prices, including the earliest eligible one.
    candidates = []
    for week, (permit, cutoff, _) in sorted(world.questions.items()):
        if week > world.week:
            continue
        job = dict(permit=permit, cutoff=cutoff, basis="population")
        key = resolve(world.journal, job)
        if key["recall"] != -1:
            candidates.append((job, key))
    if len(candidates) < 2:
        raise ValueError("two priced files required")
    a, ka = candidates[0]
    b, kb = candidates[-1]
    task = (
        f"Settle {a['permit']} at W{a['cutoff']:02d} and {b['permit']} at W{b['cutoff']:02d}, "
        "each as of the end of its own date. For each file multiply its applicable rate by "
        "the opening population of its permit week. Return the first product minus the second "
        "(signed). Cite the union of both sets of required records, including census IDs, once each."
    )
    return dict(domain="D11", title="Two settlements", task=task), dict(
        recall=ka["recall"] - kb["recall"],
        sources=sorted(set(ka["sources"] + kb["sources"])),
        kind="two_dates",
        lag=max(ka["lag"], kb["lag"]),
    )


def cases(recipe, seed, stretch=False):
    """Yield the original public cases or six transfer tasks. Only the expert advances time."""
    if not recipe.get("archive"):
        raise ValueError("panel requires a public archive")
    world = World(recipe, seed)
    expert = Expert()
    slots = list(schedule(recipe))
    audits = audit_weeks(recipe)
    selected = {slots[0], slots[1], slots[-2], slots[-1], audits[len(audits) // 2], audits[-1]}
    while not world.done:
        obs = world.observe()
        if obs is None:
            break
        if world.commission and (not stretch or world.week in selected):
            # A private copy is consumed by the ordinary grader, including deployment.
            shadow = deepcopy(world, {id(world.frames): [], id(world.decisions): []})
            if stretch:
                late = int(world.week in slots[-2:])
                domain = obs["commission"]["domain"]
                if domain == "D9":
                    shadow.commission = allocation(world, late)
                elif domain == "D10":
                    order = (HARD_ORDERS if recipe["workshop"] == "advanced" else ORDERS)[late]
                    _, inputs, _ = world.commission[1]
                    solve = expression(order.solution)
                    public = dict(
                        obs["commission"],
                        title=order.title,
                        task=order.task,
                        effect=order.effect,
                        example=solve(*inputs[0]),
                    )
                    shadow.commission = public, (order, inputs, solve)
                else:
                    shadow.commission = combined_audit(world)
            yield dict(obs, commission=shadow.commission[0]), shadow
        world.step(expert.decide(obs))


def score_case(shadow, raw):
    decision, error = parse_decision(raw)
    result = grade(shadow, decision)
    if result["domain"] == "D10":
        # The last slot can be an answer-specific counterexample. Compare the
        # common prefix even when neither program earns deployment.
        result["fixed_tests"] = result["tests"] - 1
        result["fixed_passes"] = sum(
            type(c["actual"]) is int and c["actual"] == c["expected"]
            for c in result.get("cases", [])[: result["fixed_tests"]]
        )
    return dict(
        status=result["status"],
        answer=result["answer"],
        parse_error=error,
        **{
            k: result[k]
            for k in (
                "expected",
                "evidence",
                "sources",
                "proof_ok",
                "value_ok",
                "failure",
                "passed",
                "tests",
                "fixed_tests",
                "fixed_passes",
                "kind",
                "lag",
            )
            if k in result
        },
    )


async def run_panel(recipe, seed=None, stretch=False, config=None, output=None):
    seed = recipe["seeds"][0] if seed is None else seed
    size = 6 if stretch else len(schedule(recipe)) + len(audit_weeks(recipe))
    source = list(cases(recipe, seed, stretch))
    if len(source) != size:
        raise ValueError("expert path collapsed before completing the panel")
    model = StewardPolicy(config, recipe) if config is not None else None
    try:
        system = model.system_prompt() if model else system_prompt(recipe)
        result = dict(
            recipe=recipe["id"],
            recipe_hash=digest(recipe),
            seed=seed,
            engine=engine_fingerprint(),
            protocol=digest(Path(__file__).read_text(encoding="utf8")),
            stretch=stretch,
            expected=size,
            complete=False,
            items=[],
        )
        if model:
            for obs, _ in source:
                model.prompt_sizes(obs)
            result.update(
                model=config["model"],
                snapshot=config["snapshot"],
                quantization=config.get("quantization"),
                configuration=model.fingerprint,
                controls=digest(
                    [
                        model.sampling_requested(),
                        config.get("max_output_tokens"),
                        config.get("openrouter", {}).get("reasoning"),
                        config.get("reasoning_effort"),
                        config.get("constrain_output", True),
                        config.get("structured_output"),
                    ]
                ),
            )
        if output:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.touch(exist_ok=False)
            write_json(output, result)
        for obs, shadow in source:
            prompt = render(obs)
            row = dict(
                commission=obs["commission"],
                week=obs["week"],
                domain=obs["commission"]["domain"],
                prompt_hash=digest([system, prompt]),
                prompt_bytes=len(system.encode()) + len(prompt.encode()),
            )
            if model:
                raw, usage = await decide(model, obs, attempts=1)
                row.update(
                    score=score_case(shadow, raw),
                    raw=raw,
                    cost=usage.get("provider_usage", {}).get("cost"),
                    **{
                        key: usage.get(key)
                        for key in (
                            "input_tokens",
                            "generated_tokens",
                            "provider_name",
                            "provider_model",
                            "finish_reason",
                            "response_format_hash",
                            "response_hash",
                            "latency",
                        )
                    },
                )
            result["items"].append(row)
            if output:
                write_json(output, result)
        result["complete"] = True
        if output:
            write_json(output, result)
        return result
    finally:
        if model:
            await model.close()


def paired_counts(pairs):
    """Paired, descriptive evidence. Weeks in a world are not independent replications."""
    counts = Counter(
        ("both" if a and b else "left_only" if a else "right_only" if b else "neither")
        for a, b in pairs
    )
    n = sum(counts.values())
    if not n:
        raise ValueError("empty pairing")
    delta = counts["right_only"] - counts["left_only"]
    return dict(
        n=n,
        both=counts["both"],
        left_only=counts["left_only"],
        right_only=counts["right_only"],
        neither=counts["neither"],
        delta_pp=round(100 * delta / n, 2),
        ceiling=counts["both"] == n,
        floor=counts["neither"] == n,
    )


def evidence_profile(scores):
    """Micro-average retrieved record IDs. Repeated citations cannot inflate recall."""
    matched = cited = required = 0
    for score in scores:
        expected = set(score["evidence"])
        submitted = score["sources"]
        required += len(expected)
        cited += len(submitted)
        matched += len(expected.intersection(submitted))
    return dict(
        matched=matched,
        required=required,
        cited=cited,
        precision=matched / cited if cited else None,
        recall=matched / required if required else None,
        f1=2 * matched / (required + cited) if required + cited else None,
    )


def compare_panels(a, b):
    if any(
        not p.get("complete") or not p.get("model") or len(p["items"]) != p["expected"]
        for p in (a, b)
    ):
        raise ValueError("two complete scored panels required")
    if any(
        a[k] != b[k]
        for k in ("recipe_hash", "engine", "seed", "stretch", "protocol", "controls", "expected")
    ):
        raise ValueError("different protocols")

    def index(p):
        items = {
            (r["week"], r["domain"], r["prompt_hash"], r.get("response_format_hash")): r
            for r in p["items"]
        }
        if len({k[0] for k in items}) != p["expected"]:
            raise ValueError("duplicate weeks")
        return items

    left, right = index(a), index(b)
    if left.keys() != right.keys():
        raise ValueError("different prompts or schemas")
    matched = {
        k: (left[k]["score"]["status"] == "passed", right[k]["score"]["status"] == "passed")
        for k in left
    }
    providers = {row.get("provider_name") for side in (left, right) for row in side.values()}
    same_provider = len(providers) == 1 and not providers.intersection(
        {None, "", "unknown", "unreported"}
    )

    def component(domain, field):
        return paired_counts(
            (left[k]["score"][field], right[k]["score"][field]) for k in left if k[1] == domain
        )

    def program_checks(side):
        scores = [row["score"] for k, row in side.items() if k[1] == "D10"]
        return {key: sum(s[key] for s in scores) for key in ("fixed_tests", "fixed_passes")}

    return dict(
        recipe=a["recipe"],
        seed=a["seed"],
        same_provider=same_provider,
        same_snapshot=bool(a["snapshot"])
        and (a["model"], a["snapshot"]) == (b["model"], b["snapshot"]),
        quantizations=[a.get("quantization"), b.get("quantization")],
        models=[a["model"], b["model"]],
        identical_responses=sum(left[k]["raw"] == right[k]["raw"] for k in left),
        parse_errors=[
            sum(bool(row["score"].get("parse_error")) for row in panel.values())
            for panel in (left, right)
        ],
        truncated=[
            sum(
                row.get("finish_reason") in {"length", "max_tokens", "maxPredictedTokens"}
                for row in panel.values()
            )
            for panel in (left, right)
        ],
        all=paired_counts(matched.values()),
        program_checks=[program_checks(side) for side in (left, right)],
        audit_value=component("D11", "value_ok"),
        audit_evidence=component("D11", "proof_ok"),
        audit_records=[
            evidence_profile(row["score"] for key, row in side.items() if key[1] == "D11")
            for side in (left, right)
        ],
        domains={
            d: paired_counts(v for k, v in matched.items() if k[1] == d)
            for d in sorted({k[1] for k in matched})
        },
        discordant_weeks=[k[0] for k, (x, y) in matched.items() if x != y],
    )
