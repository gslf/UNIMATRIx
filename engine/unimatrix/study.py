"""Offline repeatability analysis. A seed is a block. Weeks are dependent observations."""

from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from statistics import fmean, stdev, variance

from .core.ids import digest
from .models.transport import SAMPLING_FIELDS
from .persistence.json_files import read_json
from .polis.actions import parse_decision
from .polis.runner import read_log
from .polis.service import add_usage


def mean(values):
    return round(fmean(values), 3)


def spread(values):
    return round(stdev(values), 3) if len(values) > 1 else None


def read_trial(path, verify=False):
    run = read_json(path)
    if run["status"] != "completed":
        raise ValueError(f"{path}: incomplete run")
    recipe = run["recipe"]
    seeds = [str(n) for n in recipe["seeds"]]
    if (
        digest(recipe) != run["recipe_hash"]
        or set(run["seeds"]) != set(seeds)
        or len(set(seeds)) != len(seeds)
        or not seeds
    ):
        raise ValueError(f"{path}: recipe or seed mismatch")
    cfg = run["candidate"]
    usage = dict(calls=0, input_tokens=0, generated_tokens=0, seconds=0)
    prompts, formats, providers = set(), set(), set()
    jobs, scores, collapses, audits = {}, {}, {}, {}
    domains = defaultdict(dict)
    workshop = defaultdict(Counter)
    for seed in seeds:
        folder = path.parent / f"seed-{seed}"
        report = read_json(folder / "report.json")
        if verify:
            from .polis.report import build_report
            from .polis.runner import engine_fingerprint, replay_seed

            if run["engine_fingerprint"] != engine_fingerprint():
                raise ValueError(f"{path}: verification requires the recorded engine")
            world = replay_seed(recipe, int(seed), folder)
            rebuilt = build_report(world, report["meta"])
            if dict(rebuilt, frames=world.frames) != report:
                raise ValueError(f"{folder}: replay mismatch")
        score = report["score"]
        record = run["seeds"][seed]
        if record["status"] != "completed" or score["total"] != record["total"]:
            raise ValueError(f"{folder}: incomplete or inconsistent seed")
        if report["seed"] != int(seed) or score["rule"] != run["score"]["rule"]:
            raise ValueError(f"{folder}: seed or scoring rule mismatch")
        for domain, counts in report.get("workshop", {}).items():
            workshop[domain].update(counts)
        scores[seed] = score["total"]
        for domain, value in score["domains"].items():
            domains[domain][seed] = value["points"]
        if score["collapsed"]:
            collapses[seed] = score["collapsed"]["cause"]
        for frame in report["frames"]:
            if job := frame.get("commission"):
                key = (seed, frame["week"], job["domain"])
                jobs[key] = job["status"] == "passed"
                if job["domain"] == "D11":
                    audits[key] = job
        rows = read_log(folder / "decisions.jsonl")
        if len(rows) != sum(f.get("steward") is not None for f in report["frames"]):
            raise ValueError(f"{folder}: incomplete decision log")
        for row in rows:
            u = row["usage"]
            if audit := audits.get((seed, row["week"], "D11")):
                audit["input_tokens"] = u.get("input_tokens")
            error = parse_decision(row["raw"])[1]
            if (
                error != row.get("parse_error")
                or digest(row["observation"]) != row["observation_hash"]
            ):
                raise ValueError(f"{folder}: inconsistent decision log")
            add_usage(usage, dict(u, parse_error=error))
            prompts.add(digest(u.get("system_prompt")))
            formats.add(
                "strict" if u.get("strict_schema") else u.get("response_format", "unreported")
            )
            providers.add(u.get("provider_name") or "unreported")
    if usage["calls"] != run["usage"]["calls"] or mean(scores.values()) != run["score"]["total"]:
        raise ValueError(f"{path}: inconsistent call count or aggregate")
    if workshop != run["score"].get("workshop", {}) or len(collapses) != run["score"]["collapsed"]:
        raise ValueError(f"{path}: inconsistent workshop or collapse totals")
    # Keep provider-specific decoding visible while matching the requested common controls.
    conditions = dict(
        recipe=recipe["id"],
        revision=run["recipe_hash"],
        seeds=seeds,
        engine=run["engine_fingerprint"],
        scoring=run["score"]["rule"],
        prompts=sorted(prompts),
        temperature=cfg.get("temperature", 0),
        output=cfg.get("structured_output", "json_object"),
        constrained=cfg.get("constrain_output", True),
        max_tokens=cfg.get("max_output_tokens"),
        sampling={k: cfg[k] for k in (*SAMPLING_FIELDS, "seed") if k in cfg},
    )
    reasoning = cfg.get("openrouter", {}).get("reasoning", cfg.get("reasoning_effort"))
    identity = digest(
        [run["candidate_id"], cfg.get("endpoint"), sorted(providers), sorted(formats), reasoning]
    )
    return dict(
        id=run["id"],
        model=run["model"],
        snapshot=run.get("snapshot"),
        quantization=cfg.get("quantization"),
        quantization_filter=cfg.get("openrouter", {}).get("provider", {}).get("quantizations"),
        identity=identity,
        conditions=conditions,
        scores=scores,
        domains=domains,
        total=run["score"]["total"],
        jobs=jobs,
        audits=audits,
        usage=usage,
        providers=sorted(providers),
        formats=sorted(formats),
        reasoning=reasoning,
        collapses=collapses,
        workshop=run["score"].get("workshop", {}),
    )


def audit_profile(rows, common):
    """Report support as well as successes. Compare like weeks to limit survival bias."""
    groups = {name: defaultdict(list) for name in ("kind", "lag_weeks", "input_tokens")}
    for row in rows:
        for key, job in row["audits"].items():
            lag, tokens = job["lag"], job["input_tokens"]
            distance = "0-7" if lag < 8 else "8-19" if lag < 20 else "20+"
            length = (
                "unknown"
                if tokens is None
                else "<8192"
                if tokens < 8192
                else "8192-16383"
                if tokens < 16384
                else "16384+"
            )
            for field, bucket in zip(groups, (job["kind"], distance, length), strict=True):
                groups[field][bucket].append((job, key in common))

    def counts(items):
        return dict(
            offered=len(items),
            solved=sum(j["status"] == "passed" for j, _ in items),
            value_correct=sum(j["value_ok"] for j, _ in items),
            evidence_correct=sum(j["proof_ok"] for j, _ in items),
            common_offered=sum(shared for _, shared in items),
            common_solved=sum(shared and j["status"] == "passed" for j, shared in items),
        )

    return {field: {k: counts(v) for k, v in buckets.items()} for field, buckets in groups.items()}


def domain_profile(rows, domain):
    """Measure spread at the seed and repeat level with equal weights for each world."""
    samples = [row["domains"][domain] for row in rows]
    totals = [mean(values.values()) for values in samples]
    worlds = {key: mean(values[key] for values in samples) for key in samples[0]}
    return dict(
        mean=mean(totals),
        repeat_sd=spread(totals),
        seed_means=worlds,
        seed_sd=spread(worlds.values()),
    )


def summarize(rows, common):
    first = rows[0]
    totals = [r["total"] for r in rows]
    by_seed = {s: [r["scores"][s] for r in rows] for s in first["scores"]}
    surviving = [s for s in by_seed if all(s not in r["collapses"] for r in rows)]
    workshop = {}
    for domain, counts in first["workshop"].items():
        result = {k: sum(r["workshop"][domain][k] for r in rows) for k in counts}
        result["all_repeats_solved"] = sum(
            key[2] == domain and all(r["jobs"].get(key) for r in rows) for key in first["jobs"]
        )
        result["scheduled_per_run"] = counts["scheduled"]
        result["all_scheduled_solved"] = (
            result["scheduled"] > 0 and result["solved"] == result["scheduled"]
        )
        result["none_solved_when_offered"] = result["offered"] > 0 and not result["solved"]
        shared = [key for key in common if key[2] == domain]
        result["common_offered"] = len(shared) * len(rows)
        result["common_solved"] = sum(r["jobs"][k] for r in rows for k in shared)
        if domain == "D11":
            result["breakdown"] = audit_profile(rows, common)
        workshop[domain] = result
    return dict(
        model=first["model"],
        snapshot=first["snapshot"],
        quantization=first["quantization"],
        quantization_filter=first["quantization_filter"],
        configuration=first["identity"],
        providers=first["providers"],
        formats=first["formats"],
        reasoning=first["reasoning"],
        runs=[r["id"] for r in rows],
        repeats=len(rows),
        repeat_totals=totals,
        domains={d: domain_profile(rows, d) for d in first["domains"]},
        mean=mean(totals),
        repeat_sd=spread(totals),
        low=min(totals),
        high=max(totals),
        seed_means={s: mean(v) for s, v in by_seed.items()},
        within_seed_sd=round(fmean(variance(v) for v in by_seed.values()) ** 0.5, 3)
        if len(rows) > 1
        else None,
        survived_every_repeat=surviving,
        collapses=Counter(c for r in rows for c in r["collapses"].values()),
        workshop=workshop,
        usage={
            k: sum(r["usage"].get(k, 0) for r in rows)
            for k in ("calls", "truncated", "parse_errors", "input_tokens", "generated_tokens")
        },
    )


def compare(a, b):
    # A sensitivity check, not a significance test. No independence assumption across weeks.
    gaps = {s: round(v - b["seed_means"][s], 3) for s, v in a["seed_means"].items()}
    omit = {s: mean(d for t, d in gaps.items() if s != t) for s in gaps} if len(gaps) > 1 else {}
    return dict(
        left=a["configuration"],
        right=b["configuration"],
        gap=mean(gaps.values()),
        seed_deltas=gaps,
        domain_deltas={
            d: round(profile["mean"] - b["domains"][d]["mean"], 3)
            for d, profile in a.get("domains", {}).items()
        },
        leave_one_out=omit,
        lead_survives_omission=all(v > 0 for v in omit.values()) if omit else None,
        repeat_ranges_overlap=a["low"] <= b["high"] and b["low"] <= a["high"],
        same_wire_format=a["formats"] == b["formats"] and "unreported" not in a["formats"],
        same_reasoning_request=a.get("reasoning") == b.get("reasoning"),
        balanced_repeats=a["repeats"] == b["repeats"],
        same_snapshot=bool(a.get("snapshot"))
        and (a.get("model"), a.get("snapshot")) == (b.get("model"), b.get("snapshot")),
        same_single_provider=len(a.get("providers", [])) == 1
        and a["providers"] == b.get("providers")
        and "unreported" not in a["providers"],
        quantizations=[a.get("quantization"), b.get("quantization")],
    )


def analyze(paths, *, verify=False):
    groups = defaultdict(lambda: defaultdict(list))
    seen = set()
    for path in paths:
        path = Path(path)
        row = read_trial(path / "run.json" if path.is_dir() else path, verify)
        if row["id"] in seen:
            raise ValueError(f"Duplicate run {row['id']}")
        seen.add(row["id"])
        groups[digest(row["conditions"])][row["identity"]].append(row)
    results = []
    for group in groups.values():
        # For a diagnostic on matched opportunities, use only commissions reached
        # by every run. Keep both offered and scheduled denominators for scoring.
        common = set.intersection(*(set(r["jobs"]) for rows in group.values() for r in rows))
        configs = sorted(
            (summarize(rows, common) for rows in group.values()), key=lambda c: -c["mean"]
        )
        results.append(
            dict(
                conditions=next(iter(group.values()))[0]["conditions"],
                configurations=configs,
                comparisons=[compare(a, b) for a, b in combinations(configs, 2)],
            )
        )
    if not seen:
        raise ValueError("No complete runs supplied")
    return dict(runs=len(seen), replay_verified=verify, groups=results)
