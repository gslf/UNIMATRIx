"""Exercise the installed release wheel outside its source checkout."""

import asyncio
import json
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

import unimatrix
from unimatrix.web.server import build_app

RECIPES = [
    "standard-v4",
    "hell-v4",
    "standard-v3.1",
    "hell-v3.1",
    "standard-v3",
    "hell-v3",
    "standard-v2.1",
    "hell-v1",
]


def run(root, *args):
    command = Path(sys.prefix) / "bin" / "unimatrix"
    result = subprocess.run(
        [str(command), *args], cwd=root, capture_output=True, encoding="utf8", check=True
    )
    return result.stdout.strip()


def check_cli(root):
    release = version("unimatrix")
    assert release == unimatrix.__version__
    assert run(root, "--version") == f"unimatrix {release}"
    assert [row["id"] for row in json.loads(run(root, "recipes"))] == RECIPES
    simulation = json.loads(run(root, "simulate", "--policy", "naive", "--seed", "1"))
    assert "total" in simulation["score"]
    diagnostic = json.loads(run(root, "context-check", "--recipe", "hell-v4", "--weeks", "52"))
    assert diagnostic["complete"] and diagnostic["pairs"][0]["lag"] == 51
    preview = json.loads(run(root, "autonomous", "--recipe", "standard-v4", "--seeds", "1", "2"))
    assert preview["max_decisions"] == 160


async def check_dashboard(root):
    app = build_app(
        runs_dir=root / "runs", models_dir=root / "models", societies_dir=root / "societies"
    )
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://localhost") as client,
    ):
        for path in (
            "/",
            "/recipe-lab",
            "/society/runs/x",
            "/static/home.js",
            "/static/society-lab.js",
            "/static/society-report.js",
            "/static/society-village.js",
            "/static/security.js",
        ):
            response = await client.get(path)
            assert response.status_code == 200 and response.content, path
        recipes = await client.get("/api/polis/recipes")
        assert [row["id"] for row in recipes.json()] == RECIPES
        assert (await client.get("/api/personalities")).status_code == 200


def main():
    installed = Path(unimatrix.__file__).resolve()
    assert installed.is_relative_to(Path(sys.prefix).resolve()), installed
    with TemporaryDirectory(prefix="unimatrix-wheel-smoke-") as temporary:
        root = Path(temporary)
        check_cli(root)
        asyncio.run(check_dashboard(root))
    print(f"Installed wheel passed smoke tests on Python {sys.version.split()[0]}")


if __name__ == "__main__":
    main()
