"""CLI for paired studies, diagnostics and offline analysis."""

import asyncio
import json
from pathlib import Path

from .persistence.json_files import read_json
from .polis.recipe import DEFAULT


def load_recipe(recipes, value):
    """A recipe id, or a path to an authored recipe JSON file."""
    from .polis.recipe import normalize

    path = Path(value)
    if path.suffix == ".json" and path.is_file():
        return normalize(read_json(path))
    return recipes.get(value)


def optional_model(args):
    return read_json(args.model) if args.model else None


def add_benchmark_commands(commands):
    def command(name, handler, *, help):
        sub = commands.add_parser(name, help=help, description=help)
        sub.set_defaults(benchmark=handler)
        return sub

    def comparison(name, handler, description):
        sub = command(name, handler, help=description)
        sub.add_argument("left", type=Path)
        sub.add_argument("right", type=Path)
        return sub

    study = command("study", run_study, help="Compare complete runs offline, grouped by protocol")
    study.add_argument(
        "--verify", action="store_true", help="Rebuild and compare every seed report offline"
    )
    study.add_argument("paths", nargs="+", help="Run directories or run.json files")
    precision = command(
        "precision", run_precision, help="Preview or measure compact paired task sheets"
    )
    precision.add_argument("--seeds", nargs="+", type=int, required=True)
    precision.add_argument("--repeat", type=int, default=2)
    precision.add_argument(
        "--compact", action="store_true", help="Use the compact JSON answer contract"
    )
    precision.add_argument("--model", type=Path, help="Omit for an offline preview")
    precision.add_argument(
        "--output", type=Path, help="New checkpoint file for a scored collection"
    )
    comparison(
        "compare-precision", compare_precision, "Regrade sheets and resample by seed offline"
    )
    sensitivity = command(
        "precision-power",
        precision_power,
        help="Estimate sensitivity from two saved repeats offline",
    )
    sensitivity.add_argument("collection", type=Path)
    sensitivity.add_argument("--trials", type=int, default=500)
    resolution = comparison(
        "precision-resolution", precision_resolution, "Measure paired detection power offline"
    )
    resolution.add_argument("--target-pp", type=float, default=1.9)
    resolution.add_argument("--trials", type=int, default=2000)
    impact = command("impact", run_impact, help="Diagnostic with one model-led week per v4 world")
    impact.add_argument("--recipe", required=True, choices=["standard-v4", "hell-v4"])
    impact.add_argument("--seeds", nargs="+", required=True, type=int)
    impact.add_argument("--model", type=Path, help="Omit for an offline preview")
    impact.add_argument("--output", type=Path)
    pair = comparison(
        "compare-impact", compare_impact, "Replay two single-week interventions to the end"
    )
    pair.add_argument("--trials", type=int, default=4000)
    auto = command(
        "autonomous",
        run_autonomous,
        help="Compare two independent stewards on matched world and sampling seeds",
    )
    auto.add_argument("--recipe", choices=["standard-v4", "hell-v4"])
    auto.add_argument("--seeds", nargs="+", type=int)
    auto.add_argument(
        "--confirm", type=Path, help="Frozen confirmation plan from autonomous-report"
    )
    auto.add_argument("--master", type=int)
    sources = auto.add_mutually_exclusive_group()
    sources.add_argument("--models", nargs=2, type=Path, help="Two HTTP model configurations")
    sources.add_argument("--gguf", nargs=2, type=Path, help="Two local GGUFs, one loaded at a time")
    auto.add_argument(
        "--llama-server", type=Path, help="Path to the local llama.cpp server executable"
    )
    auto.add_argument("--context", type=int, help="Context tokens per local slot, default 8192")
    auto.add_argument(
        "--extend-llama-context",
        action="store_true",
        help="Override llama.context_length on Llama-architecture GGUFs",
    )
    auto.add_argument("--output", type=Path)
    auto.add_argument("--parallelism", type=int, default=1)
    verify = command(
        "autonomous-report", autonomous_report, help="Verify and score both autonomous arms offline"
    )
    verify.add_argument("folder", type=Path)
    verify.add_argument("--plan", type=Path, help="Write a fresh confirmation plan offline")
    total = command(
        "total-resolution",
        total_resolution,
        help="Replay and pair complete v4 runs across seed batches",
    )
    total.add_argument("--left", nargs="+", required=True, type=Path)
    total.add_argument("--right", nargs="+", required=True, type=Path)
    total.add_argument("--target-pp", type=float, default=1.9)
    total.add_argument("--trials", type=int, default=4000)
    total.add_argument(
        "--plan-dir", type=Path, help="Write fresh confirmation batches without inference"
    )
    check = command(
        "context-check",
        context_check,
        help="Compare full and focused archives on a fixed reference path",
    )
    check.add_argument("--recipe", default=DEFAULT)
    check.add_argument("--seed", type=int)
    check.add_argument(
        "--weeks", nargs="+", type=int, help="Audit weeks (default: first, middle and last)"
    )
    check.add_argument(
        "--output", type=Path, help="Save each response to a new diagnostic JSON file"
    )
    check.add_argument(
        "--model", help="Send both variants to this model. Omit to inspect sizes offline."
    )
    panel = command(
        "panel",
        panel_command,
        help="Test one configuration on a fixed sequence of workshop briefings",
    )
    panel.add_argument("--recipe", default=DEFAULT)
    panel.add_argument("--seed", type=int)
    panel.add_argument(
        "--stretch",
        action="store_true",
        help="Six harder transfer tasks instead of all regular tasks",
    )
    panel.add_argument("--model", help="Omit to preview the panel without inference")
    panel.add_argument("--output", type=Path, help="Checkpoint each answer to a new JSON file")
    comparison("compare-panels", compare_panel_files, "Compare two matched panels offline")


def run_precision(args, recipes):
    from .precision import collect
    from .precision_compact import collect_compact

    config = optional_model(args)
    measure = collect_compact if args.compact else collect
    return asyncio.run(measure(config, args.seeds, args.output, args.repeat))


def run_impact(args, recipes):
    from .total_impact import collect

    config = optional_model(args)
    return asyncio.run(collect(args.recipe, args.seeds, config, args.output))


def compare_impact(args, recipes):
    from .total_impact import compare

    return compare(read_json(args.left), read_json(args.right), trials=args.trials)


def study_inputs(args):
    from .autonomous import schedule

    if args.confirm:
        if args.recipe or args.seeds or args.master is not None:
            raise ValueError("confirmation already specifies the recipe, seeds and master")
        saved = read_json(args.confirm)
        name, seeds, master = saved["recipe"], saved["seeds"], saved["master"]
        if saved != dict(schedule(name, seeds, master), arms=saved["arms"]):
            raise ValueError("confirmation requires the original protocol")
        return name, seeds, master, saved
    if not args.recipe or not args.seeds:
        raise ValueError("supply --recipe and --seeds, or --confirm")
    return args.recipe, args.seeds, args.master if args.master is not None else 822913, None


def run_autonomous(args, recipes):
    from .autonomous import arm_config, collect, schedule

    name, seeds, master, saved = study_inputs(args)
    if args.gguf:
        from .local_study import collect_local

        if not args.llama_server or not args.output:
            raise ValueError("--gguf requires --llama-server and --output")
        return asyncio.run(
            collect_local(
                name,
                seeds,
                master,
                args.gguf,
                args.llama_server,
                args.output,
                slots=args.parallelism,
                context=8192 if args.context is None else args.context,
                extend=args.extend_llama_context,
                expected=saved,
            )
        )
    if args.llama_server or args.context is not None or args.extend_llama_context:
        raise ValueError("local server options require --gguf")
    if not args.models:
        return schedule(name, seeds, master)
    if args.output is None:
        raise ValueError("paired runs require --output")
    configs = [read_json(p) for p in args.models]
    if args.confirm and [arm_config(c) for c in configs] != saved["arms"]:
        raise ValueError("confirmation requires the original model configurations")
    return asyncio.run(collect(name, seeds, master, configs, args.output, args.parallelism))


def autonomous_report(args, recipes):
    from .autonomous import analyze, confirmation

    result = analyze(args.folder)
    if args.plan:
        proposed = confirmation(result)
        with args.plan.open("x", encoding="utf8") as out:
            json.dump(proposed, out, indent=2)
        result["confirmation_max_decisions"] = proposed["max_decisions"]
    return result


def total_resolution(args, recipes):
    from .total_resolution import compare_runs, plan_batches

    result = compare_runs(args.left, args.right, target_pp=args.target_pp, trials=args.trials)
    if args.plan_dir:
        result["plan"] = plan_batches(result, args.plan_dir)
    return result


def precision_resolution(args, recipes):
    from .resolution import paired_resolution

    return paired_resolution(
        read_json(args.left), read_json(args.right), args.target_pp, args.trials
    )


def compare_precision(args, recipes):
    from .precision_study import compare_sheets

    return compare_sheets(read_json(args.left), read_json(args.right))


def precision_power(args, recipes):
    from .precision_study import calibrate_precision

    return calibrate_precision(read_json(args.collection), args.trials)


def run_study(args, recipes):
    from .study import analyze

    return analyze(args.paths, verify=args.verify)


def context_check(args, recipes):
    from .context_check import check

    config = optional_model(args)
    return asyncio.run(
        check(load_recipe(recipes, args.recipe), args.seed, args.weeks, config, args.output)
    )


def panel_command(args, recipes):
    from .panel import run_panel

    config = optional_model(args)
    return asyncio.run(
        run_panel(load_recipe(recipes, args.recipe), args.seed, args.stretch, config, args.output)
    )


def compare_panel_files(args, recipes):
    from .panel import compare_panels

    return compare_panels(read_json(args.left), read_json(args.right))
