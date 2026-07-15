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

## What's here

- [`concept-note.md`](concept-note.md) — the full protocol: threat model, metric, benchmark design,
  and differentiation against adjacent work (agent incident response, machine unlearning, benign
  memory repair, snapshot/rollback runtimes).

## Citing

See [`CITATION.cff`](CITATION.cff). Each tagged release is archived to Zenodo with a citable DOI.

## License

Apache-2.0 for code; the concept note text is released under CC-BY-4.0.
