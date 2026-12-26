"""Closed equivalent of the weekly decision for strict Structured Outputs."""


def closed(**fields):
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


def strict_decision(observation, extra):
    # A flat union of all fields would force dozens of irrelevant nulls per action.
    text = {"type": "string"}
    words = {"type": ["string", "null"]}
    number = {"type": "number"}
    pair = {"type": "array", "items": text, "minItems": 2, "maxItems": 2}
    policy = dict(policy=text, value={"anyOf": [{"type": kind} for kind in ("string", "number", "boolean", "null")]})
    verbs = {
        "talk": dict(to=text, approach=text, topic=text, say=words),
        "announce": dict(topic=text, stance=text, say=words),
        "give": dict(to=text, item=text, amount=number),
        "trade": {"with": text, "item": text, "side": text, "qty": number, "price": number, "bid": words},
        "inspect": dict(target=text),
        "assign": dict(who=text, task=text),
        "build": dict(project=text),
        "propose": policy,
        "decree": policy,
        "mediate": dict(between=pair, resolution=text),
        "introduce": dict(who=pair),
        "promise": dict(to=text, topic=text, by={"type": "integer"}),
        "gather": dict(kind=text),
        "convention": dict(domain=text, variant=text),
    }
    options = [closed(do={"type": "string", "enum": [verb]}, **args) for verb, args in verbs.items()]
    actions = {"type": "array", "items": {"anyOf": options}}
    if "actions_per_week" in observation:
        actions["maxItems"] = observation["actions_per_week"]
    probes = {p["id"]: {"type": ["number", "null"]} for p in observation.get("probes", [])}
    return closed(**extra, actions=actions, forecasts=closed(**probes), note=text)
