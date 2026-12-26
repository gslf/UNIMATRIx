"""Use the viewer's real grouping code. No network or browser dependency."""

import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(not shutil.which("node"), reason="Node required")
def test_repeat_groups_and_legacy_entries():
    subprocess.run(
        [
            "node",
            "-e",
            """
const assert = require("node:assert/strict");
global.window = global;
global.document = {readyState: "loading", addEventListener() {}};
global.ExplorerData = {store: {}};
global.ExplorerUI = {isNum: Number.isFinite};
require("./explorer.js");
const rows = window.ExplorerApp.boardRows;
const a = {id:"a", revision:"v", engine:"e", candidate:"c", kind:"model", scoringRule:"r",
  seeds:2, seedScores:{1:1, 2:5}, total:3, domains:{D9:2}, workshop:{D9:{solved:1, offered:2}},
  collapsed:1, usage:{calls:24, parse_errors:2}};
const b = {...a, id:"b", total:5, seedScores:{1:5, 2:5}, collapsed:0};
const recipe = {entries:[a,b]};
const result = rows(recipe,"v","mean");
assert.equal(result.length, 1);
const e = result[0].entry;
assert.equal(e.total, 4);
assert.equal(e.dispersion.repeatSD, Math.sqrt(2));
assert.deepEqual(e.seedScores, {1:3, 2:5});
assert.equal(e.seeds, 4);
assert.equal(e.collapsed, 1);
assert.deepEqual(e.usage, {calls:48, parse_errors:4});
assert.equal(e.workshop.D9.offered, 4);
const audit = {...a, domains:{D11:300}, workshop:{D11:{scheduled:30,offered:11,solved:9,long_offered:1,long_solved:0}}};
const later = {...audit, id:"d", domains:{D11:500}, workshop:{D11:{scheduled:30,offered:23,solved:15,long_offered:5,long_solved:3}}};
const grouped = rows({entries:[audit,later]}, "v", "mean")[0].entry;
assert.equal(grouped.domains.D11,400);
assert.deepEqual(grouped.workshop.D11, {scheduled:60,offered:34,solved:24,long_offered:6,long_solved:3});
assert.equal(rows(recipe,"v","latest")[0].entry.id, "a");
assert.equal(rows(recipe,"v","all").length, 2);
for (const variant of [{engine:""}, {engine:"other"}, {scoringRule:"other"},
    {candidate:"other"}, {seedScores:{3:1, 4:5}}]) {
  assert.equal(rows({entries:[a,{...b,...variant}]},"v","mean").length,2);
}
assert.equal(rows(recipe,"unknown","mean").length,0);
const quants = {entries:[{...a,card:{quantization:"fp32"}},{...b,card:{quantization:"fp8"}}]};
for (const mode of ["mean","latest"]) assert.equal(rows(quants,"v",mode).length,2);
const fragile = window.ExplorerApp.fragileLead;
assert.equal(fragile([{entry:b}, {entry:a}]), true);
assert.equal(fragile([{entry:b}, {entry:{...a,seedScores:{1:1,2:4}}}]), false);
assert.equal(fragile([{entry:b}, {entry:{...a,engine:"other"}}]), false);
""",
        ],
        cwd=Path(__file__).resolve().parents[1] / "explorer",
        check=True,
    )
