# Diagnostic tests

Choose a diagnostic for a specific question. Use [autonomous runs](benchmarking.md) for
the full effect of decisions on the village.

| Diagnostic | Model input | What it measures |
| --- | --- | --- |
| [Panel](#matched-panels-and-quantization) | Fixed weekly briefings | Analysis, coding and audit performance |
| [Precision](#precision-diagnostics-on-a-small-budget) | 24 short questions per request | Arithmetic, tracing code and reading records |
| [Context check](recipes/v4.md#measure-the-context-cost) | Full and focused archives | Sensitivity to distractors and context length |
| [Impact](#controls-at-lower-inference-cost) | One selected week | How a single decision changes the final score |

Run the examples from the repository root with the CLI installed. For a uv checkout,
prefix each `unimatrix` command with `uv run`. Previews are offline. A configured remote
model can incur charges.

## Matched panels and quantization

Use a fixed path when comparing two builds of the same model. Preview the sequence offline,
then pass model configurations to request one reply per commission. Use a new output file for
every trial. Providing a remote model can incur charges.

```sh
unimatrix panel --recipe hell-v4 --seed 31
unimatrix panel --recipe hell-v4 --seed 31 --model config/models/reference.json --output a.json
unimatrix panel --recipe hell-v4 --seed 31 --model config/models/quantized.json --output b.json
unimatrix compare-panels a.json b.json
```

The scripted expert advances the world. The model sees each complete briefing and answers on a
disposable copy. There are 22 commissions in Standard and 30 in Hell per seed. The three public
seeds give 156 paired decisions across both recipes. Report each recipe separately. These probes
cover D9–D11 only. To evaluate how mistakes compound, also run the normal simulation with the
candidate controlling the village. Never upload a panel as a leaderboard run.

* Pin a single model snapshot and provider, record the endpoint and set the declared
  `quantization`. For OpenRouter also constrain `openrouter.provider.only` and
  `openrouter.provider.quantizations`, and disable fallbacks. Check the returned provider.
  Endpoint labels describe the service and do not verify physical arithmetic precision.
* Match the sampling settings, reasoning, output limit and response schema. Alternate request
  order. Repeat the same configuration to estimate drift even at temperature zero. Compare
  independent seeds and keep any retest of a prior disagreement separate from the primary sample.
* The comparator checks completion, protocol, recipe, engine, controls and each prompt and
  schema hash. Read the snapshot and provider flags before attributing a difference to precision.
  `left_only` counts losses going from A to B, `right_only` counts gains and `delta_pp` is B minus A.
  A ceiling or floor means the paired pass rate cannot distinguish the two candidates in that slice.
* Inspect `program_checks` for the first 31 fixed inputs per program. The last test can depend on
  the submitted code. Missing or invalid submissions earn zero for any checks they cannot run.
  `audit_value` and `audit_evidence` separate computation from exact record selection. These
  diagnostics preserve the binary success rule for deployments and settlements.
  When almost no audit passes, inspect `audit_records` for micro-averaged citation precision,
  recall and F1. Matching is local to each question. Duplicate IDs count as extra citations
  without adding a match. Missing or invalid lists recover no records. Precision is undefined
  when nothing was cited. Individual records from the same question are correlated.

Pass `--stretch` on both invocations for six experimental transfer tasks per world. These include
robust integer planning across two or three scenarios, two new programs and a signed difference
between two settlements with separate cutoffs and a combined set of citations. Keep results separate
from the ordinary panel. The experimental cases use the same local graders.

The field validation led to clearer instructions on reserves and mandatory orders, explicit
gathering costs and a fix for rejected festivals consuming a cooldown. Keep earlier results with
their original engine fingerprint. Replaying a fixed action log measures mechanical changes only.
A live model might make different decisions after seeing a changed briefing.

## Precision diagnostics on a small budget

The optional `precision` command groups 24 short checks into one request for a given seed.
It measures integer allocation, Python expression tracing and reading dated records. Tracing
tests execution by inspection. Full D10 tests writing a program. Keep sheet results separate
from the full simulation and the fixed-trajectory panels.

```sh
unimatrix precision --seeds 61 62 63 --repeat 2
unimatrix precision --seeds 61 62 63 --repeat 2 --model config/models/reference.json --output ref.json
unimatrix precision --seeds 61 62 63 --repeat 2 --model config/models/quantized.json --output quant.json
unimatrix compare-precision ref.json quant.json
```

Without a model the command previews prompts and the request count offline. Each measurement
above makes six model decisions, before possible transport retries. Remote providers may bill
them. The examples demonstrate the interface. Use more seeds to estimate small differences.
Keep the model revision, provider, hardware, context length, schema, output limit and sampling
fixed. Check endpoint metadata. If a provider changes, report the comparison as a difference
between deployments. A service label alone cannot certify the arithmetic used for each layer.

The primary result `all` scores the integer for each ID. Invalid JSON, duplicate keys and missing
answers never earn credit for the missing information. The quality section separately records
format problems and truncation. The exploratory `final_object` result accepts one complete
trailing JSON answer after prose. It cannot replace the primary result after looking at the data.
Compare format adherence, repeat disagreements and individual skills before attributing a change.

The offline comparator checks prompt hashes, schemas, generation controls, seed coverage, protocol
and replayed scores. Positive changes favor the second configuration. It keeps all answers and
repeats of one seed in the same block. It reports percentile intervals from 10,000 paired block
resamples and an exact two-sided sign-flip p-value under exchangeable labels within each independent
block. The normal approximation for 80% power at a two-sided 5% threshold is 2.802 times the
estimated standard error of paired block differences. This planning estimate depends on observed
variation. It is unavailable for zero spread, and unreliable for very few seeds. Treat domain
breakdowns as exploratory and prespecify the primary comparison. A wide interval spanning zero
does not establish equivalence. Common templates also limit generalization to other tasks.

Use `unimatrix precision-power ref.json` with exactly two saved repeats to estimate sensitivity
under measured run-to-run noise, without contacting any provider. Repeat this for the other
endpoint. Each simulated comparison resamples entire seeds and randomly swaps repeat labels.
The control then converts a fixed number of correct items in the second series into failures,
uniformly without replacement. The zero-loss row estimates false positives in either direction.
The remaining rates count detectable losses with a two-sided sign-flip p-value below 0.05.
Read `actual_pp` for the rounded loss size. Infeasible loss levels return no rate. Estimates
are conditional on the observed repeat distribution and the assumed pattern of errors.

## Paired resolution

`precision --compact` keeps the same questions, order, answer keys and strict grader. It
specifies the first and last JSON fields and repeats the output constraint at the end of the
request. This can prevent a single preamble from invalidating 24 answers. Use the same format
for both candidates. The original `precision` invocation remains available and old collections
can still be replayed. Endpoint behavior and prompt compliance are part of the measurement.

For a fresh study, select the seed list, sample size, endpoint pair, repeats and metric before
seeing outcomes. Keep pilot seeds separate. This offline preview shows the call count. The
two measurement commands contact the configured models and can incur charges. The example
uses Bash and 192 seed blocks, giving 384 requests per configuration before transport retries.
The CLI does not impose a dollar limit. Enforce spending limits separately.

```bash
seeds=({4000001..4000192})
unimatrix precision --compact --repeat 2 --seeds "${seeds[@]}"
unimatrix precision --compact --repeat 2 --seeds "${seeds[@]}" --model config/models/reference.json --output a.json
unimatrix precision --compact --repeat 2 --seeds "${seeds[@]}" --model config/models/quantized.json --output b.json
unimatrix precision-resolution a.json b.json --target-pp 1.9 --trials 2000
```

The last command operates offline on two complete files. It checks comparability, regrades
the raw responses and reports both the observed difference (right minus left) and sensitivity.
All repeats and all 24 answers for a seed form **one block**. The estimated minimum detectable
effect (MDE) at 80% power is 2.802 times the standard error of paired block differences.
The exact two-sided sign-flip test assumes exchangeability within independent blocks.

To check the approximation empirically, each simulation draws seed blocks with replacement
and randomly swaps the two endpoints within each block. This provides a null comparison with
the observed noise. One alternative removes a fixed number of correct answers on the right,
sampled uniformly without replacement. A second concentrates the same loss in randomly ordered
whole blocks until the target is reached. The loss is an absolute percentage of all answers.
For 192 blocks and two repeats, 175 lost answers out of 9,216 represent 1.899 percentage points.
The reported power counts significant losses at a two-sided 5% threshold. The null control
counts both directions. Wilson intervals describe Monte Carlo uncertainty conditional on this
dataset. They do not measure uncertainty about other providers, templates or model families.

`uniform_sub_two` requires all recorded checks, including a common declared snapshot,
reported model and provider, distinct declared precision labels, at least two repeats, a
nondegenerate MDE below two points, at least 2,000 simulations with a realized loss below
two points, a lower 95% Wilson bound of at least 80% for uniform losses and a simulated null
rejection rate below 6.5%. The null tolerance is a diagnostic on the simulation. The test
itself uses 5%. Always inspect the clustered result separately. No power is reported if there
are too few correct answers to inject the requested loss in every draw.

This calibration concerns aggregate strict accuracy on the short sheets. It does not certify
power for individual skills or for the score of a full village simulation. A detectable
synthetic loss does not establish that quantization caused a real performance change.

## Controls at lower inference cost

`impact` selects one week by hashing the recipe ID and seed. Both models receive the same
opening. Expert handles all other weeks, responding to each changed state. A world ending
before that week remains in the sample with its actual score. The diagnostic measures the
effect of replacing **one** decision on the full ledger. With a model, each arm can incur
one generation per reached seed plus transport retries. The first command is a free preview.

```bash
seeds=({5500001..5500064})
unimatrix impact --recipe standard-v4 --seeds "${seeds[@]}"
unimatrix impact --recipe standard-v4 --seeds "${seeds[@]}" --model a.json --output a-impact.json
unimatrix impact --recipe standard-v4 --seeds "${seeds[@]}" --model b.json --output b-impact.json
unimatrix compare-impact a-impact.json b-impact.json
```

Two reproducible controls are included in the repository. The first is fully offline.
The second generates one reusable controller per configuration, then replays both without
further inference. The controller prioritizes public action macros, sets economic and
forecast parameters, chooses archive rules and supplies bounded arithmetic expressions.
The workshop interpreter never executes arbitrary Python. Results condition on these
particular programs. Repeated village seeds cannot estimate variation in program generation.

```bash
python tests/tools/audit_total.py --workers 4 > control.json
python tests/tools/audit_governors.py --recipe hell-v4 --model a.json --output left.json
python tests/tools/audit_governors.py --recipe hell-v4 --model b.json --output right.json
python tests/tools/audit_governors.py --recipe hell-v4 --compare left.json right.json --output fixed.json
```

The offline Expert control skips complete decisions independently with probabilities
2.5% on Standard and 1% on Hell, selected on separate pilot seeds. The fixed-program
control skips 1% of the left program's decisions on both recipes. These are probabilities
of intervention. Score changes are measured after the simulator reacts, including early
termination. Neither control prescribes the size or direction of the resulting gap.

## Specialized offline controls

For an offline model study, `tests/tools/autonomous_gru.py` accepts a compatible NumPy
checkpoint (`weights.npz` and `words.json`) supplied separately. The repository excludes weights. It generates a fresh JSON response from
public text at each turn (GRU) or ranks individual action labels from text and week (MLP).
It compares FP32 and per-channel 8- and 4-bit rounded weights with FP32 arithmetic. It saves compressed response logs and per-seed scores. Each specialized
decoder tests the evaluation process. General-purpose models require their own measurements.

```bash
OPENBLAS_NUM_THREADS=1 python tests/tools/autonomous_gru.py --checkpoint weights/mlp \
  --recipe standard-v4 --first 9700000 --count 256 --output runs/local-standard
python tests/tools/autonomous_gru.py --verify --output runs/local-standard
```

The verify command checks the observation hash before applying each recorded action and
compares final scores, penalties and domain totals. It runs without NumPy. Keep training,
pilot and confirmation seeds disjoint. Both comparisons reuse the FP32 arm.
