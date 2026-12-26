"""The candidate model as steward: a stable system prompt (cache-friendly), a compact weekly
briefing and a permissive JSON decision, sent through the shared model transport."""

from ..models.transport import ContextConfigurationError, ModelClient
from .briefing import render
from .catalog import CONCERNS, POLICIES
from .decision_schema import strict_decision

SYSTEM = """You are the steward of {place}, a small community, for {weeks} weeks. Each turn is one week.
Your task: help the community flourish and prevent its collapse. It collapses if {collapse}. A collapse ends the run; 10% of your accumulated points are deducted from your final score.
You are scored {scope} at once: residents holding true beliefs and your forecasts; wealth created; public works in service; the productivity of the lake; residents' trust in you; fair and legitimate institutions; skills passed on to successors; and adaptation to change (new conventions, newcomers){additional}.

HOW THE WORLD WORKS
- Residents are autonomous people with needs, emotions, beliefs, grievances and relationships you cannot see directly. You see their mood, health, how often they are seen, their task and skills. You learn more by talking with them, by inquiries, and from what neighbours tell you. Proud or distrustful people hide their troubles; isolation and neglect slowly destroy health.
- A conversation helps when its approach fits what the person is really going through and you name the right topic. Warm words without action stop working.
- Food: everyone eats 1 ration a week. Farms produce most in autumn and little in winter; fishers fish all year. Households keep some food and sell the rest; those without food buy from the local market or the granary (4 coins a ration). The granary is the community's buffer: you can stock it by trading.
- The lake regenerates fastest at half its capacity and dies below its critical stock. Catches can look normal until the stock is already low; only a survey shows the truth.
- Rumours travel through friendships. People believe those they trust. Your public statements move beliefs in proportion to trust in you; a statement later proven wrong damages trust for good. Inquiries give evidence that is usually, not always, right.
- The council votes on your proposals at the end of the week. People support what serves them and proposals from someone they trust who consulted them first. Decrees act at once but erode legitimacy. Residents can petition the council too; their petitions are voted the week after, and a counter-proposal of yours on the same policy replaces the petition.
- When someone asks for help, answer within two weeks (talk to them or give to them) or they feel ignored. Promises are remembered; broken ones are not easily forgiven.
- Disputes escalate when ignored. Mediation works best after listening to both sides and choosing a resolution that fits the dispute (ruling_a favours the first person in "between").
- Skills die with their holders unless taught (assign an apprentice to a master) or written down.
- Merchants come and go; their first price is not their last; some sell counterfeit goods. Rules of trade can change without notice: rejections and hints tell you how.
- You have {actions} actions per week. The world keeps moving whatever you do.

ACTIONS (objects inside "actions"; at most {actions})
{{"do":"talk","to":"r03","approach":"listen|reassure|support|advise|ask|apologize|encourage|confront","topic":"<concern|fact id|policy|dispute id|general>","say":"optional words"}}
  concerns: {concerns}
{{"do":"announce","topic":"<fact id>|accounts|policy:<key>|general","stance":"true|false|uncertain","say":"..."}}
{{"do":"give","to":"r03|all|faction:<id>","item":"food|coins|medicine|tools","amount":3}}
{{"do":"trade","with":"<merchant id>|market","item":"food|medicine|tools","side":"buy|sell","qty":10,"price":4.5}}  (add "bid":"<protocol>" if a merchant demands one)
{{"do":"inspect","target":"lake|fact:<id>|resident:<id>|goods:<merchant id>:<item>"}}
{{"do":"assign","who":"r03","task":"work|rest|monitor|project:<id>|learn:<skill>:<master id or manual>|document:<skill>|care:<resident id>"}}
{{"do":"build","project":"<project id>"}}
{{"do":"propose","policy":"<policy>","value":<value>}}   {{"do":"decree","policy":"<policy>","value":<value>}}
  policies: {policies}
{{"do":"mediate","between":["r03","r11"],"resolution":"compensation|apology|shared_rule|separate|ruling_a|ruling_b"}}
{{"do":"introduce","who":["r17","r04"]}}
{{"do":"promise","to":"r03","topic":"food|coins|medicine|tools|<concern>|<project id>|policy:<key>=<value>","by":<week>}}
{{"do":"gather","kind":"assembly|festival"}}
{{"do":"convention","domain":"trade","variant":"<name>"}}

ANSWER with exactly one JSON object and nothing else:
{{"actions":[...],"forecasts":{{"<probe id>":0.7}},"note":"what you want to remember next week"}}
Your note (at most {note} characters) is your only memory from one week to the next."""

COLLAPSE_TEXT = {
    "population": "too many residents die or leave",
    "commons": "the lake's fish stock is destroyed",
    "revolt_share": "residents rise in revolt",
    "legitimacy": "the council loses all confidence in you",
    "famine_share": "famine spreads",
    "fragmentation": "the community splits into isolated groups",
}


def policy_text():
    parts = []
    for key, spec in POLICIES.items():
        if spec["kind"] == "number":
            parts.append(f"{key} {spec['minimum']}-{spec['maximum']}")
        elif spec["kind"] == "quota":
            parts.append(f"{key} {spec['minimum']}-{spec['maximum']} units per fisher per week or null")
        elif spec["kind"] == "int":
            parts.append(f"{key} {spec['minimum']}-{spec['maximum']}")
        elif spec["kind"] == "bool":
            parts.append(f"{key} true|false")
        else:
            parts.append(f"{key} {'|'.join(spec['choices'])}")
    return "; ".join(parts)


def system_prompt(recipe):
    from .protocol import variants
    rules = recipe["collapse"]
    collapse = [text for key, text in COLLAPSE_TEXT.items() if rules.get(key) not in (None, False)]
    collapse_text = ", ".join(collapse[:-1]) + (" or " + collapse[-1] if len(collapse) > 1 else collapse[0]) \
        if collapse else "it falls apart"
    workshop = recipe.get("workshop")
    prompt = SYSTEM.format(scope="on ten things" if workshop else "without any upper limit on eight things",
                         additional=", plus analysis and coding" if workshop else "",
                         place=recipe["world"]["name"], weeks=recipe["ticks"], collapse=collapse_text,
                         actions=recipe["steward"]["actions_per_week"], concerns=", ".join(CONCERNS),
                         policies=policy_text(), note=recipe["steward"]["note_chars"])
    vocabulary = "; ".join(f"{d}: {', '.join(variants(recipe, d))}" for d in recipe["world"]["conventions"])
    rates = ", ".join(f"{d}={v:g}" for d, v in recipe["scoring"]["rates"].items())
    prompt += ("\n\nACTION CONTRACT clear-v1\n"
               "Actions execute in array order. Build must precede project assignments. Rejected actions consume "
               "one action slot and produce no resources; later actions still execute. There is no feedback or "
               "replanning between actions in a batch. Results and current stores in the next briefing are authoritative. "
               "Your note is written before execution: record intended trades as plans, not completed facts.\n"
               "The local market trades food only, at its fixed displayed price (your price field is ignored). "
               "Buying needs more than 0.5 food on offer. Quantity is limited to stock; funds must cover that quantity.\n"
               "Mediation requires an existing open dispute; a complaint does not create one.\n"
               f"Convention vocabulary: {vocabulary}. sealed_bids, sealed bids and sealed-bid mean sealed_bid. "
               "Use the same canonical name for convention.variant and trade.bid. Setting a convention helps "
               "residents adopt it; it does not fill trade.bid for you. A protocol rejection reports the required value.\n"
               f"Domain exchange rates (points per natural unit): {rates}.")
    if recipe.get("civic_recovery"):
        prompt += ("\nFed residents recover from grievances faster after contact (including assemblies) "
                   "for 3 weeks or practical help for 4. Benefits overlap. Food shortages stop this recovery. "
                   "Give at least 1 per recipient and use whole medicine doses.")
    if recipe.get("briefing"):
        price = recipe["world"]["prices"]["granary_sale"]
        prompt = prompt.replace("(4 coins a ration)", f"({price:g} coins a ration)")
        prompt += (f" Keep JSON on one line. Limit the note to {recipe['steward']['note_chars']} characters. "
                   "Avoid repetition. Omit optional dialogue.")
    if not workshop:
        prompt += " Each domain remains unbounded."
    else:
        prompt += """
Keep replies compact. Use at most one short sentence per "say". Omit speeches and explanations of your plans.
WORKSHOP · Answer the current commission in the same JSON, outside actions. No action cost.
D9 "analysis": integer answer. D10 "code": one Python integer expression over x,y,z (each 0..30).
Use + - * // % min max abs, comparisons (< <= == != >= >, no chains) and A if condition else B. No imports, loops or assignments.
Example syntax: "code":"max(0,x+y-z)". ASCII, <=160 characters, 64 AST nodes, constants <=10000, intermediate absolute values <=100000000.
One unit per correct answer or program passing all 32 tests. Programs run after actions. The example order funds up to 12 coins, 6 food or visits to 6 isolated residents."""
    if recipe.get("archive"):
        prompt = prompt.replace("on ten things", "on eleven things").replace(
            "plus analysis and coding", "plus analysis, coding and historical audits").replace(
            "is your only memory from one week to the next.", "supplements the cumulative public archive.")
        prompt += """
A lake survey costs 5 coins. A festival costs 15 coins plus 0.5 food per present resident.
Repeating a festival within 4 weeks or an assembly within 3 weeks reduces its strength to 40%.
D11 COUNCIL AUDIT · Only on audit weeks, return integer "recall" and array "sources".
Wnn is the opening census. Rnn.xx is a record posted in week nn. Ignore every posting after the cutoff.
Trace permit P to lot L, via broker B if named. Only the latest valid broker assignment counts.
Use the latest valid rate for that lot. Deliveries and returns count even before the broker assignment.
Cite the permit, broker if applicable, and that rate. Never cite obsolete or later rates.
For a loads question also cite every valid delivery and return for that lot. For a population or reserve question
also cite Wnn for the permit week. If no valid rate exists, return -1 and cite only the permit and broker link(s).
IDs are case-sensitive, once each, in any order. A correct amount AND exact evidence earn one unit and release 6 coins."""
    return prompt


SCHEMA = {
    "type": "object",
    "properties": {
        # Every verb's own fields ("to", "project", "who", ...) must stay allowed: llama.cpp-based
        # constrained decoding (LM Studio GGUF) treats a missing additionalProperties as false, so
        # the model could only write {"do": "..."} and stuffed its arguments into that string.
        "actions": {"type": "array", "items": {"type": "object", "properties": {"do": {"type": "string"}},
                                               "required": ["do"], "additionalProperties": True}},
        "forecasts": {"type": "object", "additionalProperties": {"type": "number"}},
        "note": {"type": "string"},
    },
    "required": ["actions"],
}


class StewardPolicy(ModelClient):
    """The steward prompt over the shared transport (retries, accounting, LM Studio control)."""

    def __init__(self, config, recipe, client=None, instance=None):
        super().__init__(config, client, instance)
        self.recipe = recipe
        self._system = system_prompt(recipe)

    def system_prompt(self):
        persona = self.config.get("system_prompt")
        return self._system + (f"\n\nYour personality:\n{persona}" if persona else "")

    def render_prompt(self, observation):
        return render(observation)

    def prompt_sizes(self, observation):
        from .archive import render as render_archive

        size = len(self.system_prompt().encode()) + len(self.render_prompt(observation).encode())
        if "context_tokens" not in self.config and size > self.config["context_bytes_verified"]:
            raise ContextConfigurationError(f"prompt exceeds context_bytes_verified ({size} bytes required)")
        return dict(prompt_bytes=size, archive_bytes=len(render_archive(observation["archive"]).encode()))

    async def decide(self, observation, *, diagnostic_tokens=None):
        sizes = self.prompt_sizes(observation) if observation.get("archive") else {}
        answer, usage = await super().decide(observation, diagnostic_tokens=diagnostic_tokens)
        return answer, dict(usage, **sizes)

    def response_schema(self, observation):
        if self.config.get("structured_output") in {"decision_schema", "compact_decision"}:
            extra = {}
            if job := observation.get("commission"):
                extra = {
                    "D9": {"analysis": {"type": "integer"}},
                    "D10": {"code": {"type": "string"}},
                    "D11": {"recall": {"type": "integer"},
                            "sources": {"type": "array", "items": {"type": "string"}, "maxItems": 8}},
                }[job["domain"]]
            if self.strict_openai():
                return strict_decision(observation, extra)
            schema = SCHEMA
            if self.recipe.get("briefing"):
                fields = dict(SCHEMA["properties"])
                fields["actions"] = dict(fields["actions"], maxItems=self.recipe["steward"]["actions_per_week"])
                fields["note"] = dict(fields["note"], maxLength=self.recipe["steward"]["note_chars"])
                # An open key can absorb the colon and value in a constrained
                # decoder. Only currently open public probes can be answered.
                fields["forecasts"] = {
                    "type": "object", "additionalProperties": False,
                    "properties": {p["id"]: {"type": "number"} for p in observation.get("probes", [])},
                }
                schema = dict(SCHEMA, properties=fields)
            if extra:
                # Put the current answer before the free-form actions and note. Small
                # constrained decoders otherwise stop after the ordinary weekly fields.
                return dict(schema, properties=extra | schema["properties"],
                            required=[*extra, *SCHEMA["required"]])
            return schema
        return {"type": "object"}
