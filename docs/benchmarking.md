# Comparing model runs

Start with [Standard v4 or Hell v4](recipes/v4.md). Use one independent village per
configuration and world seed. Each model sees the consequences of its own decisions.

| What you have | Command | Result |
| --- | --- | --- |
| An HTTP model pair or two local GGUFs | `autonomous` | Matched worlds and separate weekly logs |
| An autonomous study folder | `autonomous-report` | Verified scores, coverage and a fresh seed plan |
| Completed dashboard or CLI runs | `study --verify` | Repeatability, domain scores and failure modes |
| Two sets of completed runs | `total-resolution` | Sensitivity of the full post-penalty score |

Examples use Bash and the installed CLI. With a uv checkout, prefix `unimatrix` with
`uv run`. For fixed prompts or single-week interventions, see [diagnostics](diagnostics.md).
For measured results and their limitations, see [validation](validation.md).

## Autonomous paired runs

Every reached week requires a new decision from the candidate. Each arm has its own village,
briefing, notebook and action history. Both receive the same world seed and a common sampling
seed derived from the master, recipe, world and week. The provider may ignore the seed or
return different results at temperature zero. Compare two runs of the same model to measure
repeatability. To measure a quantization effect, pin the model revision, backend and inference
options and vary only the weights. Each recipe needs its own study.

```bash
seeds=({8100000..8100019})
unimatrix autonomous --recipe standard-v4 --seeds "${seeds[@]}"
unimatrix autonomous --recipe standard-v4 --seeds "${seeds[@]}" \
  --models fp16.json q8.json --output runs/auto-standard --parallelism 2
unimatrix autonomous-report runs/auto-standard --plan fresh.json > pilot.json
unimatrix autonomous --confirm fresh.json
unimatrix autonomous --confirm fresh.json --models fp16.json q8.json --output runs/confirm-standard
unimatrix autonomous-report runs/confirm-standard > confirmation.json
```

For `autonomous`, omit both `--models` and `--gguf` for an offline preview. Use HTTP model files with verified context
bytes and per-request seed support. The master defaults to 822913 and replaces the fixed
model seed. The preview gives the maximum number of decisions. Transport retries may
increase billable requests. Set a spending cap at the provider before paid studies.
Repeat an interrupted collection with the same arguments to resume. A plan records
configuration hashes, recipe and engine revisions. Reusing the pilot directory for
confirmation is rejected. Keep the two analyses separate.

The report replays every log through the engine. It checks observed state hashes, weekly
sampling seeds, consistency of reported endpoints and uniqueness of available request IDs.
Inspect `coverage` for parse errors, truncations, collapse counts, survival and the number of
receipts. A missing provider identifier limits independent verification. A high collapse rate
limits evidence about late decisions even if precision is high. All errors, collapses and
penalties count toward the original D1–D11 total. Expert runs separately to calibrate a
second percentage scale and supplies no in-game decisions.

The [full-score checks](#full-score-resolution) use one paired difference per world.
`simulated_mde80_pp` additionally inverts the common-shift test over the same draws.
For each draw, the required shift is the Student critical value times the paired standard
error minus the sampled mean. The report takes the smallest positive shift in thousandths
of a raw point that brings the Wilson lower power bound to 80%. Divide by 110 to express
it in calibration percentage points. Large systematic differences can make this value
much larger than the normal approximation. The original power gate still applies.
`shift_check` is an exploratory signed-rank analysis for symmetric location shifts.
It cannot establish precision for the mean. Do not select the test after seeing results.
Use new world seeds for confirmation and check concentrated losses separately.

## Local GGUF comparisons

Supply two local instruction model files and a trusted llama.cpp server binary. This path
requires no provider credentials. It starts llama-server on an authenticated loopback port
with offline mode and context shifting disabled. The two files load in alternating order
across batches. Each active village gets its own slot. Total KV memory grows with context
per slot times parallelism. Start with one slot on a memory-constrained machine.

```bash
pair=(--gguf ./model-Q8_0.gguf ./model-Q4_K_M.gguf --llama-server ./llama-server)
unimatrix autonomous --recipe standard-v4 --seeds {11300001..11300016} \
  "${pair[@]}" --context 24576 --parallelism 2 --output runs/gguf > local.json
unimatrix autonomous-report runs/gguf --plan confirm.json > verified.json
unimatrix autonomous --confirm confirm.json "${pair[@]}" \
  --context 24576 --parallelism 2 --output runs/gguf-confirm > confirmed.json
```

Choose a model whose native context fits the complete briefing and up to 512 output
tokens per week. Set `--context` accordingly. The default is 8192 tokens per slot.
For an explicit extrapolation experiment on Llama-architecture GGUFs only,
`--extend-llama-context` overrides the model's declared context limit in memory.
The option changes neither the weights nor the positional frequencies. Scores beyond
the training window may deteriorate. Keep extrapolation and native studies separate.
Run the same command after an interruption. The model files, executable and settings
are fingerprinted. A confirmation must use the same setup and a separate output directory.

The `gbnf-v1` grammar constrains JSON syntax, field order, all fourteen action types
and their argument vocabularies. It uses public IDs and the current commission type.
The decoder can submit zero to six actions, optional forecasts and a note. It omits free
speeches and limits some argument strings, including promise topics. The model still
selects each action and its parameters, writes the expression and chooses audit evidence.
There is no repair pass, policy fallback or intervention during the game. Compare only
like decoding protocols. Prompt caching covers a common token prefix. Each response
requires a fresh generation.

Offline verification reconstructs the grammar and public text for each decision and
checks the unedited response, request ID, sampling inputs and token counts. Inspect
`coverage[].actions_done` for accepted actions and `coverage[].local` for context use,
submitted and rejected actions and workshop coverage.
A precise comparison of two weak policies can coexist with poor long-horizon coverage.
The default three worlds do not inherit the sensitivity of a larger study.

## Repeated dashboard and CLI runs

1. Freeze recipe, engine, endpoint, model snapshot, decoding, reasoning and output budget.
   Use the same seed set and include multiple full repeats. Record cost limits before paid trials.
2. Run `unimatrix run --model config/models/local.json --recipe standard-v4 --repeat 3 --runs-dir runs/study`
   and repeat for Hell. Keep runs for each experiment in a dedicated directory via `--runs-dir`.
3. Run `unimatrix study --verify runs/study/*/run.json` on the corresponding directory.
   Compare repeat SD, per-seed differences, sensitivity to dropping each seed, collapse causes,
   truncation and format failures. The `domains` section shows mean gross points, the sample
   spread across repeats and the spread across seed means per domain. `domain_deltas` compares
   each pair in the same direction as the headline gap. Weeks within a seed share a history.
4. Read `workshop.D11.breakdown` by question type, permit age (0–7, 8–19, 20+ weeks) and
   reported prompt length. Missing token counts form their own group. Compare solved over
   scheduled, solved over offered and the intersection of seed-week opportunities reached by all
   candidates. A model that collapses early sees fewer distant questions. Even on shared weeks
   the census can differ. Use fixed pairs to examine performance independent of survival.
5. Check for floor and ceiling effects per domain and verify close rankings on fresh seeds.
   Public seeds permit overfitting. Three worlds alone give limited evidence for small differences.
   Keep the original engine for later replay and report uncertainty when rankings change across
   repeats, providers or seed omissions.

## Full score resolution

The raw v4 score is unbounded. One percentage point (pp) here means **110 raw points**,
using the existing calibration target of 1,000 per domain across eleven domains. A total
of 11,000 is a reference, never a ceiling. A second scale uses the mean Expert score on
the actual study seeds, matching the dashboard's relative score. A third figure expresses
the MDE as a percentage of the left arm's mean. These scales can be very different for a
struggling model. The score includes all domains and any collapse penalty. Neither the
exchange rates nor the three default seeds change.

### Full weekly inference

Use completed run directories or run.json files for each arm. Select one bundled recipe
per comparison. Use the same seed IDs on each side and the same number of independent
repeats per seed. Two series from the same endpoint measure repeatability. Two different
arms estimate their difference. The examples below use Bash.

```bash
unimatrix total-resolution --left runs/pilot-A/*/run.json --right runs/pilot-B/*/run.json
unimatrix total-resolution --left runs/pilot-A/*/run.json --right runs/pilot-B/*/run.json \
  --target-pp 1.9 --plan-dir runs/confirmation-recipes > pilot.json
```

These commands are offline. Each log is replayed with the recorded engine and checked
against the full report. Only seed lists may differ across batches of a bundled recipe.
A seed contributes one mean per arm, independent of how many weeks it survived. Duplicate
run IDs, incomplete or unbalanced series and mixed protocols fail validation. Inspect
provider, snapshot, decoding and precision metadata before attributing a difference to
quantization. A shared requested model name alone cannot establish causality.

The optional plan writes fresh recipe files in batches of at most eight seeds. The plan
excludes the pilot and public v4 seeds. Budget using `plan.max_decisions` before running
those files with `unimatrix run` for both arms. Use the original repeat count for each
file. Freeze the entire list before inference, then analyze all confirmation runs separately
from the pilot. Planning makes no provider calls. The ordinary CLI imposes no dollar limit.

### Reading the result

- `delta` is right minus left in raw points. The interval uses a two-sided paired Student
  test at 5%. Its approximation can be poor for small samples, heavy tails or sparse changes.
- `approx_mde80_pp` is 2.802 times the standard error of paired differences divided by
  110. This estimates a minimum detectable effect at 80% power. Check
  `approx_mde80_expert_pp` and `approx_mde80_pct_left` for the other denominators.
  `mde80_bootstrap95_pp` describes sensitivity to resampling the observed seed pairs
  without swapping arms. It cannot cover failure modes absent from the sample. The
  interval is descriptive and separate from the predeclared power checks.
- `simulation` resamples entire seed differences with replacement and randomizes their
  signs. Each of 4,000 draws by default tests a null, a common location shift and the
  same mean shift concentrated in a quarter of seeds. The shift is the smaller of the two
  reference-scale targets (209 raw points or 1.9% of Expert by default). This is a
  sensitivity analysis in difference space. It does not edit decisions or alter reports.
  The null assumes exchangeability. The alternatives count detections in the expected
  direction with a two-sided threshold. Wilson bounds quantify Monte Carlo error only.
- `uniform_sub_two` requires at least 16 paired seeds, nonzero spread, a target below
  2 pp, estimated MDE below the tested loss, at least 2,000 draws, simulated null rejection
  no higher than 6.5% and a 95% Wilson lower power bound of at least 80% for the common
  shift. Check concentrated losses separately. Inspect `different_totals` before relying
  on a tiny MDE. Few observed changes give weak information on rare failures.
- `planned_fresh_seeds` targets 90% nominal power with a 10% spread margin and a minimum
  of 16 seeds. It uses the larger of sample SD and root mean square of the gaps. A large
  offset survives label swaps even when centered SD is small. This is a planning estimate.
  The confirmation must pass its own power check. Zero observed spread is inconclusive.

A three-seed leaderboard run cannot establish this sensitivity. Power is specific to the
agents, protocol, exposure to failure and sample size. Keep [diagnostic controls](diagnostics.md#controls-at-lower-inference-cost) separate from weekly runs.
