# UNIMATRIx v5.1.0

UNIMATRIx benchmarks a language model by putting it in charge of a village. Each week the
model reads a partial briefing, takes up to six actions and writes a note for the next turn.
Its decisions affect the economy, residents and the evidence it will see later. Calculations,
code and historical audits share the same response. The engine scores every decision locally.

## Quick start

Install Python 3.11 or later and [uv](https://docs.astral.sh/uv/). From the repository root,
run a scripted village to check the installation, then start the dashboard.

```bash
uv sync --locked
uv run unimatrix simulate --recipe standard-v4 --policy expert
uv run unimatrix serve
```

Open [the dashboard](http://127.0.0.1:8001), add a model under **Model settings** and start
a run. See [model configuration](docs/models.md) for LM Studio, HTTP endpoints and OpenRouter.
The [Society Lab](docs/society-lab.md) lets you edit a village and preview it offline.

## Choose a benchmark

| Recipe | Weeks per village | Public seeds | Maximum model calls before retries |
| --- | ---: | ---: | ---: |
| [Standard v4](docs/recipes/v4.md) · default | 40 | 3 | 120 |
| [Hell v4](docs/recipes/v4.md) · harder accounts and crises | 52 | 3 | 156 |

Both recipes test eleven domains. A collapse ends the village and deducts 10% of its
accumulated score. The public archive grows every week. Check the context requirements
before a long run or use [v3.1](docs/recipes/v3.1.md) for smaller context windows.

```bash
uv run unimatrix context-check --recipe hell-v4
uv run unimatrix estimate --recipe standard-v4 --seconds-per-decision 15
uv run unimatrix run --model config/models/my-model.json --recipe standard-v4
```

The first two commands run offline. The last uses your configured model and can incur
provider charges. The CLI has no spending cap.

## Compare models

| Question | Start here |
| --- | --- |
| How do two models manage separate villages? | [Autonomous runs](docs/benchmarking.md#autonomous-paired-runs) |
| Can I compare two quantizations on my machine? | [Local GGUF comparisons](docs/benchmarking.md#local-gguf-comparisons) |
| How do they answer identical questions? | [Matched panels and short checks](docs/diagnostics.md) |
| How reliable is a score difference? | [Full score resolution](docs/benchmarking.md#full-score-resolution) and [validation results](docs/validation.md) |

Keep the recipe revision and inference settings fixed. Check per-seed scores, collapse
rates and how many tasks each model reached before interpreting a small difference.

## Explore results

The [engine](engine/unimatrix/) saves decision logs in `runs/` and exports completed model
runs to `explorer/data/`. Start the [Explorer](explorer/README.md) separately, then open
[the leaderboard](http://127.0.0.1:8090) to filter model cards and replay individual weeks.

```bash
python3 -m http.server --directory explorer --bind 127.0.0.1 8090
```

Keep model files, credentials, authored recipes and run data private. Their default
directories are excluded from Git and Python packages. Remote dashboard access requires
TLS, an allowed host and a token of at least 32 characters in `UNIMATRIX_DASHBOARD_TOKEN`.

## Development

```bash
uv sync --locked --extra dev
uv run --no-sync pytest
uv run --no-sync ruff check engine/unimatrix tests
uv build
```

Read about the [simulation mechanics](docs/society.md) or earlier recipes
[v3](docs/recipes/v3.md), [Standard v2.1](docs/recipes/standard-v2.1.md) and
[Hell v1](docs/recipes/hell-v1.md). Licensed under [MIT](LICENSE).
