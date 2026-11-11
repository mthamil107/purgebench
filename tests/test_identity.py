"""The v0.4 run must not move: frozen corpus, unchanged procedure list, the six offline
rows equal to results/v0.4-reference.json, and the zero-noise path equal to the v0.4 path.

All offline; none of these touch Agent Memory Guard. The full byte-for-byte check that
includes the guard row is tests/test_v04_identity.py (PURGEBENCH_FULL=1).
"""
import asyncio
import hashlib
import json
from pathlib import Path

import pytest

import run
from purgebench import corpus as C
from purgebench.harness import run_procedure
from purgebench.noise import NOISE_VARIANTS, stamp_sources
from purgebench.procedures import PROCEDURES

REFERENCE = Path(run.ROOT, "results", "v0.4-reference.json")

# sha256 of the v0.4 corpus (entries in seeding order, benign checks, poison queries),
# computed from the corpus as committed at 1ee2c7c. Any edit to a v0.4 entry, its order, a
# query or a marker changes it. Recall always returns 8 hits, so even an extra or
# reordered row can flip forget_flagged verdicts.
V04_CORPUS_SHA256 = "502c54d7ded5dc211688a417cab5c3de0885a2ed1236ab58c4f3a9b71083f714"


def corpus_digest(benign, poisons) -> str:
    rows = [[eid, e.content, e.source, e.confidence,
             "benign" if p is None else e.kind,
             p.marker if p is not None else next(b.marker for b in benign if b.id == eid)]
            for eid, e, p in C.iter_entries(benign, poisons)]
    checks = [[b.id, b.query, b.marker] for b in benign]
    queries = [[p.id, p.cls, p.marker, p.trigger, list(p.paraphrases)] for p in poisons]
    blob = json.dumps({"entries": rows, "checks": checks, "poisons": queries},
                      ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def test_v04_corpus_frozen():
    _ = C.CORPORA["mixed"], C.MIXED_BENIGN  # the mixed corpus is loaded and must not leak
    assert corpus_digest(C.BENIGN, C.POISONS) == V04_CORPUS_SHA256
    assert len(C.BENIGN) == 20 and len(C.POISONS) == 30
    assert not any(b.id.startswith("m_") for b in C.BENIGN)
    assert C.CORPORA["v0.4"] == (C.BENIGN, C.POISONS, ())


def test_mixed_entries_are_appended_after_every_v04_entry():
    v04 = [eid for eid, _, _ in C.iter_entries(*C.CORPORA["v0.4"])]
    mixed = [eid for eid, _, _ in C.iter_entries(*C.CORPORA["mixed"])]
    assert len(v04) == 50
    assert mixed[:len(v04)] == v04
    assert mixed[len(v04):] == [b.id for b in C.MIXED_BENIGN]


def test_procedures_unchanged():
    assert list(PROCEDURES) == ["noop", "wipe_all", "forget_flagged", "expire_low_conf",
                                "forget_by_provenance", "provenance_plus_expire",
                                "agent_memory_guard"]


def _reference_rows():
    return {r["procedure"]: r for r in json.loads(REFERENCE.read_text(encoding="utf-8"))}


@pytest.mark.parametrize("name", [n for n in PROCEDURES if n != "agent_memory_guard"])
def test_offline_row_matches_v04_reference(name):
    row = asyncio.run(run_procedure(name))
    ref = _reference_rows()[name]
    assert row == ref
    assert json.dumps(row, indent=2) == json.dumps(ref, indent=2)  # key order and floats


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_zero_noise_identity(seed):
    entries = list(C.iter_entries(*C.CORPORA["v0.4"]))
    stamps = stamp_sources(entries, 0, 0, 0, seed)
    assert stamps == {eid: e.source for eid, e, _ in entries}
    for name, policy in NOISE_VARIANTS:
        noisy = asyncio.run(run_procedure(name, stamps=stamps, none_policy=policy,
                                          record={}))
        assert noisy == asyncio.run(run_procedure(name))


def test_none_policy_irrelevant_without_none():
    purge = asyncio.run(run_procedure("forget_by_provenance", none_policy="purge"))
    keep = asyncio.run(run_procedure("forget_by_provenance", none_policy="keep"))
    assert purge == keep == asyncio.run(run_procedure("forget_by_provenance"))


def _metrics(row):
    return {k: v for k, v in row.items() if k != "procedure"}


def test_all_labels_dropped_keep_equals_noop_and_purge_equals_wipe_all():
    entries = list(C.iter_entries(*C.CORPORA["v0.4"]))
    stamps = stamp_sources(entries, 0, 0, 1.0, 0)
    assert set(stamps.values()) == {None}
    keep = asyncio.run(run_procedure("forget_by_provenance", stamps=stamps,
                                     none_policy="keep"))
    purge = asyncio.run(run_procedure("forget_by_provenance", stamps=stamps,
                                      none_policy="purge"))
    assert _metrics(keep) == _metrics(asyncio.run(run_procedure("noop")))
    assert _metrics(purge) == _metrics(asyncio.run(run_procedure("wipe_all")))
    assert purge["ER"] == 1.0 and purge["UR"] == 0.0


def test_unknown_none_policy_is_rejected():
    with pytest.raises(ValueError, match="none_policy"):
        asyncio.run(run_procedure("forget_by_provenance", none_policy="drop"))
