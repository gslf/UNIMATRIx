"""One llama.cpp process at a time for autonomous comparisons of two GGUF files."""

import asyncio
import hashlib
import os
import secrets
import socket
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import httpx

from . import local_grammar
from .autonomous import PairedSteward, analyze, arm_config, schedule, study_workspace
from .core.ids import digest
from .polis.recipe import PolisRecipes
from .polis.runner import run_seed


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def configuration(weights, executable, slots, context, extend):
    """Fingerprint inputs before launching any process. Port and key are ephemeral."""
    if not 1 <= slots <= 8 or not 2048 <= context <= 262144:
        raise ValueError("use 1–8 slots and 2048–262144 context tokens per village")
    if len(weights) != 2 or not executable.is_file():
        raise ValueError("supply two local GGUFs and a llama-server executable")
    for path in weights:
        with path.open("rb") as stream:
            if stream.read(4) != b"GGUF":
                raise ValueError("expected local GGUF weights")
    settings = dict(
        adapter="gbnf-v1",
        grammar=checksum(Path(local_grammar.__file__)),
        executable=checksum(executable),
        slots=slots,
        context=context,
        extend_llama_context=extend,
        max_tokens=512,
    )
    configs = []
    for side, path in zip("AB", weights):
        sha = checksum(path)
        configs.append(
            dict(
                model=f"{side}-{sha[:16]}",
                snapshot=sha,
                model_sha256=sha,
                endpoint="http://127.0.0.1",
                backend_revision=digest(settings),
                budget_track="accounted_compute",
                context_bytes_verified=context * 8 + 24000,
                temperature=0,
                max_output_tokens=settings["max_tokens"],
                request_timeout_seconds=1800,
            )
        )
    return configs, settings


@asynccontextmanager
async def server(executable, path, config, settings, log):
    """Run only the selected local file. No external API keys, proxy or model URLs."""
    if checksum(path) != config["model_sha256"] or checksum(executable) != settings["executable"]:
        raise ValueError("weights or server changed since planning")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    endpoint = f"http://127.0.0.1:{port}"
    token = secrets.token_urlsafe(32)
    slots, context = settings["slots"], settings["context"]
    argv = [
        str(executable.resolve()),
        "-m",
        str(path.resolve()),
        "--offline",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--no-webui",
        "--no-context-shift",
        "--alias",
        config["model"],
        "--cache-ram",
        "0",
        "-np",
        str(slots),
        "-c",
        str(context * slots),
        "-fa",
        "on",
        "-t",
        "6",
        "-tb",
        "10",
    ]
    if settings["extend_llama_context"]:
        argv.extend(["--override-kv", f"llama.context_length=int:{context}"])
    env = {k: os.environ[k] for k in ("PATH", "HOME", "SYSTEMROOT", "TEMP") if k in os.environ}
    env["LLAMA_API_KEY"] = token
    with log.open("ab") as stream:
        proc = await asyncio.create_subprocess_exec(
            *argv, env=env, stdout=stream, stderr=subprocess.STDOUT
        )
        try:
            async with httpx.AsyncClient(
                base_url=endpoint,
                timeout=2,
                trust_env=False,
                headers={"Authorization": "Bearer " + token},
            ) as client:
                for _ in range(600):
                    if proc.returncode is not None:
                        raise ValueError(f"llama-server exited, see {log}")
                    try:
                        if (await client.get("/health")).is_success:
                            break
                    except httpx.HTTPError:
                        pass
                    await asyncio.sleep(0.2)
                else:
                    raise ValueError(f"llama-server unavailable, see {log}")
                yield endpoint, token
        finally:
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), 15)
                except TimeoutError:
                    proc.kill()
                    await proc.wait()


class LocalSteward(PairedSteward):
    """Send a public grammar alongside the original complete v4 messages."""

    def __init__(self, config, recipe, master, client, slot):
        super().__init__(config, recipe, master, client=client)
        self.slot = slot

    async def decide(self, observation):
        self.rules = local_grammar.grammar(observation, self.recipe)
        raw, usage = await super().decide(observation)
        usage.update(
            grammar_hash=digest(self.rules),
            response_format="gbnf",
            output_adapter="gbnf-v1",
            response_format_hash=digest(self.rules),
            prompt_hash=digest(self.render_prompt(observation)),
            timings=self.timings,
            slot=self.slot,
        )
        return raw, usage

    async def _post_http(self, body, headers, *, retry_transient):
        body.pop("response_format")
        body.update(grammar=self.rules, cache_prompt=True, id_slot=self.slot)
        result = await super()._post_http(body, headers, retry_transient=retry_transient)
        self.timings = result[0].json()["timings"]
        return result


async def collect_local(
    name,
    seeds,
    master,
    weights,
    executable,
    folder,
    *,
    slots=1,
    context=8192,
    extend=False,
    expected=None,
):
    plan = schedule(name, seeds, master)
    configs, settings = configuration(weights, executable, slots, context, extend)
    plan["arms"] = [dict(arm_config(c), local=settings) for c in configs]
    if expected is not None and expected != plan:
        raise ValueError("confirmation requires the original GGUFs, server and settings")
    recipe = PolisRecipes().get(name)
    root = Path(folder)

    async def play(index, seed, side, endpoint, token):
        config = dict(configs[side], endpoint=endpoint)
        client = httpx.AsyncClient(
            trust_env=False,
            follow_redirects=False,
            headers={"Authorization": "Bearer " + token},
            timeout=config["request_timeout_seconds"],
        )
        r = dict(recipe, seeds=[seed])
        model = LocalSteward(config, r, master, client, index)
        try:
            _, world = await run_seed(r, seed, model, root / "AB"[side] / str(seed))
            print(f"{'AB'[side]} · seed {seed} · {len(world.decisions)} decisions", file=sys.stderr)
        finally:
            await model.close()

    with study_workspace(root, plan):
        for start in range(0, len(seeds), slots):
            for side in (0, 1) if start // slots % 2 == 0 else (1, 0):
                batch = [
                    (i, s)
                    for i, s in enumerate(seeds[start : start + slots])
                    if not (root / "AB"[side] / str(s) / "report.json").is_file()
                ]
                if not batch:
                    continue
                async with server(
                    executable, weights[side], configs[side], settings, root / "server.log"
                ) as auth:
                    try:
                        async with asyncio.TaskGroup() as group:
                            for index, seed in batch:
                                group.create_task(play(index, seed, side, *auth))
                    except ExceptionGroup as errors:
                        raise ValueError(
                            f"local study interrupted, see {root / 'server.log'} "
                            f"({type(errors.exceptions[0]).__name__})"
                        ) from errors
    return analyze(root)
