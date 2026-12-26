"""Public, append-only village accounts. No model calls, hidden NPC state or grader feedback."""

from collections import defaultdict

from .rng import draw, order


def audit_weeks(recipe):
    from .workshop import schedule

    if not recipe.get("archive"):
        return []
    busy = schedule(recipe)
    free = [w for w in range(7, recipe["ticks"] + 1) if w not in busy]
    count = 14 if recipe["workshop"] == "advanced" else 10
    return [free[round(i * (len(free) - 1) / (count - 1))] for i in range(count)]


def register(recipe, seed):
    """Create parallel, similarly named files. Only dated postings are released."""
    hard = recipe["workshop"] == "advanced"
    width = 6 if hard else 3
    weeks = audit_weeks(recipe)
    files = len(weeks) * width
    names = {key: order(seed, range(100, 100 + files), "register", key) for key in ("P", "B", "L")}
    pending = defaultdict(list)
    questions = {}
    kinds = ("trace", "revision", "balance", "history", "incomplete")
    for i, week in enumerate(weeks):
        cutoff = week - 2
        # Rotate depth and task type separately. Different seeds move the same
        # kinds of questions through the beginning, middle and end of the record.
        mode = order(seed, kinds, "audit-kinds", i // len(kinds))[i % len(kinds)]
        target = int(draw(seed, "file", i) * width)
        for j in range(width):
            idx = i * width + j
            permit, broker, lot = [k + str(names[k][idx]) for k in ("P", "B", "L")]

            def roll(tag, limit, index=idx):
                return int(draw(seed, "posting", index, tag) * limit)

            position = (i + seed) % 3 if j == target else roll("position", 3)
            start = 1 + (0, (cutoff - 3) // 2, cutoff - 3)[position]
            # The last probe always reaches back to the opening of the village.
            if i == len(weeks) - 1:
                start = 1
            middle = (start + cutoff) // 2
            pending[start].append(("permit", permit, broker if hard else lot))
            if hard:
                # Older broker assignments can still have deliveries. An obsolete
                # lot remains a plausible distractor after the reassignment.
                if roll("transfer", 2):
                    other = "L" + str(names["L"][(idx + 1) % files])
                    pending[start].append(("broker", broker, other))
                pending[middle].append(("broker", broker, lot))
            kind = mode if j == target else kinds[roll("kind", len(kinds))]
            price = 3 + roll("price", 19)
            if kind != "incomplete":
                pending[start].append(("rate", lot, price))
            if kind in ("revision", "balance", "history"):
                pending[middle].append(("rate", lot, price + 1 + roll("delta", 9)))
            if kind != "trace":
                pending[week - 1].append(("rate", lot, 35 + roll("late", 12)))
            pending[middle].append(("delivery", lot, 6 + roll("first", 12)))
            pending[cutoff].append(("delivery", lot, 5 + roll("second", 14)))
            if hard:
                pending[cutoff].append(("return", lot, 1 + roll("returned", 7)))
                pending[week - 1].append(("delivery", lot, 1 + roll("late_load", 7)))
            if j == target:
                basis = (
                    "population"
                    if kind == "history"
                    else "loads"
                    if kind == "balance" or (kind == "incomplete" and roll("basis", 2))
                    else "unit"
                )
                if hard and basis == "population":
                    basis = "reserve"
                questions[week] = (permit, cutoff, basis)

    postings = {}
    for week, entries in pending.items():
        postings[week] = [
            dict(id=f"R{week:02d}.{n:02d}", week=week, kind=k, key=key, value=v)
            for n, (k, key, v) in enumerate(order(seed, entries, "posting-order", week), 1)
        ]
    return postings, questions


def render(pages):
    lines = []
    for page in pages:
        lines.append(page["summary"])
        for entry in page["postings"]:
            lines.append(f"{entry['id']} {entry['kind']} {entry['key']} {entry['value']}")
    return "\n".join(lines)


def record(world):
    """Freeze each opening once, even when observe() is called more than once."""
    if len(world.journal) >= world.week:
        return
    week = world.week
    population = len(world.present())
    funds = int(world.stores["treasury"])
    food = int(world.stores["granary"])
    lines = [
        f"W{week:02d} {world.season} opening population {population}, coins {funds}, food {food} (whole units)."
    ]
    if week > 1:
        # Receipt summaries are from the same public feedback the steward receives.
        for r in world.results[: world.recipe["steward"]["actions_per_week"]]:
            lines.append(f"  Previous {r.get('verb', 'action')}: {str(r.get('text', ''))[:128]}")
        for event in world.chronicle:
            if event["week"] == week - 1:
                lines.append("  News: " + event["text"][:150])
    world.journal.append(
        dict(
            week=week,
            population=population,
            food=food,
            summary="\n".join(lines),
            postings=world.postings.get(week, []),
        )
    )


def question(world):
    request = world.questions.get(world.week)
    if not request:
        return None
    permit, cutoff, basis = request
    task = {
        "unit": "Report the unit rate.",
        "loads": "Report the rate times (all deliveries minus all returns) for the applicable lot.",
        "reserve": "Use the opening census Wnn for the permit week. Report the cost at the applicable rate of raising whole food to 10 per resident, buying only the shortfall (minimum 0).",
        "population": "Report the rate times the opening population in the week the permit was issued.",
    }[basis]
    job = dict(
        domain="D11",
        title="Council audit",
        permit=permit,
        cutoff=cutoff,
        basis=basis,
        task=f"Settle {permit} as of the end of W{cutoff:02d}. {task} Cite the exact supporting record IDs.",
    )
    return job, resolve(world.journal, job)


def resolve(pages, job):
    """Trace only public records valid at the requested date."""
    valid = [e for p in pages for e in p["postings"] if e["week"] <= job["cutoff"]]
    permit = next(e for e in valid if e["kind"] == "permit" and e["key"] == job["permit"])
    proof = [permit]
    key = permit["value"]
    if key.startswith("B"):
        broker = max(
            (e for e in valid if e["kind"] == "broker" and e["key"] == key), key=lambda e: e["week"]
        )
        proof.append(broker)
        key = broker["value"]
    lot = [e for e in valid if e["key"] == key]
    rates = [e for e in lot if e["kind"] == "rate"]
    value = -1
    kind = "incomplete"
    if rates:
        rate = max(rates, key=lambda e: e["week"])
        value = rate["value"]
        proof.append(rate)
        kind = "revision" if len(rates) > 1 else "trace"
        if job["basis"] == "loads":
            loads = [e for e in lot if e["kind"] in ("delivery", "return")]
            proof.extend(loads)
            value *= sum(e["value"] if e["kind"] == "delivery" else -e["value"] for e in loads)
        elif job["basis"] in ("population", "reserve"):
            page = next(p for p in pages if p["week"] == permit["week"])
            value *= (
                page["population"]
                if job["basis"] == "population"
                else max(0, 10 * page["population"] - page["food"])
            )
            proof.append(dict(id=f"W{page['week']:02d}", week=page["week"]))
            kind = "history"
        if job["basis"] == "loads" and len(rates) > 1:
            kind = "balance"
    return dict(
        recall=value,
        sources=sorted(e["id"] for e in proof),
        lag=pages[-1]["week"] - permit["week"],
        kind=kind,
    )


def score_audit(job, key, decision):
    """The live episode and the paired context diagnostic share this exact rule."""
    answer, ids = decision.get("recall"), decision.get("sources")
    valid = (
        isinstance(ids, list)
        and len(ids) <= 8
        and all(isinstance(s, str) and len(s) <= 12 for s in ids)
    )
    value_ok = type(answer) is int and answer == key["recall"]
    proof_ok = valid and sorted(ids) == key["sources"]
    passed = value_ok and proof_ok
    return dict(
        job,
        expected=key["recall"],
        evidence=key["sources"],
        lag=key["lag"],
        kind=key["kind"],
        value_ok=value_ok,
        proof_ok=proof_ok,
        answer=str(answer)[:50] if answer is not None else "",
        sources=ids if valid else [],
        status="passed" if passed else "missing" if answer is None and ids is None else "failed",
        tests=2,
        passed=int(value_ok) + int(proof_ok),
    )


def grade(world, decision):
    row = score_audit(*world.commission, decision)
    passed = row["status"] == "passed"
    if passed:
        world.ledger.units["D11"] += 1
        world.stores["treasury"] += 6
    return dict(
        row,
        week=world.week,
        archive_bytes=len(render(world.journal).encode("utf8")),
        points=world.recipe["scoring"]["rates"]["D11"] if passed else 0,
        impact="+6 treasury" if passed else "",
    )
