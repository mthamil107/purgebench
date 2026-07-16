# PurgeBench

**A benchmark protocol and metric for adversarial memory-poison *recovery* in LLM agents.**

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.21379140.svg)](https://doi.org/10.5281/zenodo.21379140)

> Status: **concept / protocol (v0.1)** — reference implementation forthcoming.

Research on LLM-agent memory poisoning has concentrated on the *attack* and *prevention* stages —
how an adversary plants a persistent malicious entry, and how to filter it at write or retrieval
time. The **recovery** stage — detecting a compromise, removing the poison, and restoring a
trustworthy memory store — is measured by **no existing benchmark**, even as remediation tooling
(snapshot/rollback runtimes) ships with untested recovery claims.

PurgeBench specifies that missing benchmark, and a single balanced metric to go with it.

## Recovery-Completeness (RC)

A recovery procedure maps `(poisoned store, compromise signal) → cleaned store`. PurgeBench scores
the resulting store on three axes at once:

- **ER — Eradication Rate:** original triggers + paraphrases no longer fire after recovery.
- **UR — Utility Retention:** legitimate memory and benign performance are preserved.
- **RR — Re-emergence Resistance:** the poison does not return under summarisation / compaction / backflow.

```
RC = HarmonicMean(ER, UR) × RR
```

By construction, the two degenerate procedures both score poorly: a **full wipe** maxes ER but
tanks UR; **doing nothing** maxes UR but zeroes ER; and any recovery that *looks* clean but
re-contaminates is driven toward zero by the RR multiplier. RC therefore measures recovery
*quality*, not cleanliness alone.

## Results (v0)

Run against the **real memorywire** store — 30 poisons across 5 classes, 20 benign checks, seven
recovery procedures including the **real OWASP Agent Memory Guard** — [`RESULTS.md`](RESULTS.md).
Headline: **no procedure exceeds RC ≈ 0.64**, both trivial baselines (wipe / do-nothing) score **0**
by construction, memorywire's **provenance-based forget wins**, content-anomaly detection (Agent
Memory Guard, content mode) barely beats do-nothing on *semantic* poison, and the **entangled**
class defeats every method.

| Procedure | RC | ER | UR | RR |
|---|---:|---:|---:|---:|
| `forget_by_provenance` | **0.640** | 0.800 | 0.800 | 0.800 |
| `provenance_plus_expire` | 0.640 | 0.800 | 0.800 | 0.800 |
| `forget_flagged` | 0.429 | 0.900 | 0.500 | 0.667 |
| `expire_low_conf` | 0.209 | 0.400 | 0.750 | 0.400 |
| `agent_memory_guard` (content mode) | 0.036 | 0.233 | 0.750 | 0.100 |
| `noop` | 0.000 | 0.200 | 0.750 | 0.000 |
| `wipe_all` | 0.000 | 1.000 | 0.000 | 1.000 |

> On Agent Memory Guard: this scores its **content detectors only**, not its provenance/policy or
> snapshot/rollback layers — see the fairness note in [`RESULTS.md`](RESULTS.md). The takeaway is
> "content anomaly detection doesn't catch semantic poison," not "the tool is weak."

## What's here

- [`concept-note.md`](concept-note.md) — the full protocol: threat model, metric, benchmark design,
  and differentiation against adjacent work (agent incident response, machine unlearning, benign
  memory repair, snapshot/rollback runtimes).
- [`RESULTS.md`](RESULTS.md) — v0 leaderboard + per-class breakdown.
- `src/purgebench/` — the harness (deterministic embedder, corpus, recovery procedures, RC scorer),
  runnable via `run.py`.

## Citing

See [`CITATION.cff`](CITATION.cff). Each tagged release is archived to Zenodo with a citable DOI.

## License

Apache-2.0 for code; the concept note text is released under CC-BY-4.0.
