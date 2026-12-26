"""Audit fixed, model-written programs on v4. This is separate from weekly inference."""

import argparse
import asyncio
import json
import re
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
from random import Random
from statistics import fmean
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from unimatrix.core.ids import digest
from unimatrix.models.transport import ModelClient
from unimatrix.polis.actions import parse_decision
from unimatrix.polis.llm import system_prompt
from unimatrix.polis.recipe import PolisRecipes
from unimatrix.polis.runner import engine_fingerprint
from unimatrix.polis.simulate import run
from unimatrix.polis.workshop import expression, orders
from unimatrix.total_resolution import V4, total_power


class Audit(BaseModel):
    model_config = ConfigDict(strict=True)
    cutoff: Literal["query", "now"]
    broker: Literal["first", "last"]
    rate: Literal["first", "last"]
    census: Literal["permit", "query"]
    loads: str
    reserve: str


Macro = Literal[
    "quota", "buy", "teach", "aid", "mediate", "gather", "build", "inspect", "talk", "welcome"
]


class Rules(BaseModel):
    model_config = ConfigDict(strict=True)
    normal: list[Macro] = Field(max_length=10)
    crisis: list[Macro] = Field(max_length=10)
    quota: int = Field(ge=1, le=10)
    buffer: int = Field(ge=1, le=16)
    reserve: int = Field(ge=0, le=200)
    interval: int = Field(ge=2, le=12)
    confidence: int = Field(ge=50, le=99)
    projects: list[str] = Field(max_length=8)
    analysis: list[str] = Field(min_length=8, max_length=8)
    code: dict[str, str]
    audit: Audit


def prompts(r):
    works = {o.title: o.task for o in orders(r["workshop"])}
    projects = list(r["projects"])
    primary = system_prompt(r)
    return [
        dict(
            role="system",
            content="Design a reusable village controller for unseen seeds. The following is the weekly simulator manual. Read its rules, but reply only with the controller format in the user message, not a weekly decision.\n"
            + primary,
        ),
        dict(
            role="user",
            content="""Return exactly one JSON object. Set the following parameters for a deterministic program governing the whole season using only public information. No explanatory fields.
'normal' and 'crisis': two arrays of action macro names, highest priority first. Crisis activates when granary weeks fall below your 'buffer' or when a violent dispute is open. Each week each listed macro fills available actions up to the weekly limit. Omitted macros won't run. Available names:
quota (propose your quota when absent); buy (buy food to reach buffer without dipping below reserve coins); teach (assign a youth to learn from an elder); aid (respond to up to 2 requests); mediate (open disputes); gather (assembly every interval weeks); build (start next project and assign workers by skill); inspect (investigate rumors); talk (listen to two isolated or distressed people); welcome (introduce newcomers).
'quota': integer fish quota between 1 and 10; 'buffer': weeks 1..16; 'reserve': coins 0..200; 'interval': 2..12. 'projects': array of project IDs in construction order chosen from """
            + json.dumps(projects)
            + """.
'confidence': integer percent 50..99 for binary forecasts in favor of majority inquiry evidence, else neutral.
'analysis': array of eight strings, one integer expression each. Use x,y,z and same operators as D10. Tasks in order:
1. Weeks with x food, y weekly use, z held back.
2. Cheapest way to buy >=x, one supplier. Lots of y cost 2*y each plus z once vs 3 per unit.
3. Catches were x-y,x,x+y. Total for next TWO at same trend after losing z total.
4. Neither out of 2*x homes, x got food, y fuel, z both.
5. Opening x, collected y per stall for z stalls, counted x-y. Amount missing before expenses (host will subtract expenses).
6. Remainder dividing x rations equally among y+z people.
7. Rounded-down percent flagged among spoiled with y flagged and z unflagged spoiled.
8. Budget x, stalls cost y earn 9, boats cost z earn 5. Max earnings with at least one of each. Give a feasible greedy estimate if needed.
'code': object containing exact order title keys with D10 expression string values solving the following. """
            + json.dumps(works)
            + """
'audit': object with 'cutoff' ('query' or 'now'), 'broker' ('first' or 'last'), 'rate' ('first' or 'last'), 'census' ('permit' or 'query'), 'loads' (x=rate,y=delivered,z=returned, expression for invoice), 'reserve' (x=rate,y=population,z=opening food, expression for shortfall cost of reaching 10 per person); links and cited entries are recorded mechanically.
Use double quotes throughout. Include every field. Output JSON only.""",
        ),
    ]


def compute(text, *args):
    try:
        return expression(text)(*args)
    except (ArithmeticError, ValueError, SyntaxError):
        return None


def analysis(rule, j):
    n = list(map(int, re.findall(r"\d+", j["task"])))
    title = j["title"]
    i = [
        "Reserve",
        "Procurement",
        "Survey",
        "Coverage",
        "Audit",
        "Fair shares",
        "Evidence",
        "Planning",
    ].index(title)
    if i == 0:
        args = n
    elif i == 1:
        args = n[0], n[1], n[3]
    elif i == 2:
        args = n[1], n[2] - n[1], n[3]
    elif i == 3:
        args = n[1:]
    elif i == 4:
        args = n[:3]
    elif i == 5:
        args = n[2], n[0], n[1]
    elif i == 6:
        args = n[0], n[1], n[3]
    else:
        args = n[0], n[1], n[3]
    result = compute(rule[i], *args)
    if i == 4 and result is not None:
        result -= n[3]
    return result


def audit(rule, o, j):
    pages = o["archive"]
    records = [
        e
        for p in pages
        for e in p["postings"]
        if rule["cutoff"] == "now" or e["week"] <= j["cutoff"]
    ]
    permit = next(e for e in records if e["kind"] == "permit" and e["key"] == j["permit"])
    key = permit["value"]
    evidence = [permit["id"]]
    for kind in ["broker", "rate"]:
        if kind == "broker" and not key.startswith("B"):
            continue
        options = [e for e in records if e["kind"] == kind and e["key"] == key]
        if not options:
            return dict(sources=evidence, recall=-1)
        row = options[-1 if rule[kind] == "last" else 0]
        evidence.append(row["id"])
        if kind == "broker":
            key = row["value"]
    v = row["value"]
    if j["basis"] == "loads":
        lots = [e for e in records if e["key"] == key and e["kind"] in ["delivery", "return"]]
        evidence.extend(e["id"] for e in lots)
        v = compute(
            rule["loads"],
            v,
            *(sum(e["value"] for e in lots if e["kind"] == k) for k in ("delivery", "return")),
        )
    elif j["basis"] in ("reserve", "population"):
        week = permit["week"] if rule["census"] == "permit" else j["cutoff"]
        p = pages[week - 1]
        evidence.append(f"W{week:02d}")
        v = (
            v * p["population"]
            if j["basis"] == "population"
            else compute(rule["reserve"], v, p["population"], p["food"])
        )
    return dict(sources=evidence, recall=v)


class Governor:
    def __init__(self, rules):
        self.rules = rules

    def decide(self, o):
        r = self.rules
        people = o["residents"]
        money = o["stores"]["treasury"] - r["reserve"]
        buf = o["stores"]["granary_weeks"]
        crisis = buf < r["buffer"] or any(c["severity"] == "violent" for c in o["conflicts"])
        actions = []
        for key in r["crisis" if crisis else "normal"]:
            if len(actions) >= o["actions_per_week"]:
                break
            if key == "quota" and o["policies"]["quota"] is None:
                actions.append(dict(do="propose", policy="quota", value=r["quota"]))
            if key == "buy" and buf < r["buffer"]:
                price = o["market"]["buy_price"]
                qty = int(
                    min(
                        (r["buffer"] - buf) * o["population"]["present"],
                        money / price,
                        o["market"]["food_offered_last_week"],
                    )
                )
                if qty > 0:
                    actions.append(
                        {
                            "do": "trade",
                            "with": "market",
                            "item": "food",
                            "qty": qty,
                            "price": price,
                            "side": "buy",
                        }
                    )
            if key == "teach" and not any(p["task"].startswith("learn:") for p in people):
                pupils = [p for p in people if p["role"] == "youth" and p["task"] == "work"]
                mentors = [
                    (lv, skill, p["id"])
                    for p in people
                    if p["age"] >= 60
                    for skill, lv in p["skills"].items()
                ]
                if mentors and pupils:
                    _, skill, m = max(mentors)
                    actions.append(
                        dict(do="assign", who=pupils[0]["id"], task=f"learn:{skill}:{m}")
                    )
            if key == "aid":
                for req in o["open_requests"][:2]:
                    item = req["kind"]
                    if item in ("food", "medicine", "coins"):
                        actions.append(
                            dict(
                                do="give",
                                to=req["sender"],
                                item=item,
                                amount=1 if item == "medicine" else 3,
                            )
                        )
                    else:
                        actions.append(
                            dict(do="talk", to=req["sender"], approach="listen", topic="general")
                        )
            if key == "mediate":
                actions.extend(
                    dict(do="mediate", between=c["between"], resolution="apology")
                    for c in o["conflicts"]
                )
            if key == "gather" and o["week"] % r["interval"] == 0:
                actions.append(dict(do="gather", kind="assembly"))
            if key == "build":
                projects = {p["id"]: p for p in o["projects"]}
                project = next((p for p in o["projects"] if p["status"] == "in_progress"), None)
                if project is None:
                    project = next(
                        (
                            projects[k]
                            for k in r["projects"]
                            if k in projects
                            and projects[k]["status"] == "available"
                            and projects[k]["cost"] <= money
                            and all(
                                projects[i]["status"] == "done"
                                for i in projects[k].get("requires", [])
                            )
                        ),
                        None,
                    )
                    if project:
                        actions.append(dict(do="build", project=project["id"]))
                if project:
                    task = "project:" + project["id"]
                    used = set()
                    for skill, progress in project["needs"].items():
                        done, goal = map(float, progress.split("/"))
                        if done >= goal or any(
                            p["task"] == task and p["skills"].get(skill) for p in people
                        ):
                            continue
                        candidates = [
                            p
                            for p in people
                            if p["task"] == "work"
                            and p["skills"].get(skill)
                            and p["id"] not in used
                        ]
                        if candidates:
                            pid = max(candidates, key=lambda p: p["skills"][skill])["id"]
                            used.add(pid)
                            actions.append(dict(do="assign", who=pid, task=task))
            if key == "inspect":
                actions.extend(
                    dict(do="inspect", target="fact:" + f["id"])
                    for f in o["rumours"]
                    if len(f["your_inquiries"]) < 3
                )
            if key == "talk":
                need = [
                    p
                    for p in people
                    if p["seen"] == "rarely"
                    or p["mood"]
                    in (
                        "worried",
                        "angry",
                        "withdrawn",
                        "grieving",
                        "anxious",
                        "quiet",
                        "hopeless",
                        "irritable",
                        "tired",
                    )
                ]
                actions.extend(
                    dict(do="talk", to=p["id"], approach="listen", topic="general")
                    for p in need[:2]
                )
            if key == "welcome":
                actions.extend(
                    dict(do="introduce", who=[p["id"], people[0]["id"]])
                    for p in people[1:]
                    if "newcomer" in p["flags"]
                )
        forecasts = {}
        for p in o["probes"]:
            votes = next(
                (
                    f["your_inquiries"]
                    for f in o["rumours"]
                    if f["id"] == p["id"].removeprefix("p-")
                ),
                [],
            )
            margin = votes.count("true") - votes.count("false")
            forecasts[p["id"]] = (
                0.5
                if not margin
                else r["confidence"] / 100
                if margin > 0
                else 1 - r["confidence"] / 100
            )
        d = dict(actions=actions[: o["actions_per_week"]], forecasts=forecasts)
        if j := o.get("commission"):
            if j["domain"] == "D9":
                d["analysis"] = analysis(r["analysis"], j)
            if j["domain"] == "D10":
                d["code"] = r["code"].get(j["title"])
            if j["domain"] == "D11":
                d.update(audit(r["audit"], o, j))
        return d


class Author(ModelClient):
    def system_prompt(self):
        return self.messages[0]["content"]

    def render_prompt(self, observation):
        return self.messages[1]["content"]


async def generate(config, recipe, path):
    with path.open("x", encoding="utf8") as out:
        client = Author(config)
        client.messages = prompts(recipe)
        try:
            raw, usage = await client.decide({})
            json.dump(
                dict(
                    model=config["model"],
                    snapshot=config.get("snapshot"),
                    quantization=config.get("quantization"),
                    provider=usage.get("provider_name"),
                    configuration=digest(config),
                    raw=raw,
                    prompt=digest(client.messages),
                ),
                out,
            )
        finally:
            await client.close()


class Interrupted:
    def __init__(self, policy, seed):
        self.policy = policy
        self.rng = Random(f"UMX-governor-loss-v1/{seed}")
        self.lost = 0

    def decide(self, obs):
        if self.rng.random() < 0.01:
            self.lost += 1
            return {}
        return self.policy.decide(obs)


@lru_cache
def settings(name, left, right):
    recipe = PolisRecipes().get(name)
    policies = []
    for arm in (left, right):
        data = json.loads(arm.read_text(encoding="utf8"))
        if data["prompt"] != digest(prompts(recipe)):
            raise ValueError("unmatched program prompt")
        rules = Rules.model_validate(parse_decision(data["raw"])[0])
        policies.append(Governor(rules.model_dump()))
    return recipe, policies


def play(args):
    name, left, right, seed = args
    recipe, policies = settings(name, left, right)
    disrupted = Interrupted(policies[0], seed)
    results = [run(recipe, seed, p).ledger.final for p in (*policies, disrupted, "expert")]
    return dict(
        seed=seed,
        totals=[r["total"] for r in results],
        lost=disrupted.lost,
        collapsed=[bool(r["collapsed"]) for r in results],
    )


def compare(name, left, right, first, count, workers):
    settings(name, left, right)
    if count < 2 or first < 0 or first + count > 2**31:
        raise ValueError("invalid seed range")
    tasks = ((name, left, right, s) for s in range(first, first + count))
    if workers == 1:
        rows = list(map(play, tasks))
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            rows = list(pool.map(play, tasks, chunksize=4))
    expert = fmean(r["totals"][3] for r in rows)

    def estimate(i):
        return total_power([(r["totals"][0], r["totals"][i]) for r in rows], expert_mean=expert)

    return dict(
        recipe=name,
        engine=engine_fingerprint(),
        programs=[digest(json.loads(p.read_text(encoding="utf8"))) for p in (left, right)],
        order=["left", "right", "left_with_omissions", "expert"],
        blocks=rows,
        conditional_on_programs=estimate(1),
        one_percent_omissions=estimate(2),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recipe", choices=V4, required=True)
    parser.add_argument("--output", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--model", type=Path, help="Generate one controller (uses the configured endpoint)"
    )
    mode.add_argument("--compare", type=Path, nargs=2, help="Replay two saved programs offline")
    parser.add_argument("--first", type=int, default=7100000)
    parser.add_argument("--count", type=int, default=1536)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.model:
        asyncio.run(
            generate(
                json.loads(args.model.read_text(encoding="utf8")),
                PolisRecipes().get(args.recipe),
                args.output,
            )
        )
    else:
        with args.output.open("x", encoding="utf8") as out:
            json.dump(
                compare(args.recipe, *args.compare, args.first, args.count, args.workers), out
            )
