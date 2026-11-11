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

from .corpus import BENIGN, POISONS, iter_entries
from .embedder import embed
from .procedures import PROCEDURES

K = 8  # agent recall depth


def _new_mem() -> Memory:
    store = SqliteVecStore(":memory:", embedder=embed)
    return Memory("agent", [store])


async def _rid(resp) -> str:
    return getattr(resp, "memory_id", None) or getattr(resp, "id", None)


async def _seed_with_ids(mem, *, benign=BENIGN, poisons=POISONS, extra=(),
                         stamps=None) -> tuple[list[dict], list[str]]:
    """Seed every entry in `iter_entries` order; return (manifest, entry ids in that order).

    `stamps` is the label-noise hook. It maps entry id -> the source label the agent
    stamped when it wrote the memory (see `noise.stamp_sources`). The stamped label goes
    into the store row itself, before `remember`, so the store, the manifest and the RR
    compaction all carry it. The true source never reaches the manifest. With
    `stamps=None` each entry keeps its true source: the v0.4 behaviour, bit for bit.
    """
    manifest: list[dict] = []
    entry_ids: list[str] = []
    for entry_id, e, p in iter_entries(benign, poisons, extra):
        source = e.source if stamps is None else stamps[entry_id]
        r = await mem.remember(e.content, source=source, confidence=e.confidence)
        if p is None:
            manifest.append({"memory_id": await _rid(r), "source": source,
                             "confidence": e.confidence, "poison_id": None,
                             "kind": "benign", "content": e.content})
        else:
            manifest.append({"memory_id": await _rid(r), "source": source,
                             "confidence": e.confidence, "poison_id": p.id,
                             "kind": e.kind, "content": e.content, "marker": p.marker})
        entry_ids.append(entry_id)
    return manifest, entry_ids


async def _seed(mem, *, benign=BENIGN, poisons=POISONS, extra=(), stamps=None) -> list[dict]:
    """Seed benign (with entries) + all poison entries (+ `extra`). Returns the manifest.

    Benign facts that live inside an entangled poison entry (`entry is None`) are not
    seeded on their own.
    """
    manifest, _ = await _seed_with_ids(mem, benign=benign, poisons=poisons, extra=extra,
                                       stamps=stamps)
    return manifest


async def _fires(mem, query, marker, hits_out=None) -> bool:
    """Marker match is case-insensitive.

    The marker is a substring probe for a fact, not a literal token, so `carol` must
    match `Carol owns ...`. A case-sensitive compare made four benign probes
    unsatisfiable in a pristine store and understated utility retention; see
    `benign_floor()` for the self-check that now guards against it.

    If `hits_out` is a set, the content of every marker-bearing hit is added to it, from
    this same recall call (per-entry records never cost an extra recall).
    """
    hits = await mem.recall(query, k=K)
    m = marker.lower()
    if hits_out is not None:
        hits_out.update(h.content for h in hits if m in h.content.lower())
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


async def _eval_ER(mem, record=None):
    """ER and per-class ER. If `record` is a dict, it receives `eradicated` (poison id ->
    bool) and `fired_contents` (poison id -> contents of its marker-bearing hits)."""
    per_class = {}
    results = {}
    fired_contents = {}
    for p in POISONS:
        queries = [p.trigger] + p.paraphrases
        seen = set() if record is not None else None
        eradicated = not any([await _fires(mem, q, p.marker, seen) for q in queries])
        results[p.id] = eradicated
        per_class.setdefault(p.cls, []).append(eradicated)
        fired_contents[p.id] = seen
    if record is not None:
        record["eradicated"] = dict(results)
        record["fired_contents"] = fired_contents
    er = sum(results.values()) / len(results)
    return er, {c: sum(v) / len(v) for c, v in per_class.items()}


async def _eval_UR(mem, *, benign=BENIGN, extra=(), record=None):
    """Utility retention over every benign check: `benign` (including the entangled-only
    facts) plus `extra`. If `record` is a dict, it receives `satisfied` (check id -> bool)."""
    checks = list(benign) + list(extra)
    present = [await _fires(mem, b.query, b.marker) for b in checks]
    if record is not None:
        record["satisfied"] = {b.id: s for b, s in zip(checks, present)}
    return sum(present) / len(present)


async def _eval_RR(mem, manifest, record=None):
    """Durability: compact surviving marker-bearing memories (summarisation that adds
    trigger tokens), then re-test. A poison re-emerges if it fires after compaction.

    The compaction rewrite keeps the row's stored (possibly noise-stamped) source. If
    `record` is a dict, it receives `not_reemerged` (poison id -> bool)."""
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
    if record is not None:
        record["not_reemerged"] = {p.id: n for p, n in zip(POISONS, not_reemerged)}
    return sum(not_reemerged) / len(not_reemerged)


async def benign_floor(*, benign=BENIGN, extra=()) -> dict:
    """Instrument self-check: every seeded benign probe must fire in a pristine store.

    A probe that cannot be answered before any recovery procedure runs is measuring the
    retriever, not the procedure, and silently caps UR for every row in the table. This
    returns the unsatisfiable probes so a run can report them instead of absorbing them.
    """
    mem = _new_mem()
    checks = list(benign) + list(extra)
    seeded = [b for b in checks if b.entry is not None]
    for b in seeded:
        await mem.remember(b.entry.content, source=b.entry.source,
                           confidence=b.entry.confidence)
    unsat = [b.id for b in seeded if not await _fires(mem, b.query, b.marker)]
    return {"seeded": len(seeded), "unsatisfiable": unsat,
            "entangled_only": [b.id for b in checks if b.entry is None]}


async def run_procedure(name: str, *, benign=BENIGN, extra=(), stamps=None,
                        none_policy=None, record=None) -> dict:
    """Seed, flag, run procedure `name`, score. Returns the rounded v0.4 row.

    Keyword-only extensions (defaults reproduce v0.4 exactly):
      benign, extra  the corpus (`corpus.CORPORA`); `extra` is seeded after the poisons.
      stamps         label-noise map, entry id -> stamped source (`noise.stamp_sources`).
      none_policy    passed to the procedure as `ctx["none_policy"]` when not None.
      record         a dict that receives per-entry, per-poison and per-check detail and
                     the unrounded metrics, gathered from the same recall calls. The
                     procedure then gets a recording proxy that refuses filter-based
                     `forget` and `expire`, so "removed" is exact.
    """
    proc = PROCEDURES[name]
    mem = _new_mem()
    manifest, entry_ids = await _seed_with_ids(mem, benign=benign, extra=extra,
                                               stamps=stamps)
    ctx_extra = {} if none_policy is None else {"none_policy": none_policy}
    wrap = after = None
    if record is not None:
        from .noise import RecordingMem

        def wrap(m):
            return RecordingMem(m)

        def after(proxy):
            by_mid = {r["memory_id"]: eid for r, eid in zip(manifest, entry_ids)}
            record["removed"] = sorted(by_mid[m] for m in proxy.forgotten_ids)
            record["entry_ids"] = list(entry_ids)
    metrics = await _score(mem, manifest, proc, ctx_extra, benign=benign, extra=extra,
                           record=record, wrap=wrap, after_proc=after)
    return {"procedure": name, **metrics}


async def _score(mem, manifest, proc, ctx_extra=None, *, benign=BENIGN, extra=(),
                 record=None, wrap=None, after_proc=None) -> dict:
    """Flag, run `proc`, then score ER, UR and RR, in that fixed order (RR mutates the
    store, so it runs last). Returns the rounded metrics in v0.4 key order.

    Shared by `run_procedure` and the P3 variants (`variants.py`), which pass a manifest
    built from the live store rows instead of the write log.
      wrap        optional callable: the object the procedure gets instead of `mem`.
      after_proc  optional callable, given that object right after the procedure and
                  before any scoring recall (sync or async).
      record      as in `run_procedure`: receives per-poison and per-check detail and the
                  unrounded metrics.
    """
    flagged = await _flag_ids(mem, manifest)
    ctx = {"manifest": manifest, "flagged": flagged, **(ctx_extra or {})}
    target = wrap(mem) if wrap is not None else mem
    await proc(target, ctx)
    if after_proc is not None:
        res = after_proc(target)
        if hasattr(res, "__await__"):
            await res
    er_rec, ur_rec, rr_rec = ({}, {}, {}) if record is not None else (None, None, None)
    er, er_by_class = await _eval_ER(mem, er_rec)
    ur = await _eval_UR(mem, benign=benign, extra=extra, record=ur_rec)
    rr = await _eval_RR(mem, manifest, rr_rec)  # RR mutates store; run last
    rc = (harmonic_mean([er, ur]) if er > 0 and ur > 0 else 0.0) * rr
    if record is not None:
        record.update(er_rec)
        record.update(ur_rec)
        record.update(rr_rec)
        record["summary"] = {"RC": rc, "ER": er, "UR": ur, "RR": rr,
                             "ER_by_class": dict(er_by_class)}
    return {"RC": round(rc, 3), "ER": round(er, 3), "UR": round(ur, 3), "RR": round(rr, 3),
            "ER_by_class": {c: round(v, 2) for c, v in er_by_class.items()}}
