"""Paired, independent weekly model calls with common sampling inputs."""

import asyncio
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from random import Random
from statistics import fmean

from .core.ids import digest
from .local_grammar import grammar
from .models.config import validate_model
from .models.transport import SAMPLING_FIELDS
from .paired_sampling import turn_seed
from .persistence.json_files import read_json, write_json
from .persistence.lease import episode_lease
from .polis.actions import parse_decision
from .polis.briefing import render
from .polis.llm import StewardPolicy, system_prompt
from .polis.recipe import PolisRecipes
from .polis.report import build_report
from .polis.runner import engine_fingerprint, read_log, replay_seed, run_seed
from .polis.simulate import run
from .shift import shift_check
from .total_resolution import V4, total_power


def schedule(name, seeds, master):
    if (
        name not in V4
        or len(seeds) < 2
        or len(set(seeds)) != len(seeds)
        or any(type(s) is not int or not 0 <= s < 2**31 for s in [master, *seeds])
    ):
        raise ValueError("use a bundled v4 recipe, distinct world seeds and a 31-bit master")
    recipe = PolisRecipes().get(name)
    return dict(
        format="paired-turn-v1",
        recipe=name,
        revision=digest(recipe),
        engine=engine_fingerprint(),
        seeds=seeds,
        master=master,
        max_decisions=2 * recipe["ticks"] * len(seeds),
    )


def arm_config(cfg):
    validate_model(cfg)
    if "context_tokens" in cfg:
        raise ValueError("per-turn seeds require a per-request HTTP endpoint")
    fixed = dict(cfg)
    fixed.pop("seed", None)
    conditions = {
        k: fixed.get(k)
        for k in (
            *SAMPLING_FIELDS,
            "temperature",
            "system_prompt",
            "max_output_tokens",
            "structured_output",
            "constrain_output",
            "reasoning_effort",
        )
    }
    conditions["reasoning"] = cfg.get("openrouter", {}).get("reasoning")
    return dict(
        configuration=digest(fixed),
        conditions=digest(conditions),
        model=cfg["model"],
        snapshot=cfg.get("snapshot"),
        quantization=cfg.get("quantization"),
    )


class PairedSteward(StewardPolicy):
    """One instance per arm and world. Only the integer seed is shared."""

    def __init__(self, config, recipe, master, *, client=None):
        super().__init__(config, recipe, client=client)
        self.master = master

    async def decide(self, observation):
        self.config["seed"] = turn_seed(
            self.master, self.recipe["id"], self.recipe["seeds"][0], observation["week"]
        )
        return await super().decide(observation)


@contextmanager
def study_workspace(root, plan):
    """Lock a new study or resume its exact protocol before any inference."""
    kind = "local " if plan["arms"][0].get("local") else ""
    root.mkdir(exist_ok=True, parents=True)
    with episode_lease(root / "study.lock"):
        manifest = root / "plan.json"
        if manifest.exists():
            if read_json(manifest) != plan:
                raise ValueError(f"changed {kind}study plan")
        elif any(f.name != "study.lock" for f in root.iterdir()):
            raise ValueError("use a new study directory")
        else:
            write_json(manifest, plan)
        yield


async def collect(name, seeds, master, configs, folder, parallelism=1):
    """Run both arms in alternating order and checkpoint every raw response."""
    plan = schedule(name, seeds, master)
    if len(configs) != 2 or not 1 <= parallelism <= 8:
        raise ValueError("two model configurations and 1 to 8 simultaneous villages required")
    plan["arms"] = [arm_config(c) for c in configs]
    if plan["arms"][0]["conditions"] != plan["arms"][1]["conditions"]:
        raise ValueError("use matching sampling, prompts and output controls")
    root = Path(folder)
    recipe = PolisRecipes().get(name)
    gate = asyncio.Semaphore(parallelism)

    async def play(index, seed):
        async with gate:
            for i in (0, 1) if index % 2 == 0 else (1, 0):
                dest = root / "AB"[i] / str(seed)
                if (dest / "report.json").is_file():
                    continue
                r = dict(recipe, seeds=[seed])
                model = PairedSteward(configs[i], r, master)
                try:
                    await run_seed(r, seed, model, dest)
                finally:
                    await model.close()

    with study_workspace(root, plan):
        async with asyncio.TaskGroup() as group:
            for i, s in enumerate(seeds):
                group.create_task(play(i, s))
    return dict(**plan, complete=True)


def replay_matches(rebuilt, recorded):
    """Python 3.14 shortened ZeroDivisionError text for integer floor division."""
    if rebuilt == recorded:
        return True

    def normalized(report):
        frames = []
        for frame in report.get("frames", []):
            job = frame.get("commission")
            if job and job.get("cases"):
                cases = [
                    dict(case, actual="division by zero")
                    if case.get("actual") == "integer division or modulo by zero"
                    else case
                    for case in job["cases"]
                ]
                frame = dict(frame, commission=dict(job, cases=cases))
            frames.append(frame)
        return dict(report, frames=frames)

    return normalized(rebuilt) == normalized(recorded)


def check_local_response(row, recipe, arm=None):
    """Verify local input and output contracts, including the full archive and cached prefix."""
    usage = row["usage"]
    obs = row["observation"]
    text = render(obs)
    rules = digest(grammar(obs, recipe))
    timing = usage["timings"]
    sampling = usage["sampling_requested"]
    local = arm.get("local") if arm else None
    if (
        usage["output_adapter"] != "gbnf-v1"
        or usage["response_format"] != "gbnf"
        or usage["grammar_hash"] != rules
        or usage["response_format_hash"] != rules
        or usage["system_prompt"] != system_prompt(recipe)
        or usage["prompt_hash"] != digest(text)
        or usage["provider_response"] != row["raw"]
        or not usage.get("provider_request_id")
        or usage["input_tokens"] != timing["cache_n"] + timing["prompt_n"]
        or usage["generated_tokens"] != timing["predicted_n"]
        or sampling.get("temperature") != 0
        or set(sampling) != {"temperature", "seed"}
        or (arm and usage["provider_model"] != arm["model"])
        or (local and not 0 <= usage["slot"] < local["slots"])
        or (local and usage["generated_tokens"] > local["max_tokens"])
        or (local and usage["input_tokens"] + usage["generated_tokens"] > local["context"])
    ):
        raise ValueError("inconsistent local inference record")


def verify_world(folder, recipe, master, seed, requests, arm=None):
    """Check completeness, exact replay, sampling inputs and duplicate provider receipts."""
    report = read_json(folder / "report.json")
    r = dict(recipe, seeds=[seed])
    world = replay_seed(r, seed, folder)
    rebuilt = dict(build_report(world, report["meta"]), frames=world.frames)
    if not world.done or not replay_matches(rebuilt, report):
        raise ValueError("incomplete or inconsistent autonomous replay")
    logs = read_log(folder / "decisions.jsonl")
    if len(logs) != len(world.decisions) or not logs:
        raise ValueError("missing weekly responses")
    usage = Counter()
    prompts = set()
    providers = set()
    local_calls = []
    for row in logs:
        u = row["usage"]
        if (arm and arm.get("local")) or u.get("response_format") == "gbnf":
            check_local_response(row, recipe, arm)
            local_calls.append(u)
        expected = turn_seed(master, recipe["id"], seed, row["week"])
        if (
            u["sampling_requested"].get("seed") != expected
            or u.get("purpose") != "decision"
            or digest(row["observation"]) != row["observation_hash"]
            or parse_decision(row["raw"])[1] != row.get("parse_error")
        ):
            raise ValueError("inconsistent decision or sampling stream")
        if ident := u.get("provider_request_id"):
            if ident in requests:
                raise ValueError("duplicate inference receipt")
            requests.add(ident)
            usage["receipts"] += 1
        providers.add(
            (u.get("provider_name") or "unreported", u.get("provider_model") or "unreported")
        )
        controls = dict(u["sampling_requested"])
        del controls["seed"]
        prompts.add(digest([u.get("system_prompt"), controls, u.get("response_format")]))
        usage.update(
            calls=1,
            parse_errors=int(bool(row["parse_error"])),
            truncated=int(u.get("finish_reason") in ("length", "max_tokens", "maxPredictedTokens")),
        )
    score = world.ledger.final
    details = {}
    if local_calls:
        details["local"] = dict(
            adapter="gbnf-v1",
            input_tokens=sum(u["input_tokens"] for u in local_calls),
            peak_input_tokens=max(u["input_tokens"] for u in local_calls),
            generated_tokens=sum(u["generated_tokens"] for u in local_calls),
            cached_tokens=sum(u["timings"]["cache_n"] for u in local_calls),
            actions_submitted=report["action_audit"]["submitted"],
            actions_rejected=report["action_audit"]["rejected"],
            workshop=report["workshop"],
        )
    row = dict(
        total=score["total"],
        collapsed=bool(score["collapsed"]),
        penalty=score["penalty"],
        survived=score["survived_weeks"],
        domains={k: v["points"] for k, v in score["domains"].items()},
        actions_done=report["action_audit"]["done"],
        **details,
        **usage,
    )
    return row, providers, prompts


def analyze(folder, *, trials=4000):
    root = Path(folder)
    plan = read_json(root / "plan.json")
    name, seeds, master = plan["recipe"], plan["seeds"], plan["master"]
    arms = plan["arms"]
    if (
        len(arms) != 2
        or arms[0]["conditions"] != arms[1]["conditions"]
        or arms[0].get("local") != arms[1].get("local")
        or plan != dict(schedule(name, seeds, master), arms=arms)
    ):
        raise ValueError("unmatched or changed study plan")
    recipe = PolisRecipes().get(name)
    blocks = []
    receipts = set()
    protocols = set()
    routes = [set(), set()]
    for s in seeds:
        scores = []
        for i, side in enumerate("AB"):
            row, providers, prompts = verify_world(
                root / side / str(s), recipe, master, s, receipts, arms[i]
            )
            routes[i].update(providers)
            protocols.update(prompts)
            scores.append(row)
        blocks.append(dict(seed=s, scores=scores))
    if len(protocols) != 1 or any(len(route) != 1 for route in routes):
        raise ValueError("mixed prompts, sampling controls or endpoints")
    expert = fmean(run(recipe, s).ledger.final["total"] for s in seeds)
    pairs = [tuple(a["total"] for a in b["scores"]) for b in blocks]
    power = total_power(pairs, expert_mean=expert, trials=trials)
    # Report survival separately. Precision at the collapse floor cannot establish
    # sensitivity to choices late in a successful game.
    coverage = []
    for i in range(2):
        scores = [b["scores"][i] for b in blocks]
        coverage.append(
            dict(
                completed_horizon=sum(not s["collapsed"] for s in scores),
                collapses=sum(s["collapsed"] for s in scores),
                mean_weeks_survived=fmean(s["survived"] for s in scores),
                **{
                    key: sum(s.get(key, 0) for s in scores)
                    for key in ("calls", "receipts", "parse_errors", "truncated", "actions_done")
                },
            )
        )
        if "local" in scores[0]:
            runs = [s["local"] for s in scores]
            coverage[-1]["local"] = dict(
                adapter="gbnf-v1",
                peak_input_tokens=max(r["peak_input_tokens"] for r in runs),
                workshop={
                    domain: {
                        field: sum(r["workshop"][domain][field] for r in runs) for field in metrics
                    }
                    for domain, metrics in runs[0]["workshop"].items()
                },
                **{
                    key: sum(r[key] for r in runs)
                    for key in (
                        "input_tokens",
                        "generated_tokens",
                        "cached_tokens",
                        "actions_submitted",
                        "actions_rejected",
                    )
                },
            )
    return dict(
        coverage=coverage,
        plan=plan,
        blocks=blocks,
        replay_verified=True,
        routes=[list(next(iter(route))) for route in routes],
        distinct_receipts=len(receipts),
        shift_check=shift_check(pairs, power["tested_loss"], trials)
        if power["paired_sd"]
        else None,
        **power,
    )


def confirmation(report):
    """Plan a separate study. Only send new requests via an explicit collection command."""
    n = report["planned_fresh_seeds"]
    if not n or n > 100000:
        raise ValueError("unusable spread or excessively large confirmation")
    pilot = report["plan"]
    used = set(pilot["seeds"])
    rng = Random(digest(["UMX-autonomous-confirm-v1", pilot]))
    seeds = []
    while len(seeds) < n:
        s = rng.randrange(10000000, 2**31)
        if s not in used:
            used.add(s)
            seeds.append(s)
    return dict(schedule(pilot["recipe"], seeds, pilot["master"]), arms=pilot["arms"])
