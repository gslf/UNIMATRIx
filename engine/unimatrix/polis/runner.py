"""Run a candidate model as steward, durably: every decision is appended to a log before it
is applied, so an interrupted run resumes by replaying the log through the deterministic engine."""

import asyncio
import json
import os
import time
from functools import lru_cache
from pathlib import Path

from ..core.ids import digest
from ..persistence.json_files import write_json
from .actions import parse_decision
from .report import build_report
from .world import World

RETRY_BACKOFF = (1.0, 4.0)


@lru_cache(maxsize=1)
def engine_fingerprint():
    root = Path(__file__).resolve().parent
    files = {p.name: p.read_text(encoding="utf8") for p in sorted(root.glob("*.py"))}
    for name in ("config", "transport"):
        files[f"models/{name}.py"] = (root.parent / "models" / f"{name}.py").read_text(encoding="utf8")
    return digest(files)


class ReplayMismatch(ValueError):
    pass


def read_log(path, *, resume=False):
    """Only an unfinished last line may be discarded, and only by the resuming writer."""
    if not path.is_file():
        return []
    rows = []
    with path.open("rb+" if resume else "rb") as stream:
        while True:
            start = stream.tell()
            line = stream.readline()
            if not line:
                break
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError as exc:
                if line.endswith(b"\n"):
                    raise ReplayMismatch(f"Corrupt decision log at byte {start}") from exc
                if resume:
                    stream.truncate(start)
                break
            if not isinstance(row, dict) or row.get("week") != len(rows) + 1:
                raise ReplayMismatch(f"Decision log out of sequence at byte {start}")
            rows.append(row)
            if resume and not line.endswith(b"\n"):
                stream.write(b"\n")
    return rows


def append_log(path, row):
    with path.open("a", encoding="utf8") as stream:
        # Keep field order so an exported briefing matches what the model read.
        stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def live_view(world):
    """Everything a live viewer needs: full frames (for the animated village) and the cast."""
    cast = [dict(id=r["id"], name=r["name"], age=r["age"], role=r["role"], faction=r["faction"],
                 newcomer=r["newcomer"], bio=r["bio"]) for r in world.residents.values()]
    return dict(frames=world.frames, residents=cast)


async def decide(policy, observation, attempts=3):
    from ..models.transport import InfrastructureFailure

    last = None
    for attempt in range(attempts):
        if attempt:
            await asyncio.sleep(RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF)) - 1])
        started = time.monotonic()
        try:
            raw, usage = await policy.decide(observation)
        except InfrastructureFailure as error:
            last = error
            if not error.retryable:
                raise
            continue
        return raw, dict(usage or {}, latency=round(time.monotonic() - started, 3), attempt=attempt)
    raise last or RuntimeError("retry_budget_exhausted")


async def run_seed(recipe, seed, policy, folder, on_week=None, meta=None, on_usage=None):
    """Play one seed to the end (or to collapse); resume from `folder/decisions.jsonl`."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / "decisions.jsonl"
    world = World(recipe, seed)
    for row in read_log(log, resume=True):
        observation = world.observe()
        if observation is None or digest(observation) != row.get("observation_hash") or "raw" not in row:
            raise ReplayMismatch(f"replay diverged at week {row['week']}; the engine or recipe changed")
        decision, error = parse_decision(row["raw"])
        world.step(decision, row["raw"], error)
    if on_week:
        on_week(world)
    while not world.done:
        observation = world.observe()
        if observation is None:
            break
        raw, usage = await decide(policy, observation)
        decision, error = parse_decision(raw)
        usage["parse_error"] = error
        append_log(log, dict(week=world.week, observation_hash=digest(observation), raw=raw, usage=usage,
                             parse_error=error, observation=observation))
        if on_usage:
            on_usage(usage)
        world.step(decision, raw, error)
        if on_week:
            on_week(world)
        await asyncio.sleep(0)
    report = build_report(world, meta)
    report["frames"] = world.frames
    write_json(folder / "report.json", report)
    return report, world


def replay_seed(recipe, seed, folder):
    """Rebuild a recorded seed without calling any provider; verifies the log."""
    world = World(recipe, seed)
    for row in read_log(Path(folder) / "decisions.jsonl"):
        observation = world.observe()
        if observation is None or digest(observation) != row.get("observation_hash") or "raw" not in row:
            raise ReplayMismatch(f"replay diverged at week {row['week']}")
        decision, error = parse_decision(row["raw"])
        world.step(decision, row["raw"], error)
    # A story can end the seed before the next briefing, without a decision to log.
    # An interrupted seed has no report and must stay at the last committed decision.
    if not world.done and (Path(folder) / "report.json").is_file():
        if world.observe() is not None:
            raise ReplayMismatch(f"completed seed missing decision at week {world.week}")
    return world
