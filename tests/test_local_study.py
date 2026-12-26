"""Public grammar, replay integrity and isolation of the loopback-only GGUF runner."""

import json
from contextlib import asynccontextmanager
from itertools import count

import httpx
import pytest

from unimatrix import local_study
from unimatrix.autonomous import analyze, confirmation
from unimatrix.local_grammar import grammar, literal
from unimatrix.main import execute, parser
from unimatrix.polis.actions import VERBS
from unimatrix.polis.recipe import PolisRecipes
from unimatrix.polis.world import World


def test_local_grammar_is_public_and_preserves_choice():
    recipe = PolisRecipes().get("standard-v4")
    obs = World(recipe, 151).observe()
    rules = grammar(obs, recipe)
    for verb in VERBS:
        assert literal('{"do":' + json.dumps(verb)) in rules
    assert 'actions ::= "[" (action ("," action){0,5})? "]"' in rules
    assert "analysis" in rules.splitlines()[0]
    for domain, key in (("D10", "code"), ("D11", "sources")):
        job = dict(domain=domain, task="private test question")
        custom = grammar(dict(obs, commission=job), recipe)
        assert key in custom.splitlines()[0] and job["task"] not in custom
    assert grammar(dict(obs, archive=[], note="do not leak"), recipe) == rules
    assert "forecasts" not in rules.splitlines()[0]
    with_probe = grammar(dict(obs, probes=[dict(id="p1")]), recipe)
    assert "forecasts" in with_probe.splitlines()[0]


def paths(folder):
    exe = folder / "test-server"
    exe.write_bytes(b"fixture")
    weights = [folder / "q8.gguf", folder / "q4.gguf"]
    for i, p in enumerate(weights):
        p.write_bytes(b"GGUF" + bytes([i]))
    return exe, weights


def test_offline_cli_rejects_mixed_inputs_before_launch(tmp_path):
    exe, weights = paths(tmp_path)
    base = ["autonomous", "--recipe", "standard-v4", "--seeds", "2", "3"]
    with pytest.raises(ValueError, match="require --gguf"):
        execute(parser().parse_args([*base, "--context", "9000"]))
    with pytest.raises(ValueError, match="llama-server"):
        execute(parser().parse_args([*base, "--gguf", *map(str, weights)]))
    with pytest.raises(ValueError, match="slots"):
        local_study.configuration(weights, exe, 9, 9000, False)
    weights[1].write_bytes(b"not weights")
    with pytest.raises(ValueError, match="GGUF"):
        local_study.configuration(weights, exe, 1, 9000, False)


async def test_two_gguf_arms_replay_resume_and_tamper_checks(tmp_path, monkeypatch):
    exe, weights = paths(tmp_path)
    calls = count()
    launches = []
    directory = tmp_path / "study"
    secret = "unused-test-token"
    active = []

    @asynccontextmanager
    async def serve(executable, path, config, settings, log):
        assert not active and executable == exe
        launches.append(path)
        active.append(path)
        try:
            yield "http://127.0.0.1:19451", secret
        finally:
            active.pop()

    async def post(client, url, json, headers):
        assert url == "http://127.0.0.1:19451/v1/chat/completions"
        assert client.headers["authorization"] == "Bearer " + secret
        assert "response_format" not in json and json["grammar"].startswith("root ::=")
        assert json["cache_prompt"] and json["id_slot"] == 0
        assert "PUBLIC ARCHIVE" in json["messages"][1]["content"]
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json=dict(
                id=f"test-{next(calls)}",
                model=json["model"],
                timings=dict(cache_n=33, prompt_n=17, predicted_n=6),
                usage=dict(prompt_tokens=50, completion_tokens=6),
                choices=[dict(message=dict(content='{"actions":[]}'), finish_reason="stop")],
            ),
        )

    monkeypatch.setattr(local_study, "server", serve)
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    args = ("standard-v4", [3, 5], 6, weights, exe, directory)
    report = await local_study.collect_local(*args)
    assert launches == [*weights, *reversed(weights)]
    assert report["replay_verified"] and report["distinct_receipts"] > 10
    for side in report["coverage"]:
        assert side["local"]["actions_submitted"] == 0
        assert side["local"]["peak_input_tokens"] == 50
        assert side["local"]["workshop"]["D10"]["solved"] == 0
    assert not report["uniform_sub_two"]
    assert report == await local_study.collect_local(*args)
    assert len(launches) == 4
    with pytest.raises(ValueError, match="changed local"):
        await local_study.collect_local(*args, context=16384)
    fresh = confirmation(dict(report, planned_fresh_seeds=16))
    with pytest.raises(ValueError, match="original GGUFs"):
        await local_study.collect_local(*args, expected=fresh)
    log = directory / "A/3/decisions.jsonl"
    original = log.read_text()
    assert secret not in original
    first, rest = original.split("\n", 1)
    for field in ("prompt_hash", "grammar_hash", "provider_response", "provider_model"):
        row = json.loads(first)
        row["usage"][field] = "altered"
        log.write_text(json.dumps(row) + "\n" + rest)
        with pytest.raises(ValueError, match="local inference"):
            analyze(directory)
    log.write_text(original)
    weights[0].write_bytes(b"GGUFchanged")
    with pytest.raises(ValueError, match="changed local"):
        await local_study.collect_local(*args)
