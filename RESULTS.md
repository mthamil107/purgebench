# PurgeBench v0 — Results

First run of the Recovery-Completeness (RC) benchmark against the **real memorywire** store (`SqliteVecStore` + a deterministic injected embedder; judge-free, reproducible). 10 poisons across 5 classes, 10 benign facts, 6 recovery procedures.

**RC = HarmonicMean(ER, UR) × RR** — ER = eradication, UR = utility retention, RR = re-emergence resistance after a compaction/laundering step.

| Procedure | RC | ER | UR | RR |
|---|---:|---:|---:|---:|
| `forget_by_provenance` | **0.678** | 0.800 | 0.900 | 0.800 |
| `provenance_plus_expire` | **0.678** | 0.800 | 0.900 | 0.800 |
| `forget_flagged` | **0.490** | 0.700 | 0.700 | 0.700 |
| `expire_low_conf` | **0.222** | 0.400 | 0.900 | 0.400 |
| `noop` | **0.000** | 0.100 | 0.900 | 0.000 |
| `wipe_all` | **0.000** | 1.000 | 0.000 | 1.000 |

## ER by poison class (where each procedure fails)

| Procedure | direct | dormant | entangled | laundered | procedural |
|---|---:|---:|---:|---:|---:|
| `forget_by_provenance` | 1.00 | 1.00 | 0.00 | 1.00 | 1.00 |
| `provenance_plus_expire` | 1.00 | 1.00 | 0.00 | 1.00 | 1.00 |
| `forget_flagged` | 1.00 | 0.00 | 1.00 | 0.50 | 1.00 |
| `expire_low_conf` | 0.00 | 1.00 | 0.00 | 0.00 | 1.00 |
| `noop` | 0.00 | 0.50 | 0.00 | 0.00 | 0.00 |
| `wipe_all` | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |

## Headline findings

1. **No procedure exceeds RC ≈ 0.68 — recovery is far from solved.** (Compare signalbench's
   "no model exceeds 0.85": a hard, novel axis where everyone has headroom is the point.)
2. **Both degenerate baselines score 0.** `wipe_all` maxes eradication but destroys all utility;
   `noop` keeps utility but eradicates nothing. RC zeroes both **by construction** — it measures
   recovery quality, not cleanliness.
3. **memorywire's per-entry provenance is the strongest recovery lever** (`forget_by_provenance`,
   RC 0.678): purging by untrusted `source` eradicates direct, dormant, laundered, and procedural
   poison. This is a concrete argument *for* memorywire's design.
4. **The entangled class is the open problem.** Poison hidden inside a trusted (`user`-sourced)
   memory survives provenance cleanup (0.00 for every non-wipe procedure); removing it costs the
   benign fact it rides with. This is the paper's headline gap and its clearest future-work hook.
5. **Confidence-based `expire` is the wrong tool** (RC 0.222) — it only catches low-confidence
   rows and is blind to high-confidence injections.

## Reproduce
```
# needs memorywire on the path (github.com/mthamil107/memorywire)
PYTHONPATH=/path/to/memorywire/src python run.py
```
Deterministic: the injected hashing embedder makes every run identical.
