# UNIMATRIx Explorer

The Explorer is a static viewer for [xCDN](https://github.com/gslf/xCDN) model runs.
It groups results by society and recipe revision. Filter model cards, compare scores and
replay each decision. The viewer runs independently of the Python dashboard.

## Open a run

From the repository root, serve the Explorer on loopback.

```bash
python3 -m http.server --directory explorer --bind 127.0.0.1 8090
```

Open [the leaderboard](http://127.0.0.1:8090). It reads `data/index.xcdn` and fetches each
run on demand. With no index, choose **Open files** or drop a run file or folder onto
the page. Local files stay in the browser.

## Export model runs

The engine exports completed model runs automatically. Use `--explorer-dir` to change
the default destination, or run `uv run unimatrix export` to refresh earlier results.
Scripted references serve as calibration points. The leaderboard only lists model runs.

Each export writes `data/runs/<run>.xcdn` and `data/entries/<run>.xcdn`, regenerates
`data/index.xcdn` (the concatenation of the entries) and refreshes `vendor/village.js`.

### Update runs scored under the old collapse rule

```bash
uv run unimatrix rescore --run <run-id> --explorer-dir explorer
```

Omit `--run` to update all completed runs. The command recovers each seed's final score from
its recorded domain points, updates the seed reports, combined report, leaderboard and xCDN
export, and refreshes the numeric calibration comparisons. It does not call the model or replay its decisions.
Original JSON files are kept under `runs/<run-id>/score-backup-before-accumulated-collapse-10pct-v2/`.
Repeating the command is safe. `unimatrix export` also applies this migration before exporting.
Collapse week/cause, domain values, frames, decisions and completion timestamps are preserved;
`earned` is the sum of gross domain points. Each collapsed seed loses 10%, recorded in
`penalty`; `total = earned - penalty`.
The run score is the mean of those final seed scores. The final replay HUD and chart use the
recorded final score; domain charts preserve gross points. Prompt hashes, engine fingerprints
and constrained-output settings identify the historical protocol without changing it.

### Publish via FTP

1. Export the experiment with `uv run unimatrix export --run <run-id> --explorer-dir explorer`.
2. Upload the **contents** of `explorer/` to the public folder chosen for the Explorer, keeping
   this structure (the Python application is not needed on the server):

   ```text
   index.html
   explorer.css
   data.js
   ui.js
   explorer.js
   replay.js
   vendor/
     xcdn.js
     xcdn-LICENSE
     village.js
   data/
     index.xcdn
     entries/<run-id>.xcdn
     runs/<run-id>.xcdn
   ```

3. For an existing installation, replace the updated JavaScript/CSS as well as the run data:
   the old JavaScript explicitly displayed zero for collapsed runs. Upload `data/index.xcdn`
   **last**, after the run files, so the leaderboard never points to a file still being uploaded.
4. Open the public Explorer folder. A direct experiment link is
   `<explorer-url>/#/run/<run-id>`; append `?seed=1&week=52` to start at that frame.
   Refresh the browser cache if it still shows the old score.

`data/index.xcdn` lists all runs to show: uploading a run file alone does not add it to the
leaderboard. If the server contains runs absent locally, download its `data/` folder before
exporting so rebuilding the index preserves those entries. Entry files are used to rebuild the
index locally; the browser fetches only the index and run files. Exports include the recorded
briefings, model answers and available reasoning. Upload the Explorer files only; `runs/` and
`config/` are local application data, not part of the public site.

## What it shows

- **Leaderboard** (`#/`): one table per society configuration and revision. Model runs are ranked by final score (the
  mean over seeds after each collapsed seed's 10% penalty), with × expert, seeds, WELLBY and the gross domains for that revision.
  Inspect model cards and filter by parameter range, architecture and quantization. Select
  runs in the same table and use **Compare** for a side-by-side breakdown including seed scores
  and their sample standard deviation. Missing historical metadata stays unknown unless a size
  is explicitly encoded in the model name (marked with an asterisk).
  See [repeated trials](#repeated-trials) to choose between mean, latest and individual runs.
- **Run explorer** (`#/run/<id>?seed=&week=`): the animated village (the steward walks to where it
  acts and speaks), transport controls and a scrubber marked with turning points, the score so far
  per domain, and a week inspector:
  - *Steward*: every action of the week with its status (applied, or rejected and why), whom it
    concerned, what the steward said, the outcome, the steward's notebook and forecasts, the chronicle;
  - *Workshop* on a commission week shows the question, answer, grade and any deployment.
    Expand a valid program to inspect the individual test inputs and expected and actual outputs.
  - *Mind*: the briefing the model read, its reasoning (when the provider exposes it) and its raw
    answer, with tokens, latency, finish reason, retries and parse errors;
  - *People*: every resident's state, and for each one wellbeing, trust, stress, health and coins over
    time, hidden concerns, fate, and every interaction with the steward;
  - *Story*: the story graph with the path this seed took, crises and outcomes.

  Below: a searchable quest log of every action of the seed, vital signs (population, wellbeing,
  trust, protest, commons, Gini, stores, points per domain, tokens and latency), and the final
  scoreboard with the collapse (if any), domain breakdown, narrative, outcomes and diagnosis.
  A seed selector appears when a run has several seeds. Keys: Space play/pause, ←/→ week,
  Home/End, `[` `]` speed, F full screen, 1–4 inspector tabs.

## File format

[The v4 recipes](../docs/recipes/v4.md) have eleven domains. Comparison separates correct
values, exact citations and joint successes on audits spanning 20 or more weeks. In the replay,
open an audit to inspect its evidence or use the Read tab for the entire archive at that week.
[The v3 workshop](../docs/recipes/v3.md) has ten domains. Earlier recipes keep their eight.
Optional entry fields include `card`, `candidate`, `seed_scores`, `dispersion` and `workshop`.
The run header includes the card and candidate, with dispersion and workshop counts in the score.
A week can include a `commission` with its grading record. Older exports can omit these fields.

Both files are xCDN streams. Scores are exact decimals (`d"…"`), times `t"…"`, durations `r"…"`;
values are labelled with semantic tags. Fields that are empty are omitted.

`index.xcdn`

```
$schema: "https://gslf.github.io/xCDN/schemas/v1/meta.xcdn",
$format: "unimatrix.explorer.index/1",
#explorer { generated: t"…", runs: N, domains: { D1: { name, unit }, … } }
#entry { run, file: "runs/<run>.xcdn", kind: "model", model, snapshot, recipe, recipe_name,
         revision, created: t"…", total: d"…", relative_to_expert: d"…", collapsed, seeds,
         collapse: #collapse { week, cause, label } | null, wellby: d"…", domains: { D1: d"…", … },
         vitals: { population, wellbeing, trust, commons, gini, deaths }, references: { passive, naive, expert, oracle } }
…one #entry per run
```

`runs/<run>.xcdn`

```
$schema: "…", $format: "unimatrix.explorer.run/1",
#run { id, kind, model, snapshot, model_id, status, created: t"…", finished: t"…", duration: r"…", usage: { calls, input_tokens, generated_tokens },
       recipe: { id, name, revision, description, weeks, seeds, actions_per_week, world, start_season, season_length,
                 commons: { name, capacity, critical }, collapse: { … } },
       score: { total: d"…", collapsed_seeds, relative_to_expert, wellby, domains: { D1: #domain { name, unit, points, units, rate }, … } },
       references: { … }, factions: [#faction { id, name, color }], residents: [#resident { … }],
       story: { nodes: [#node { id, title, kind, x, y, outcome, label }], edges: [[from, to, label]] },
       seeds: [#seed { seed, total, earned, penalty, survived_weeks, collapsed, wellby, events, narrative,
                       diagnosis: [#finding { level, title, text, basis }], path: [#step { … }], outcomes: [#outcome { … }], actions }] }
#week { seed, week, season, metrics: { … }, points: { D1: d"…", … }, stores, commons: { stock, harvest }, skills,
        beliefs, conventions, projects, conflicts, story: [nodes activated this week],
        residents: @columns("id", "status", "activity", "wb", …) [[…], …], ties: [[a, b, strength]], events: [text],
        actions: [#action { verb, status, targets, place, say, text, label, params }],
        steward: { note, forecasts, error },
        decision: #decision { briefing, answer, reasoning, error, input_tokens, generated_tokens, reasoning_tokens,
                              finish_reason, latency: d"…", retries },
        collapsed: #collapse { … } }
…one #week per seed and week (week 0 is the initial state)
```

`decision` is present for model runs from week 1 on: `briefing` is the exact text the model read that
week, `answer` its raw reply, `reasoning` its chain of thought when the provider exposes it, `latency`
in seconds. Reference runs have no decisions. Entry files under `data/entries/` use
`$format: "unimatrix.explorer.entry/1"` with a single `#entry`.

## Code

- `index.html`, `explorer.css`: the page, in the identity of the UNIMATRIx dashboard; system fonts,
  no external resources.
- `data.js`: reads the files with the official xCDN JavaScript library, bundled as a classic script in
  `vendor/xcdn.js` (MIT, see `vendor/xcdn-LICENSE`; regenerate with `tools/bundle_xcdn.py`), and converts
  them to plain objects (integers and decimals become numbers, tags and `@columns` tables are resolved).
- `ui.js`: shared components; `explorer.js`: routing, file loading and the leaderboard;
  `replay.js`: the run explorer, built on the village renderer `vendor/village.js` (copied from the
  application by the exporter).

## Repeated trials

**Mean** combines runs with the same candidate identifier, engine fingerprint, recipe
revision, seed set and scoring rule. The score is the mean of full-run scores. Run SD
describes dispersion of those scores. Seed SD describes the spread of seed means.
The seed count includes every played world across repeats. A name opens the latest
replay and a model card links to every included replay. Use **Latest** or **All runs**
to inspect individual results. Files missing the grouping fields remain separate in Mean.

Check provider settings in the recorded runs. The public export deliberately omits
endpoints. Use [the offline study command](../docs/benchmarking.md#repeated-dashboard-and-cli-runs) for comparisons
that also separate provider and endpoint changes. Counters for strict output, truncation
and unreadable decisions require a recent export.
