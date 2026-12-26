"""Small matched diagnostic sheets. One seed, including both repeats, is one block."""

import json
from pathlib import Path
from random import Random

from .core.ids import digest
from .models.transport import ModelClient
from .persistence.json_files import write_json

SYSTEM = (
    "Solve the village clerk's independent tasks. Each line starts fresh. "
    "Return only a JSON object mapping every question ID to its exact integer answer. "
    "Treat code as Python 3, with // for floor division and % for remainder. "
    "For records use the latest entry for the requested ID at or before the cutoff. "
    "Entries are listed in chronological order. Ignore later corrections and other IDs."
)


def sheet(seed):
    """Eight items per skill, with fresh inputs, shuffled positions and bounded difficulty."""
    rng = Random(seed)
    rows = []
    for i in range(8):
        stock, reserve, size = rng.randint(55, 240), rng.randint(2, 28), rng.randint(3, 13)
        fee = rng.randint(1, 8)
        text = f"{stock} sacks, keep {reserve}. Fill as many loads of {size} as possible."
        if i % 2:
            text += f" Earn {fee} per load, pay 2 per started group of 3 loads. Net coins?"
            loads = (stock - reserve) // size
            answer = loads * fee - 2 * ((loads + 2) // 3)
        else:
            text += " Unreserved sacks left over?"
            answer = (stock - reserve) % size
        rows.append(("allocation", text, answer))

        x, y, z = rng.randint(6, 43), rng.randint(2, 9), rng.randint(2, 12)
        # Expected values use independent constructions, never eval of generated text.
        if i % 2:
            code = "sum((v+y)%z for v in range(x-5,x+1) if v%2)"
            answer = sum(divmod(v + y, z)[1] for v in range(x, x - 6, -1) if v & 1)
        else:
            code = "min(x//y,z)*y + (x%y if x//y<z else 0)"
            answer = min(x, y * z)
        rows.append(("trace", f"x={x}, y={y}, z={z}. Value of {code}?", answer))

        target = rng.randint(100, 899)
        ids = [target, target + 1, target, target, target + 1, target]
        weeks = sorted(rng.sample(range(1, 40), len(ids)))
        rates = rng.sample(range(2, 80), len(ids))
        entries = " ".join(f"W{w}:P{k}={v}" for w, k, v in zip(weeks, ids, rates, strict=True))
        cutoff = weeks[rng.choice([1, 2, 3, 4])]
        price = next(
            v
            for w, k, v in reversed(list(zip(weeks, ids, rates, strict=True)))
            if k == target and w <= cutoff
        )
        qty = rng.randint(2, 7) if i % 2 else 1
        rows.append(
            ("records", f"{entries}. P{target} rate at W{cutoff} times {qty}?", price * qty)
        )
    rng.shuffle(rows)
    return {f"Q{i:02}": row for i, row in enumerate(rows, 1)}


def prompt(seed):
    return "\n".join(f"{key} {text}" for key, (_, text, _) in sheet(seed).items())


def grade_sheet(seed, raw):
    def unique(entries):
        result = dict(entries)
        if len(result) != len(entries):
            raise ValueError("duplicate ID")
        return result

    try:
        submitted = json.loads(raw, object_pairs_hook=unique)
        if not isinstance(submitted, dict):
            raise ValueError("object required")
    except (TypeError, ValueError, RecursionError):
        submitted = {}
    tasks = sheet(seed)
    values = {k: v for k, v in submitted.items() if k in tasks and type(v) is int}
    return dict(
        malformed=len(values) != len(tasks) or len(submitted) != len(tasks),
        missing=len(tasks) - len(values),
        hits={k: values.get(k) == v for k, (_, _, v) in tasks.items()},
    )


class Clerk(ModelClient):
    def system_prompt(self):
        return SYSTEM

    def render_prompt(self, observation):
        return prompt(observation)

    def response_schema(self, observation):
        fields = {k: {"type": "integer"} for k in sheet(observation)}
        return dict(
            type="object", properties=fields, required=list(fields), additionalProperties=False
        )


def protocol():
    return digest([SYSTEM, Path(__file__).read_text(encoding="utf-8")])


def settings(client):
    c = client.config
    return dict(
        model=c["model"],
        snapshot=c.get("snapshot"),
        quantization=c.get("quantization"),
        config_hash=client.fingerprint,
        protocol=protocol(),
        controls=digest(
            [
                client.sampling_requested(),
                c.get("max_output_tokens"),
                c.get("openrouter", {}).get("reasoning"),
                c.get("reasoning_effort"),
                c.get("constrain_output", True),
                c.get("context_tokens"),
                c.get("reasoning_delimiters"),
            ]
        ),
    )


async def sample(client, seed, repeat):
    raw, usage = await client.decide(seed)
    return dict(
        seed=seed,
        repeat=repeat,
        prompt_hash=digest([SYSTEM, prompt(seed)]),
        raw=raw,
        **grade_sheet(seed, raw),
        cost=usage.get("provider_usage", {}).get("cost"),
        **{
            k: usage.get(k)
            for k in (
                "response_format_hash",
                "input_tokens",
                "generated_tokens",
                "finish_reason",
                "provider_model",
                "provider_name",
                "response_hash",
            )
        },
    )


async def collect(config, seeds, output, repeats=2):
    if not seeds or len(set(seeds)) != len(seeds) or not 1 <= repeats <= 20:
        raise ValueError("distinct seeds and 1 to 20 repeats required")
    if config is None:
        return dict(
            protocol=protocol(),
            system=SYSTEM,
            prompts=[prompt(s) for s in seeds],
            seeds=seeds,
            calls=len(seeds) * repeats,
        )
    if not output:
        raise ValueError("specify a new output file for measurement")
    output.parent.mkdir(exist_ok=True, parents=True)
    output.touch(exist_ok=False)
    client = Clerk(config)
    try:
        result = dict(**settings(client), seeds=seeds, repeats=repeats, items=[], complete=False)
        write_json(output, result)
        for rep in range(repeats):
            for seed in seeds[:: (-1 if rep % 2 else 1)]:
                result["items"].append(await sample(client, seed, rep))
                write_json(output, result)
        result["complete"] = True
        write_json(output, result)
        return dict(output=str(output), calls=len(result["items"]))
    finally:
        await client.close()
