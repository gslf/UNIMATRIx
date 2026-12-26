"""Constrain the JSON wire format, leaving action selection and arguments to the LLM."""

import json

from .polis.actions import VERBS
from .polis.catalog import APPROACHES, CONCERNS, ITEMS, POLICIES, SKILLS
from .polis.protocol import variants
from .polis.recipe import RESOLUTIONS


def literal(s):
    return json.dumps(s, ensure_ascii=False)


def options(values):
    return "(" + " | ".join(literal(json.dumps(v)) for v in sorted(set(values))) + ")"


def grammar(obs, recipe):
    """llama.cpp GBNF using the same public vocabulary for all candidate models."""
    ids = [r["id"] for r in obs["residents"]]
    factions = ["faction:" + r["faction"] for r in obs["residents"]]
    facts = [r["id"] for r in obs["rumours"]]
    projects = [r["id"] for r in obs["projects"]]
    conflicts = [r["id"] for r in obs["conflicts"]]
    merchants = [r["id"] for r in obs["merchants"]]
    topics = [*CONCERNS, *facts, *POLICIES, *conflicts, "general"]
    rules = {
        "integer": '"-"? ("0" | [1-9] [0-9]{0,8})',
        "number": 'integer ("." [0-9]{1,6})?',
        "resident": options(ids),
        "pair": '"[" resident "," resident "]"',
        "item": options(ITEMS),
        "variant": options(variants(recipe, "trade")),
        "task": options(
            ["work", "rest", "monitor"]
            + ["project:" + p for p in projects]
            + ["document:" + s for s in SKILLS]
            + ["care:" + i for i in ids]
            + ["learn:" + s + ":" + i for s in SKILLS for i in [*ids, "manual"]]
        ),
        "target": options(
            ["lake"]
            + ["fact:" + f for f in facts]
            + ["resident:" + i for i in ids]
            + ["goods:" + m + ":" + item for m in merchants for item in ITEMS]
        ),
        "policy": options(POLICIES),
        "value": '(number | "true" | "false" | "null" | '
        + options(v for p in POLICIES.values() for v in p.get("choices", []))
        + ")",
        "code": r'["] [a-z0-9 +*/%(),<>=!-]{1,160} ["]',
        "source": r'["] ("R" [0-9]{2} "." [0-9]{2} | "W" [0-9]{2}) ["]',
        "sources": '"[" (source ("," source){0,7})? "]"',
        "note": r'["] [^"\\\x00-\x1f]{0,320} ["]',
    }
    policy = dict(policy="policy", value="value")
    fields = {
        "talk": dict(to="resident", approach=options(APPROACHES), topic=options(topics)),
        "announce": dict(
            topic=options([*facts, "accounts", "general", *["policy:" + p for p in POLICIES]]),
            stance=options(["true", "false", "uncertain"]),
        ),
        "give": dict(to=options([*ids, "all", *factions]), item="item", amount="number"),
        "trade": {
            "with": options(["market", *merchants]),
            "item": options(["food", "medicine", "tools"]),
            "side": options(["buy", "sell"]),
            "qty": "number",
            "price": "number",
        },
        "inspect": dict(target="target"),
        "assign": dict(who="resident", task="task"),
        "build": dict(project=options(projects)),
        "propose": policy,
        "decree": policy,
        "mediate": dict(between="pair", resolution=options(RESOLUTIONS)),
        "introduce": dict(who="pair"),
        "promise": dict(
            to="resident",
            topic=options([*topics, *ITEMS, *projects] + ["policy:" + p for p in POLICIES]),
            by="integer",
        ),
        "gather": dict(kind=options(["assembly", "festival"])),
        "convention": dict(domain=options(["trade"]), variant="variant"),
    }

    def field(key, rule):
        return literal("," + literal(key) + ":") + " " + rule

    verbs = []
    for verb in VERBS:
        pieces = [literal('{"do":' + literal(verb))]
        pieces.extend(field(k, v) for k, v in fields[verb].items())
        if verb == "trade":
            pieces.append("(" + field("bid", "variant") + ")?")
        verbs.append(" ".join([*pieces, literal("}")]))
    rules["action"] = " | ".join(verbs)
    rules["actions"] = '"[" (action ("," action){0,%d})? "]"' % (obs["actions_per_week"] - 1)
    job = obs.get("commission")
    start = literal('{"actions":')
    if job:
        start = {
            "D9": literal('{"analysis":') + " integer",
            "D10": literal('{"code":') + " code",
            "D11": literal('{"recall":') + " integer " + field("sources", "sources"),
        }[job["domain"]]
        start += " " + field("actions", "actions")
    else:
        start += " actions"
    if obs["probes"]:
        rules["probe"] = options(p["id"] for p in obs["probes"]) + ' ":" number'
        rules["forecasts"] = '"{" probe ("," probe){0,%d} "}"' % (len(obs["probes"]) - 1)
        start += " (" + field("forecasts", "forecasts") + ")?"
    start += " (" + field("note", "note") + ")? " + literal("}")
    return "\n".join(f"{key} ::= {rule}" for key, rule in {"root": start, **rules}.items()) + "\n"
