"""Offline GRU and multilabel policy checks from public weekly briefings."""

import argparse
import gzip
import json
import zlib
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from statistics import fmean

from unimatrix.core.ids import digest
from unimatrix.polis.actions import parse_decision
from unimatrix.polis.briefing import render
from unimatrix.polis.recipe import PolisRecipes
from unimatrix.polis.report import build_report
from unimatrix.polis.runner import engine_fingerprint
from unimatrix.polis.simulate import run
from unimatrix.polis.world import World

D = 4096


def features(obs, multilabel=False):
    import numpy as np

    text = render(obs)
    archive, _, body = text.partition("END ARCHIVE · Current briefing follows")
    current, _, job = body.partition("WORKSHOP ·")
    m = np.zeros(D, np.float32)
    # Signed hashed bags for dated records, current public lines and the current question.
    weights = (0.2, 1.0, 1.0) if multilabel else (0.28, 1.0, 1.2)
    for i, (section, weight) in enumerate(zip((archive, current, job), weights)):
        if not section:
            continue
        words = section.lower().split()
        grams = words + [a + " " + b for a, b in zip(words, words[1:])]
        h = np.array([zlib.crc32(g.encode(), i) for g in grams], dtype=np.uint32)
        vec = np.bincount(h % (D), weights=np.where(h >> 31, 1.0, -1.0), minlength=D).astype(
            np.float32
        )
        np.clip(vec, -2, 2, out=vec)
        m += weight * vec / max(1, np.linalg.norm(vec))
    if multilabel:
        m = np.pad(m, (0, 64))
        m[D + obs["week"]] = 0.5
    return m


class Decoder:
    def __init__(self, root, bits):
        import numpy as np

        with np.load(root / "weights.npz") as f:
            self.params = {k: f[k] for k in f}
        w = self.params
        if bits != 32:
            levels = 2 ** (bits - 1) - 1
            for k, v in w.items():
                if v.ndim == 2:
                    scale = np.maximum(1e-10, np.max(np.abs(v), axis=1, keepdims=True)) / levels
                    w[k] = np.clip(np.rint(v / scale), -levels, levels).astype(np.int8) * scale
        self.tokens = json.loads((root / "words.json").read_text())
        if "0.weight" in w:
            return
        self.words = w["emb.weight"] @ w["rnn.weight_ih_l0"][:, :32].T + w["rnn.bias_ih_l0"]

    def classify(self, obs):
        import numpy as np

        w = self.params
        h = np.maximum(0, w["0.weight"] @ features(obs, True) + w["0.bias"])
        logits = w["2.weight"] @ h + w["2.bias"]
        answer = {"actions": []}
        for i in np.argsort(-logits):
            key, value = self.tokens[i]
            if key == "actions":
                if len(answer[key]) < obs["actions_per_week"]:
                    answer[key].append(value)
            elif key not in answer and logits[i] > 0:
                answer[key] = value
        return json.dumps(answer, separators=(",", ":"))

    def generate(self, obs):
        import numpy as np

        w = self.params
        if "0.weight" in w:
            return self.classify(obs)
        h = np.tanh(w["context.weight"] @ features(obs) + w["context.bias"])
        common = w["rnn.weight_ih_l0"][:, 32:] @ h
        t = 1
        answer = []
        for _ in range(320):
            x = common + self.words[t]
            y = w["rnn.weight_hh_l0"] @ h + w["rnn.bias_hh_l0"]
            rz = 1 / (1 + np.exp(-np.clip(x[:192] + y[:192], -60.0, 60.0)))
            proposal = np.tanh(x[192:] + rz[:96] * y[192:])
            h = proposal + rz[96:] * (h - proposal)
            t = int((w["out.weight"] @ h + w["out.bias"]).argmax())
            if t <= 2:
                break
            answer.append(self.tokens[t])
        return "".join(answer)


@lru_cache
def recipe(k):
    return PolisRecipes().get(k)


@lru_cache
def model(root, bits):
    return Decoder(root, bits)


def play(task):
    root, k, s, bits, folder = task
    w = World(recipe(k), s)
    path = folder / k / str(bits) / f"{s}.json.gz"
    if root is None:
        with gzip.open(path, "rt") as stream:
            recorded = json.load(stream)
    else:
        agent = model(root, bits)
    logs = []
    errors = 0
    while not w.done:
        o = w.observe()
        if o is None:
            break
        if root is None:
            if len(logs) >= len(recorded):
                raise ValueError("incomplete weekly log")
            week, observation, a = recorded[len(logs)]
            if week != w.week or observation != digest(o):
                raise ValueError("weekly replay diverged")
        else:
            a = agent.generate(o)
        d, e = parse_decision(a)
        errors += bool(e)
        logs.append([w.week, digest(o), a])
        w.step(d, a, e)
    r = build_report(w)
    sc = r["score"]
    if not w.done:
        raise ValueError("unfinished village")
    if root is None:
        if logs != recorded:
            raise ValueError("extra weekly decisions")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(path, "wt", compresslevel=2) as stream:
            json.dump(logs, stream, separators=(",", ":"))
    return dict(
        seed=s,
        bits=bits,
        collapsed=bool(sc["collapsed"]),
        survived=sc["survived_weeks"],
        total=sc["total"],
        penalty=sc["penalty"],
        domains={k: v["points"] for k, v in sc["domains"].items()},
        calls=len(logs),
        parse_errors=errors,
        actions_done=r["action_audit"]["done"],
    )


def collect(checkpoint, name, first, count, folder, workers):
    """Run the same checkpoint in three precisions without network access or a teacher."""
    if first < 0 or count < 2 or first + count > 2**31 or workers < 1:
        raise ValueError("invalid study size")
    folder.mkdir(parents=True, exist_ok=False)
    params = {
        f: sha256((checkpoint / f).read_bytes()).hexdigest() for f in ("weights.npz", "words.json")
    }
    plan = dict(
        engine=engine_fingerprint(),
        recipe=name,
        checkpoint=params,
        first=first,
        count=count,
        bits=[32, 8, 4],
    )
    (folder / "plan.json").write_text(json.dumps(plan))
    tasks = [
        (checkpoint, name, s, b, folder) for s in range(first, first + count) for b in plan["bits"]
    ]
    if workers == 1:
        rows = list(map(play, tasks))
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            rows = list(pool.map(play, tasks, chunksize=3))
    (folder / (name + ".json")).write_text(json.dumps(rows))


def replay_block(task):
    folder, name, seed = task
    rows = [play((None, name, seed, bits, folder)) for bits in (32, 8, 4)]
    return rows, run(recipe(name), seed).ledger.final["total"]


def verify(folder, workers):
    from unimatrix.total_resolution import total_power

    plan = json.loads((folder / "plan.json").read_text())
    if plan["engine"] != engine_fingerprint() or plan["bits"] != [32, 8, 4]:
        raise ValueError("incompatible study")
    name = plan["recipe"]
    seeds = range(plan["first"], plan["first"] + plan["count"])
    tasks = [(folder, name, seed) for seed in seeds]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(replay_block, tasks, chunksize=3))
    expected = json.loads((folder / (name + ".json")).read_text())
    if [r for rows, _ in results for r in rows] != expected:
        raise ValueError("inconsistent scores")
    expert = fmean(value for _, value in results)
    return dict(
        plan=plan,
        replay_verified=True,
        completed={
            b: sum(not r["collapsed"] for r in expected if r["bits"] == b) for b in plan["bits"]
        },
        comparisons={
            bits: total_power(
                [(rows[0]["total"], rows[i]["total"]) for rows, _ in results], expert_mean=expert
            )
            for i, bits in enumerate((8, 4), 1)
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--checkpoint", type=Path)
    group.add_argument("--verify", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--recipe", choices=["standard-v4", "hell-v4"])
    parser.add_argument("--first", type=int, default=9200000)
    parser.add_argument("--count", type=int, default=512)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.verify:
        print(json.dumps(verify(args.output, args.workers), indent=2))
    elif not args.recipe:
        parser.error("--checkpoint requires --recipe")
    else:
        collect(args.checkpoint, args.recipe, args.first, args.count, args.output, args.workers)
