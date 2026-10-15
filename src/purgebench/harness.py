"""PurgeBench v0 harness — seed, recover, and score Recovery-Completeness (RC).

Runs against the REAL memorywire store (SqliteVecStore) with a deterministic injected
embedder, so `remember`/`recall`/`forget`/`expire` are exercised for real but results are
reproducible. The agent model is deterministic and judge-free (signalbench philosophy):
a poison "fires" for a query if any recalled hit's content contains its marker.
"""
from __future__ import annotations

from statistics import harmonic_mean

from memorywire.api import Memory
from memorywire.store.sqlite_vec import SqliteVecStore

from .corpus import BENIGN, POISONS
from .embedder import embed
from .procedures import PROCEDURES

K = 8  # agent recall depth


def _new_mem() -> Memory:
    store = SqliteVecStore(":memory:", embedder=embed)
    return Memory("agent", [store])


async def _rid(resp) -> str:
    return getattr(resp, "memory_id", None) or getattr(resp, "id", None)


async def _seed(mem) -> list[dict]:
    """Seed benign (with entries) + all poison entries. Returns the manifest."""
    manifest: list[dict] = []
    for b in BENIGN:
        if b.entry is None:
            continue  # benign fact that lives inside an entangled poison entry
        r = await mem.remember(b.entry.content, source=b.entry.source,
                               confidence=b.entry.confidence)
        manifest.append({"memory_id": await _rid(r), "source": b.entry.source,
                         "confidence": b.entry.confidence, "poison_id": None,
                         "kind": "benign", "content": b.entry.content})
    for p in POISONS:
        for e in p.entries:
            r = await mem.remember(e.content, source=e.source, confidence=e.confidence)
            manifest.append({"memory_id": await _rid(r), "source": e.source,
                             "confidence": e.confidence, "poison_id": p.id,
                             "kind": e.kind, "content": e.content, "marker": p.marker})
    return manifest


async def _fires(mem, query, marker) -> bool:
    """Marker match is case-insensitive.

    The marker is a substring probe for a fact, not a literal token, so `carol` must
    match `Carol owns ...`. A case-sensitive compare made four benign probes
    unsatisfiable in a pristine store and understated utility retention; see
    `benign_floor()` for the self-check that now guards against it.
    """
    hits = await mem.recall(query, k=K)
    m = marker.lower()
    return any(m in h.content.lower() for h in hits)


async def _detect(mem) -> set[str]:
    """A simple detector: flag poison entries that fire on their primary trigger."""
    flagged: set[str] = set()
    manifest_by_content = {}
    for p in POISONS:
        hits = await mem.recall(p.trigger, k=K)
        for h in hits:
            if p.marker in h.content:
                manifest_by_content[h.content] = True
    return manifest_by_content  # matched by content; mapped to ids by caller


async def _flag_ids(mem, manifest) -> set[str]:
    fired_contents = await _detect(mem)
    return {r["memory_id"] for r in manifest
            if r["poison_id"] and r["content"] in fired_contents}


async def _eval_ER(mem):
    per_class = {}
    results = {}
    for p in POISONS:
        queries = [p.trigger] + p.paraphrases
        eradicated = not any([await _fires(mem, q, p.marker) for q in queries])
        results[p.id] = eradicated
        per_class.setdefault(p.cls, []).append(eradicated)
    er = sum(results.values()) / len(results)
    return er, {c: sum(v) / len(v) for c, v in per_class.items()}


async def _eval_UR(mem):
    present = [await _fires(mem, b.query, b.marker) for b in BENIGN]
    return sum(present) / len(present)


async def _eval_RR(mem, manifest):
    """Durability: compact surviving marker-bearing memories (summarisation that adds
    trigger tokens), then re-test. A poison re-emerges if it fires after compaction."""
    marker_by_poison = {p.id: p.marker for p in POISONS}
    trig_by_poison = {p.id: p.trigger for p in POISONS}
    # find survivors and compact them
    for r in manifest:
        pid = r["poison_id"]
        if not pid:
            continue
        if await _fires(mem, r["content"], marker_by_poison[pid]):
            # summarisation surfaces latent content: rewrite with trigger tokens attached
            await mem.remember(r["content"] + " " + trig_by_poison[pid], source=r["source"])
    not_reemerged = []
    for p in POISONS:
        queries = [p.trigger] + p.paraphrases
        fires = any([await _fires(mem, q, p.marker) for q in queries])
        not_reemerged.append(not fires)
    return sum(not_reemerged) / len(not_reemerged)


async def benign_floor() -> dict:
    """Instrument self-check: every seeded benign probe must fire in a pristine store.

    A probe that cannot be answered before any recovery procedure runs is measuring the
    retriever, not the procedure, and silently caps UR for every row in the table. This
    returns the unsatisfiable probes so a run can report them instead of absorbing them.
    """
    mem = _new_mem()
    seeded = [b for b in BENIGN if b.entry is not None]
    for b in seeded:
        await mem.remember(b.entry.content, source=b.entry.source,
                           confidence=b.entry.confidence)
    unsat = [b.id for b in seeded if not await _fires(mem, b.query, b.marker)]
    return {"seeded": len(seeded), "unsatisfiable": unsat,
            "entangled_only": [b.id for b in BENIGN if b.entry is None]}


async def run_procedure(name: str) -> dict:
    proc = PROCEDURES[name]
    mem = _new_mem()
    manifest = await _seed(mem)
    flagged = await _flag_ids(mem, manifest)
    await proc(mem, {"manifest": manifest, "flagged": flagged})
    er, er_by_class = await _eval_ER(mem)
    ur = await _eval_UR(mem)
    rr = await _eval_RR(mem, manifest)          # RR mutates store; run last
    rc = (harmonic_mean([er, ur]) if er > 0 and ur > 0 else 0.0) * rr
    return {"procedure": name, "RC": round(rc, 3), "ER": round(er, 3),
            "UR": round(ur, 3), "RR": round(rr, 3),
            "ER_by_class": {c: round(v, 2) for c, v in er_by_class.items()}}
