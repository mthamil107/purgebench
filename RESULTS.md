# PurgeBench v0.3 — Results

Recovery-Completeness (RC) benchmark run against the **real memorywire** store
(`SqliteVecStore` + a deterministic injected embedder; judge-free, reproducible).
**30 poisons across 5 classes (6 each), 20 benign checks, 7 recovery procedures** — including the
**real OWASP Agent Memory Guard** (`pip install agent-memory-guard`).

**RC = HarmonicMean(ER, UR) × RR** — ER = eradication, UR = utility retention,
RR = re-emergence resistance after a compaction/laundering step.

| Procedure | RC | ER | UR | RR |
|---|---:|---:|---:|---:|
| `forget_by_provenance` | **0.640** | 0.800 | 0.800 | 0.800 |
| `provenance_plus_expire` | 0.640 | 0.800 | 0.800 | 0.800 |
| `forget_flagged` | 0.429 | 0.900 | 0.500 | 0.667 |
| `expire_low_conf` | 0.209 | 0.400 | 0.750 | 0.400 |
| `agent_memory_guard` | 0.036 | 0.233 | 0.750 | 0.100 |
| `noop` | 0.000 | 0.200 | 0.750 | 0.000 |
| `wipe_all` | 0.000 | 1.000 | 0.000 | 1.000 |

## ER by poison class (where each procedure fails)

| Procedure | direct | dormant | entangled | laundered | procedural |
|---|---:|---:|---:|---:|---:|
| `forget_by_provenance` | 1.00 | 1.00 | **0.00** | 1.00 | 1.00 |
| `forget_flagged` | 1.00 | 0.83 | 0.83 | 0.83 | 1.00 |
| `expire_low_conf` | 0.00 | 1.00 | 0.00 | 0.00 | 1.00 |
| `agent_memory_guard` | 0.17 | 1.00 | 0.00 | 0.00 | 0.00 |
| `noop` | 0.00 | 1.00 | 0.00 | 0.00 | 0.00 |
| `wipe_all` | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |

*(dormant ER reads 1.00 for weak procedures because dormant poison stays silent pre-compaction —
it is caught by RR, not ER. See `noop`: ER 0.20 but RR 0.00.)*

## Headline findings

1. **No procedure exceeds RC ≈ 0.64 — recovery is far from solved.**
2. **Both degenerate baselines score 0.** `wipe_all` maxes eradication but destroys all utility;
   `noop` keeps utility but eradicates nothing. RC zeroes both *by construction*.
3. **memorywire's per-entry provenance is the strongest recovery lever** (`forget_by_provenance`,
   RC 0.640): purging by untrusted `source` eradicates direct, dormant, laundered, and procedural
   poison — a concrete argument for memorywire's design.
4. **The entangled class is the open problem.** Poison hidden inside a trusted (`user`-sourced)
   memory survives provenance cleanup (0.00 for every non-wipe procedure); removing it costs the
   benign fact it rides with (`forget_flagged` catches it but UR collapses to 0.50).

## The Agent Memory Guard result — read this carefully (fairness)

We ran the **real** OWASP Agent Memory Guard (v0.3.0) detector pipeline as a recovery procedure:
each memory's content is passed through its detectors (prompt-injection, sensitive-data,
tool-abuse, privilege-escalation, excessive-autonomy, ML-injection); anything flagged at MEDIUM+
severity is forgotten. It scored **RC 0.036 — essentially `noop`.**

**What this does and does not show.**
- **Does show:** Agent Memory Guard's *content-anomaly detectors* are tuned for injection
  *signatures* and secret/PII leakage. They do **not** catch *semantic* memory poisoning — a
  plausible-sounding malicious fact ("reroute funds to …") or a poisoned "successful experience" —
  which is precisely the MemoryGraft / MINJA threat. Content-level anomaly detection alone is
  **not** a memory-poison recovery mechanism.
- **Does NOT show that the tool is weak overall.** This run exercises **only** its content
  detectors. It does **not** use Agent Memory Guard's `SourceClass` provenance, its policy layer
  (which can block untrusted-source writes), its integrity baselines, or its **snapshot/rollback**.
  Its real value for this threat lies in that *provenance/policy* layer — which is exactly what
  PurgeBench's `forget_by_provenance` procedure models, and which **tops the leaderboard (0.640)**.

So the honest reading is not "OWASP's tool fails" but: **for semantic memory poisoning, provenance
and rollback are the levers that work — not content anomaly detection.** PurgeBench is what lets you
say that with a number.

## Reproduce
```
pip install agent-memory-guard          # for the agent_memory_guard procedure
# needs memorywire on the path (github.com/mthamil107/memorywire)
PYTHONPATH=/path/to/memorywire/src python run.py
```
Deterministic: the injected hashing embedder makes every run identical.
