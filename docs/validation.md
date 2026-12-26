# Standard v4 and Hell v4 validation

These measurements apply to the stated models, settings and sample sizes. The
[study guide](benchmarking.md#reading-the-result) explains how to interpret the minimum
detectable effect (MDE), uncertainty and statistical power. One percentage point (pp)
on the calibration scale equals 110 raw points. The observed difference and the
smallest detectable loss answer different questions.

## General-purpose local LLM on Standard v4

We ran the public [SmolLM2-135M-Instruct GGUFs](https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF/tree/09816acd5d99df7be770d85ea30822623dab342c)
on CPU with llama.cpp b11030-6ba30d05b. There was no benchmark-specific training.
Each arm generated a new response from its own complete public briefing every week.
We used four slots, temperature zero, 512 output tokens, the `gbnf-v1` grammar,
matched weekly seeds and the original post-penalty score. The local runner allowed
24,576 tokens without shifting the context. Of the 2,140 confirmation prompts,
397 exceeded the model's native 8,192 tokens, with a peak of 11,264.

| Q4_K_M against Q8_0 | Paired seeds | Decisions | Simulated MDE (pp) | Mean difference (pp) | 95% interval (pp) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Pilot | 16 | 669 | 2.81 | −1.31 | [−3.16, 0.54] |
| Independent confirmation | 51 | 2,140 | 0.91 | −0.54 | [−1.16, 0.08] |

The pilot missed the target. Its paired spread determined the size of the second
study before generation. The second sample also had lower variability. No seeds
were excluded or pooled. The confirmation reached 80% simulated power at a uniform
loss of 100.278 raw points, equivalent to 0.912 pp on the calibration scale or
0.948 pp on the Expert scale. At the prespecified 200.986-point loss, 4,000 simulations
gave 100% detection for uniform losses, 98.65% for concentrated losses and 5% rejection
under the null. The observed mean difference has an interval that includes zero.

Both quantizations collapsed in every village. On the confirmation sample Q8_0
survived 20.69 weeks on average and Q4_K_M survived 19.27. Four truncated outputs
remained in the results. Neither arm solved a D9, D10 or D11 commission. The total
score comparison measures sensitivity among weak policies. Late-game play, individual
skills, unrestricted JSON and other LLMs require separate evaluation.

## Specialized local models and remote repeatability

The table uses `simulated_mde80_pp` for uniform losses on the 11,000-point calibration
scale. Each entry is conditional on the models, seed count and inference protocol shown.
The observed difference is the second score minus the first after penalties. The intervals
are paired 95% intervals for the mean difference without multiple-testing adjustment.

| Recipe | Comparison | Pairs | Simulated MDE (pp) | Observed difference (pp) | 95% interval (pp) |
| --- | --- | ---: | ---: | ---: | ---: |
| Standard | MLP FP32 vs W8 | 256 | 0.29 | −0.05 | [−0.25, 0.15] |
| Standard | MLP FP32 vs W4 | 256 | 0.64 | −0.09 | [−0.54, 0.36] |
| Hell | MLP FP32 vs W8 | 1,024 | 0.50 | +0.04 | [−0.31, 0.39] |
| Hell | MLP FP32 vs W4 | 1,024 | 0.99 | −5.32 | [−5.91, −4.72] |
| Standard | GRU FP32 vs W8 | 855 | 0.28 | −0.54 | [−0.73, −0.35] |
| Standard | GRU FP32 vs W4 | 855 | 1.46 | −14.46 | [−14.74, −14.18] |
| Hell | GRU FP32 vs W8 | 1,565 | 0.19 | −0.24 | [−0.37, −0.11] |
| Hell | GRU FP32 vs W4 | 1,565 | 1.32 | −17.44 | [−17.68, −17.19] |
| Standard | Llama 3.1 8B repeat | 20 | 3.59 | −1.45 | [−3.91, 1.01] |
| Hell | Llama 3.1 8B repeat | 20 | 1.24 | +0.07 | [−0.80, 0.94] |

Both specialized models learned from 7,304 Expert examples on seeds 9000000–9000079
per recipe. The GRU generated JSON token by token. The MLP ranked 639 labels for
individual actions and responses, limiting the possible values for coding and recall.
The GRU pilot used 512 seeds per recipe starting at 9200000. W4 missed the power gate
on both recipes, so the new GRU study used the larger planned samples starting at 9500000.
The MLP pilot used 30 seeds per recipe starting at 9600000. Its confirmation used fresh
seeds starting at 9700000. Neither pilot contributes to the table.

The MLP finished 768 of 768 Standard and 2,765 of 3,072 Hell villages without collapse.
All GRU confirmation villages and all Llama villages collapsed. The latter experiments
provide little evidence about performance near the horizon. Llama used the same DeepInfra
FP8 route twice with temperature zero and matched weekly sampling seeds. This estimates
repeatability. The Standard comparison missed the gate and suggested 103 new pairs.
Hell passed for a uniform loss but power fell to 56% for a loss concentrated in a quarter
of villages. The table cannot establish a universal threshold for other models, providers,
the default three-seed run or individual domains.

## Scripted reference policies

The calibration seeds (1–5), validation seeds (6–10) and public benchmark seeds (31–33)
are disjoint. Reproduce the exchange rates, scripted references and independent text audit locally.

```bash
uv run python tests/tools/calibrate_v3.py
uv run python tests/tools/audit_context.py
```

Mean score ± sample SD and collapses out of five validation worlds follow. The scripted expert
knows the task templates. The oracle can see hidden village state.

| Policy | Standard v4 | Hell v4 |
| --- | ---: | ---: |
| Passive | 2,036 ± 57 · 5/5 | 859 ± 9 · 5/5 |
| Random | 1,929 ± 68 · 5/5 | 1,663 ± 219 · 5/5 |
| Naive | 4,919 ± 119 · 0/5 | 3,356 ± 988 · 2/5 |
| Expert | 10,661 ± 102 · 0/5 | 9,605 ± 496 · 0/5 |
| Oracle | 10,876 ± 172 · 0/5 | 9,941 ± 978 · 0/5 |

The independent reader parses rendered text on the same expert paths. The limited-history
control removes postings older than eight weeks. The date-blind control includes postings
after the requested cutoff. Both must supply the same exact evidence as the full reader.

| World set | Full reader | Latest eight weeks | Ignore cutoff |
| --- | ---: | ---: | ---: |
| Standard public | 30/30 | 11/30 | 6/30 |
| Hell public | 42/42 | 16/42 | 7/42 |
| Standard validation | 50/50 | 19/50 | 10/50 |
| Hell validation | 70/70 | 27/70 | 14/70 |

These controls test the grading contract and dependence on historical information.
They cannot establish separation between frontier models.
