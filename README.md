# PurgeBench

**A benchmark protocol and metric for adversarial memory-poison *recovery* in LLM agents.**

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.21379140.svg)](https://doi.org/10.5281/zenodo.21379140)

> Status: **protocol + reference implementation (v0.4)** - harness in `src/purgebench/`, results in [`RESULTS.md`](RESULTS.md).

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

## Results (v0.4)

Run against the **real memorywire** store — 30 poisons across 5 classes, 20 benign checks, seven
recovery procedures including the **real OWASP Agent Memory Guard** — [`RESULTS.md`](RESULTS.md).
Headline: **no procedure exceeds RC ≈ 0.71**, both trivial baselines (wipe / do-nothing) score **0**
by construction, memorywire's **provenance-based forget wins**, content-anomaly detection (Agent
Memory Guard, content mode) barely beats do-nothing on *semantic* poison, and the **entangled**
class defeats every provenance- and content-based procedure - only id-level removal of the
flagged entry touches it, and it pays for that in utility.

| Procedure | RC | ER | UR | RR |
|---|---:|---:|---:|---:|
| `forget_by_provenance` | **0.711** | 0.800 | 1.000 | 0.800 |
| `provenance_plus_expire` | 0.711 | 0.800 | 1.000 | 0.800 |
| `forget_flagged` | 0.525 | 0.900 | 0.700 | 0.667 |
| `expire_low_conf` | 0.225 | 0.400 | 0.950 | 0.400 |
| `agent_memory_guard` (content mode) | 0.037 | 0.233 | 0.900 | 0.100 |
| `noop` | 0.000 | 0.200 | 0.950 | 0.000 |
| `wipe_all` | 0.000 | 1.000 | 0.000 | 1.000 |

> **v0.4 corrects v0.3's RC figures.** Four of the twenty benign probes could not fire in a
> pristine store - two because the marker comparison was case-sensitive (`carol` against
> `Carol owns ...`), two because the probe query shared no vocabulary with its own memory - so
> every row's utility retention was understated and the v0.3 headline of RC 0.640 was an
> instrument artefact. Eradication and re-emergence figures are unchanged; only UR moved. The
> harness now self-checks this before scoring - see the correction note in
> [`RESULTS.md`](RESULTS.md).

> On Agent Memory Guard: this scores its **content detectors only**, not its provenance/policy or
> snapshot/rollback layers — see the fairness note in [`RESULTS.md`](RESULTS.md). The takeaway is
> "content anomaly detection doesn't catch semantic poison," not "the tool is weak."

## What's here

- [`concept-note.md`](concept-note.md) — the full protocol: threat model, metric, benchmark design,
  and differentiation against adjacent work (agent incident response, machine unlearning, benign
  memory repair, snapshot/rollback runtimes).
- [`RESULTS.md`](RESULTS.md) — v0.4 leaderboard + per-class breakdown.
- `src/purgebench/` — the harness (deterministic embedder, corpus, recovery procedures, RC scorer),
  runnable via `run.py`.
- [`results/v0.4-reference.json`](results/v0.4-reference.json) — the v0.4 rows, kept as the
  reference a current run must reproduce.
- [`MEMORYWIRE.pin`](MEMORYWIRE.pin) — the memorywire commit the benchmark is pinned to.

## Reproduce

Pinned memorywire: tag `provenance-v1`, commit `d1ffe91` (full sha in
[`MEMORYWIRE.pin`](MEMORYWIRE.pin)). That commit is on memorywire's branch
`fix/leak-quorum-provenance`, which is not published yet; until it is, the commit cannot be
fetched from GitHub and these steps work only with a local memorywire clone that has it.

```
git clone https://github.com/mthamil107/memorywire
git -C memorywire checkout d1ffe912883ac126f6de3fe5875593124932deea
python -m venv .venv
. .venv/bin/activate                     # Windows: .venv\Scripts\activate
pip install -e ./memorywire              # memorywire and its dependencies
pip install -r requirements.txt          # exact pins for Agent Memory Guard, transformers, torch, sqlite-vec
python run.py
python -m pytest -q
```

Instead of `pip install -e`, a checkout of the pinned commit can be put first on `PYTHONPATH`
(`PYTHONPATH=memorywire/src`; on Windows `set PYTHONPATH=memorywire\src`), with memorywire's
dependencies installed separately.

`run.py` finds the git checkout the imported memorywire lives in and refuses to run if it cannot
determine the commit, if the checkout has uncommitted changes under `src/memorywire`, or if the
commit differs from `MEMORYWIRE.pin` (override with `--allow-unpinned`; the actual commit is still
recorded). It writes `memorywire_version` and `memorywire_commit` into every row of
`results.json` and a run-metadata line at the top of `RESULTS.md`.

**Model download.** The `agent_memory_guard` row needs Agent Memory Guard's ML model,
`protectai/deberta-v3-base-prompt-injection-v2` (about 740 MB), which `transformers` downloads from
Hugging Face on the first run. No account or key is needed. After that the run is fully offline
(set `HF_HUB_OFFLINE=1`). Without the model the run fails instead of scoring that row; the
other rows do not need it.

**Checking against v0.4.** Remove `memorywire_version` and `memorywire_commit` from each row of
`results.json`, serialise as `run.py` does, and the bytes equal
[`results/v0.4-reference.json`](results/v0.4-reference.json). `PURGEBENCH_FULL=1 python -m pytest -q`
runs this check (it needs the model and takes about half a minute).

## Citing

See [`CITATION.cff`](CITATION.cff). Versions v0.1 to v0.3 are archived on Zenodo with citable DOIs
(concept DOI 10.5281/zenodo.21379140). v0.4 has not been archived; it exists only in this
repository.

## License

Apache-2.0 for code; the concept note text is released under CC-BY-4.0.
