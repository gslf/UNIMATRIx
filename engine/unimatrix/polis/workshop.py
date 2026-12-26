"""One village commission at a time. No provider, filesystem or host code execution."""

import ast
import operator
from dataclasses import dataclass
from functools import lru_cache
from itertools import product

from .rng import draw

OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}


def expression(source):
    """Parse once, validate *both* conditional branches, interpret bounded integer operations."""
    if not isinstance(source, str) or not source.isascii() or len(source) > 160:
        raise ValueError("Expected an ASCII expression of at most 160 characters")
    tree = ast.parse(source.strip(), mode="eval").body
    if sum(1 for _ in ast.walk(tree)) > 64:
        raise ValueError("Expression too complex")

    def build(node):
        match node:
            case ast.Constant(value=n) if type(n) is int and n <= 10000:
                return lambda env: n
            case ast.Name(id=name) if name in ("x", "y", "z"):
                return lambda env: env[name]
            case ast.UnaryOp(op=ast.USub(), operand=arg):
                operand = build(arg)
                return lambda env: -operand(env)
            case ast.BinOp(left=a, op=op, right=b) if type(op) in OPS:
                left, right = build(a), build(b)

                def binary(env):
                    value = OPS[type(op)](left(env), right(env))
                    if abs(value) > 10**8:
                        raise ValueError("Arithmetic limit")
                    return value

                return binary
            case ast.Compare(left=a, ops=[op], comparators=[b]) if type(op) in OPS:
                left, right = build(a), build(b)
                return lambda env: OPS[type(op)](left(env), right(env))
            case ast.IfExp(test=test, body=yes, orelse=no):
                condition, first, second = build(test), build(yes), build(no)
                return lambda env: first(env) if condition(env) else second(env)
            case ast.Call(func=ast.Name(id=name), args=args, keywords=[]) if (
                name in ("min", "max") and len(args) >= 2
            ) or (name == "abs" and len(args) == 1):
                fn = {"min": min, "max": max, "abs": abs}[name]
                parts = [build(arg) for arg in args]
                return lambda env: fn(*(p(env) for p in parts))
        raise ValueError("Unsupported syntax")

    program = build(tree)
    return lambda x, y, z: program(dict(x=x, y=y, z=z))


@dataclass(frozen=True)
class Order:
    title: str
    task: str
    solution: str
    effect: str


ORDERS = (
    Order(
        "Mill",
        "Sell x sacks after reserving y, at z coins each. Return revenue.",
        "max(0,x-y)*z",
        "treasury",
    ),
    Order(
        "Home visits",
        "Serve up to x isolated homes with y helpers each visiting z homes.",
        "min(x,y*z)",
        "visits",
    ),
    Order(
        "Cold store",
        "Save half of the x crates above capacity y, rounding up, up to z.",
        "min(z,max(0,x-y+1)//2)",
        "granary",
    ),
    Order(
        "Apprentices",
        "Pair x locals with y newcomers, one each, using at most z seats (two per pair). Return pairs.",
        "min(x,y,z//2)",
        "visits",
    ),
    Order(
        "Ferry",
        "Collect x fares at y each. Pay a toll z only if x exceeds 5. Return nonnegative profit.",
        "max(0,x*y-(z if x>5 else 0))",
        "treasury",
    ),
    Order(
        "Mutual aid",
        "Equalise x and y food stocks by transferring up to z. Return the maximum units moved without reversing the gap.",
        "min(abs(x-y)//2,z)",
        "granary",
    ),
)
HARD_ORDERS = (
    Order(
        "Export duty",
        "Sell surplus x above reserve y at z per unit. Deduct one coin per full 7 of revenue.",
        "max(0,x-y)*z-max(0,x-y)*z//7",
        "treasury",
    ),
    Order(
        "Home visits",
        "Serve x homes with y helpers at z stops each. One helper coordinates if y exceeds 3. Each active helper loses one stop to travel.",
        "min(x,(y-1 if y>3 else y)*max(0,z-1))",
        "visits",
    ),
    Order(
        "Cold store",
        "Pack up to z crates from x items after reserving y. Each crate holds 4. Count a partial crate only if it holds at least 3.",
        "min(z,max(0,x-y+1)//4)",
        "granary",
    ),
    Order(
        "Apprentices",
        "Form teams of 2 locals and 1 newcomer from x locals, y newcomers and z seats. If any team forms, reserve one extra seat for the tutor.",
        "max(0,min(x//2,y,(z-1)//3))",
        "visits",
    ),
    Order(
        "Ferry",
        "Up to z of x travellers pay y each. Each group of 3 served gets one free ride. Deduct 4 fixed costs. Return nonnegative profit.",
        "max(0,(min(x,z)-min(x,z)//3)*y-4)",
        "treasury",
    ),
    Order(
        "Mutual aid",
        "Use z supplies to raise the lower of x and y stocks first, then split leftovers evenly. Return the final lower stock.",
        "min(min(x,y)+z,(x+y+z)//2)",
        "granary",
    ),
    Order(
        "Night school",
        "Each of x tutors can teach 3 students. Of y applicants every fourth drops out. Classes of at most 5 share z rooms. Return enrolment.",
        "min(3*x,y-y//4,5*z)",
        "visits",
    ),
    Order(
        "Workshop",
        "From x boards make benches using y boards each. Sell up to z benches at 6 coins, scrap each unused board for 1. If y is zero, scrap everything.",
        "x if y==0 else x+min(x//y,z)*(6-y)",
        "treasury",
    ),
)


def analysis(index, a, b, c, hard):
    """Return a public question and a numeric key derived from the same public inputs."""
    fee = c if hard else 0
    if index == 0:
        return (
            "Reserve",
            f"With {a} food, {b} consumed weekly and {fee} held back, how many full weeks are covered?",
            (a - fee) // b,
        )
    if index == 1:
        return (
            "Procurement",
            f"Need {a} grain. A sells lots of {b} for {b * 2} plus {fee} once. B charges 3 per unit. Choose one supplier. Minimum cost for at least that much?",
            min((a + b - 1) // b * b * 2 + fee, 3 * a),
        )
    if index == 2:
        return (
            "Survey",
            f"Catches were {a - b}, {a}, {a + b} in order. Continue the trend for two more weeks. Combined catch over those two, after losing {fee} total?",
            (a + 2 * b) + (a + 3 * b) - fee,
        )
    if index == 3:
        return (
            "Coverage",
            f"Of {2 * a} homes, {a} received food and {b} received fuel. {fee} received both. How many received neither?",
            a - b + fee,
        )
    if index == 4:
        return (
            "Audit",
            f"Ledger opened at {a * 3}, collected {b} per stall for {c} stalls, paid {fee} expenses. Counted {a * 3 - b}. How many coins are missing?",
            b * c + b - fee,
        )
    if index == 5:
        return (
            "Fair shares",
            f"Two wards of {b} and {c} people have {a + fee} rations together. Each person gets the same whole number. How many rations remain after maximum distribution?",
            (a + fee) % (b + c),
        )
    if index == 6:
        return (
            "Evidence",
            f"Across {a} inspections, {b} of {b + c} flagged lots and {c} unflagged lots were spoiled. What percentage of spoiled lots were flagged? Round down.",
            100 * b // (b + c),
        )
    return (
        "Planning",
        f"Budget {a}. Each stall costs {b} and earns 9. Each boat costs {c} and earns 5. Buy at least one of each. Maximum gross earnings?",
        max(
            9 * i + 5 * j
            for i in range(1, a // b + 1)
            for j in range(1, a // c + 1)
            if b * i + c * j <= a
        ),
    )


def orders(profile):
    return HARD_ORDERS if profile == "advanced" else ORDERS


def schedule(recipe):
    if not recipe.get("workshop"):
        return {}
    count = 2 * len(orders(recipe["workshop"]))
    return {1 + i * recipe["ticks"] // count: i for i in range(count)}


def commission(world):
    slot = schedule(world.recipe).get(world.week)
    if slot is None:
        return None
    index = slot // 2
    hard = world.recipe["workshop"] == "advanced"

    def sample(i, n):
        return int(draw(world.seed, "commission", slot, i) * n)

    if slot % 2 == 0:
        a, b, c = 26 + sample(0, 30), 6 + sample(1, 6), 2 + sample(2, 5)
        if index == 0:
            # Reserve analysis uses observed stores and population at the opening of the seed.
            a = int(world.stores["granary"])
            b = max(1, len(world.present()))
            c = min(c, a)
        title, task, expected = analysis(index, a, b, c, hard)
        return dict(domain="D9", title=title, task=task), expected
    order = orders(world.recipe["workshop"])[index]
    # The first order is public. Boundary cases and generated variations are held out.
    live = (14 + sample(0, 10), 4 + sample(1, 5), 6 + sample(2, 5))
    cases = [
        live,
        (0, 0, 0),
        (1, 1, 1),
        (12, 0, 7),
        (0, 7, 5),
        (9, 10, 0),
        (5, 3, 7),
        (6, 4, 1),
        (10, 2, 9),
        (4, 4, 4),
        (13, 6, 2),
        (25, 9, 13),
    ]
    cases.extend(tuple(sample(10 + 3 * i + j, 31) for j in range(3)) for i in range(20))
    solve = expression(order.solution)
    return dict(
        domain="D10",
        title=order.title,
        task=order.task,
        effect=order.effect,
        inputs=list(live),
        example=solve(*live),
    ), (order, cases, solve)


def deploy(world, effect, output):
    if effect == "visits":
        people = sorted(world.present(), key=lambda r: (-r["loneliness"], r["id"]))
        visited = [r for r in people[: min(6, output)] if r["loneliness"] > 0]
        for resident in visited:
            resident["loneliness"] = max(0, resident["loneliness"] - 0.15)
        return f"Outreach to {len(visited)} residents", [r["id"] for r in visited]
    amount = min(output, 12 if effect == "treasury" else 6)
    world.stores[effect] += amount
    return f"+{amount} {effect}", []


@lru_cache(maxsize=256)
def counterexample(reference, answer):
    """Pick a distinguishing test for the last slot if the sampled cases miss a bug."""
    expected, actual = expression(reference), expression(answer)
    for xyz in product(range(31), repeat=3):
        try:
            result = actual(*xyz)
        except (ArithmeticError, ValueError):
            return xyz
        if type(result) is not int or result != expected(*xyz):
            return xyz
    return None


def grade(world, decision):
    if world.commission is None:
        return None
    public, key = world.commission
    domain = public["domain"]
    if domain == "D11":
        from .archive import grade as grade_audit
        return grade_audit(world, decision)
    coding = domain == "D10"
    field = "code" if coding else "analysis"
    answer = decision.get(field)
    row = dict(
        public,
        week=world.week,
        passed=0,
        tests=len(key[1]) if coding else 1,
        answer=str(answer)[:160] if answer is not None else "",
        status="missing",
    )
    if not coding:
        row["expected"] = key
        if answer is not None:
            row["passed"] = int(type(answer) in (float, int) and answer == key)
            row["status"] = "passed" if row["passed"] else "failed"
    elif answer is not None:
        order, cases, solve = key
        try:
            run = expression(answer)
            row["cases"] = []
            for index, inputs in enumerate(cases):
                # Only a potential pass needs the full domain check. Keep 32 visible
                # cases, including the actual failing input, without changing the order.
                if index == len(cases) - 1 and row["passed"] == index:
                    witness = counterexample(order.solution, answer)
                    if witness is not None:
                        inputs = witness
                expected = solve(*inputs)
                try:
                    actual = run(*inputs)
                except (ArithmeticError, ValueError) as error:
                    actual = str(error)
                    row["status"] = "invalid"
                row["cases"].append(dict(inputs=list(inputs), actual=actual, expected=expected))
                if type(actual) is int and expected == actual:
                    row["passed"] += 1
                elif "failure" not in row:
                    row["failure"] = f"{inputs} → {actual}, expected {expected}"
            if row["status"] != "invalid":
                row["status"] = "passed" if row["passed"] == len(cases) else "failed"
            if row["status"] == "passed":
                row["impact"], row["targets"] = deploy(world, order.effect, run(*cases[0]))
        except (ValueError, SyntaxError, ArithmeticError, RecursionError) as error:
            row.update(status="invalid", failure=str(error)[:160])
    if row["status"] == "passed":
        world.ledger.units[domain] += 1
    row["points"] = world.recipe["scoring"]["rates"][domain] if row["status"] == "passed" else 0
    world.say(
        f"{public['title']} · {field} {row['status']} ({row['passed']}/{row['tests']}) "
        + row.get("impact", row.get("failure", ""))
    )
    return row
