"""Release invariants: the bundled recipes only, no private data, no run data in artifacts."""

import json
import os
import re
import tarfile
import tomllib
import zipfile
from pathlib import Path

import pytest

from unimatrix import __version__
from unimatrix.polis.recipe import BUNDLED, PolisRecipes, normalize

ROOT = Path(__file__).resolve().parents[1]


BUNDLED_RECIPES = [
    "standard-v4",
    "hell-v4",
    "standard-v3.1",
    "hell-v3.1",
    "standard-v3",
    "hell-v3",
    "standard-v2.1",
    "hell-v1",
]


def test_release_versions_agree():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))["project"]
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf8"))
    locked = next(p for p in lock["package"] if p["name"] == project["name"])
    assert project["version"] == locked["version"] == __version__
    assert (ROOT / "README.md").read_text(encoding="utf8").splitlines()[
        0
    ] == f"# UNIMATRIx v{__version__}"


def test_documentation_links_resolve():
    sources = [ROOT / "README.md", ROOT / "explorer/README.md", *(ROOT / "docs").rglob("*.md")]
    for source in sources:
        for url in re.findall(r"\]\(([^)\s]+)\)", source.read_text(encoding="utf8")):
            if "://" in url:
                continue
            path, _, fragment = url.partition("#")
            target = source.parent / path if path else source
            assert target.exists(), (source, url)
            if fragment and target.suffix == ".md":
                headings = re.findall(r"^#+ (.+)$", target.read_text(encoding="utf8"), re.MULTILINE)
                anchors = {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings}
                assert fragment in anchors, (source, url)


def test_only_the_default_recipes_are_bundled():
    assert sorted(p.stem for p in BUNDLED.glob("*.json")) == sorted(BUNDLED_RECIPES)
    assert list(PolisRecipes(None).all()) == BUNDLED_RECIPES


def test_repository_ships_no_run_data():
    explorer = ROOT / "explorer"
    assert not (explorer / "demo").exists()
    assert not any(explorer.rglob("*.xcdn")) or all(
        p.is_relative_to(explorer / "data") for p in explorer.rglob("*.xcdn")
    )


@pytest.mark.skipif(
    not os.environ.get("UNIMATRIX_DIST_DIR"), reason="Run after building release artifacts"
)
def test_built_artifacts_exclude_private_config_and_extra_recipes():
    directory = Path(os.environ["UNIMATRIX_DIST_DIR"])
    artifacts = [*directory.glob("*.whl"), *directory.glob("*.tar.gz")]
    assert len(artifacts) == 2
    for artifact in artifacts:
        if artifact.suffix == ".whl":
            with zipfile.ZipFile(artifact) as archive:
                entries = {n: archive.read(n) for n in archive.namelist() if not n.endswith("/")}
        else:
            with tarfile.open(artifact) as archive:
                entries = {
                    m.name.split("/", 1)[1]: archive.extractfile(m).read()
                    for m in archive
                    if m.isfile()
                }
        assert not any(
            n.startswith(("tests/", "docs/", "internal/", "config/", "runs/", "explorer/"))
            for n in entries
        )
        assert not any(
            n.endswith(
                ("-credentials.json", ".pem", ".key", "/.env", ".gguf", ".safetensors", ".xcdn")
            )
            for n in entries
        )
        recipes = {n: d for n, d in entries.items() if "/polis/recipes/" in n}
        assert {Path(n).stem for n in recipes} == set(BUNDLED_RECIPES)
        for name, data in recipes.items():
            assert normalize(json.loads(data)) == PolisRecipes(None).get(Path(name).stem)
        assert any(n.endswith("/models/personalities.json") for n in entries)
        assert not any(b"distribution-private-sentinel" in d for d in entries.values())
