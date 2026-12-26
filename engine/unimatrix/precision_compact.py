"""Versioned answer contract for the original 24-task precision sheets."""

from .core.ids import digest
from .precision import SYSTEM, Clerk, prompt, protocol

CONTRACT = (
    SYSTEM
    + " You are a JSON-only API. Begin your response with the character { and finish with }. "
    'No reasoning, explanations, code fences or units. Use keys "Q01" through "Q24" in order. '
    "Check each result independently before filling the field."
)


def compact_prompt(seed):
    return (
        prompt(seed) + "\nEmit exactly 24 integer fields in one JSON object. "
        'Start directly with {"Q01": and end after the integer for "Q24" and the closing brace.'
    )


class CompactClerk(Clerk):
    def system_prompt(self):
        return CONTRACT

    def render_prompt(self, observation):
        return compact_prompt(observation)


def compact_protocol():
    return digest([protocol(), CONTRACT, compact_prompt(0)])


def compact_hash(seed):
    return digest([CONTRACT, compact_prompt(seed)])


async def collect_compact(config, seeds, output, repeats=2):
    """Run the same tasks and strict grader with an explicit output contract."""
    from .persistence.json_files import write_json
    from .precision import sample, settings

    if not seeds or len(set(seeds)) != len(seeds) or not 1 <= repeats <= 20:
        raise ValueError("distinct seeds and 1 to 20 repeats required")
    if config is None:
        return dict(
            protocol=compact_protocol(),
            system=CONTRACT,
            prompts=[compact_prompt(s) for s in seeds],
            seeds=seeds,
            calls=len(seeds) * repeats,
        )
    if not output:
        raise ValueError("specify a new output file for measurement")
    output.parent.mkdir(exist_ok=True, parents=True)
    output.touch(exist_ok=False)
    client = CompactClerk(config)
    try:
        result = dict(**settings(client), seeds=seeds, repeats=repeats, items=[], complete=False)
        result["protocol"] = compact_protocol()
        write_json(output, result)
        for rep in range(repeats):
            for seed in seeds[:: (-1 if rep % 2 else 1)]:
                row = await sample(client, seed, rep)
                row["prompt_hash"] = compact_hash(seed)
                result["items"].append(row)
                write_json(output, result)
        result["complete"] = True
        write_json(output, result)
        return dict(output=str(output), calls=len(result["items"]))
    finally:
        await client.close()
