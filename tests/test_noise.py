"""Label-noise model, per-seed records, aggregation, variant mode and the mixed corpus.
All offline; the guard procedure is never run."""
import asyncio
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import run
from purgebench import corpus as C
from purgebench import noise, procedures
from purgebench.harness import K, _fires, _new_mem, benign_floor, run_procedure

V04 = list(C.iter_entries(*C.CORPORA["v0.4"]))
MIXED = list(C.iter_entries(*C.CORPORA["mixed"]))
COMMITTED_NOISE = Path(run.ROOT, "results", "noise")
MW = {"version": "v-test", "commit": "0" * 40}


# --- noise model ---------------------------------------------------------------------

def test_stamps_deterministic():
    assert noise.stamp_sources(V04, .25, .25, .25, 7) == noise.stamp_sources(V04, .25, .25,
                                                                             .25, 7)
    assert noise.stamp_sources(V04, .25, .25, .25, 7) != noise.stamp_sources(V04, .25, .25,
                                                                             .25, 8)


def test_stamps_independent_of_hash_seed():
    code = ("import json; from purgebench import corpus as C, noise; "
            "e = list(C.iter_entries(*C.CORPORA['mixed'])); "
            "print(json.dumps(noise.stamp_sources(e, .3, .3, .3, 5)))")
    outs = []
    path = os.pathsep.join([str(Path(run.ROOT, "src")), os.environ.get("PYTHONPATH", "")])
    for hs in ("1", "2"):
        env = {**os.environ, "PYTHONHASHSEED": hs, "PYTHONPATH": path}
        outs.append(subprocess.run([sys.executable, "-c", code], capture_output=True,
                                   text=True, check=True, env=env,
                                   cwd=run.ROOT).stdout)
    assert outs[0] == outs[1] and outs[0].strip()


def _flipped(stamps, entries):
    return {eid for eid, e, _ in entries if stamps[eid] != e.source}


@pytest.mark.parametrize("axis", ["p", "q", "r"])
def test_stamps_nested_across_levels(axis):
    for seed in range(10):
        prev = set()
        for v in noise.LEVELS:
            kw = {"p": 0.0, "q": 0.0, "r": 0.0, axis: v}
            cur = _flipped(noise.stamp_sources(V04, kw["p"], kw["q"], kw["r"], seed), V04)
            assert prev <= cur
            prev = cur


def test_v04_entries_get_the_same_draws_in_the_mixed_corpus():
    for seed in range(5):
        a = noise.stamp_sources(V04, .3, .3, .3, seed)
        b = noise.stamp_sources(MIXED, .3, .3, .3, seed)
        assert {k: b[k] for k in a} == a


def test_populations():
    untrusted_poison = {eid for eid, e, p in V04
                        if p is not None and e.source in C.UNTRUSTED_SOURCES}
    trusted_benign = {eid for eid, e, p in V04 if p is None}
    entangled = {eid for eid, _, p in V04 if p is not None and p.cls == "entangled"}
    assert len(untrusted_poison) == 30 and len(trusted_benign) == 14 and len(entangled) == 6
    for seed in range(10):
        sp = noise.stamp_sources(V04, 1.0, 0, 0, seed)
        assert _flipped(sp, V04) == untrusted_poison
        assert all(sp[e] == "user" for e in untrusted_poison)
        sq = noise.stamp_sources(V04, 0, 1.0, 0, seed)
        assert _flipped(sq, V04) == trusted_benign
        assert all(sq[e] == "web_page" for e in trusted_benign)
        sr = noise.stamp_sources(V04, 0, 0, 1.0, seed)
        assert set(sr.values()) == {None}
        # q never reaches mixed entries: they are already untrusted
        sm = noise.stamp_sources(MIXED, 0, 1.0, 0, seed)
        assert all(sm[b.id] == b.entry.source for b in C.MIXED_BENIGN)


def test_parse_seeds_and_probabilities():
    assert noise.parse_seeds("0-9") == list(range(10))
    assert noise.parse_seeds("5,1,1,0") == [0, 1, 5]
    assert noise.parse_seeds("0-2,7") == [0, 1, 2, 7]
    for bad in ("3-1", "", "a", "-1"):
        with pytest.raises(ValueError):
            noise.parse_seeds(bad)
    assert noise.parse_prob("0.25") == 0.25
    for bad in ("nan", "-0.1", "1.5"):
        with pytest.raises(ValueError):
            noise.parse_prob(bad)


def test_grid_and_variants():
    assert len(noise.NOISE_GRID) == 11 and noise.NOISE_GRID[0] == (0.0, 0.0, 0.0)
    assert (0.1, 0.1, 0.1) in noise.NOISE_GRID
    assert all(v[0] in procedures.PROCEDURES for v in noise.NOISE_VARIANTS)
    assert not any(v[0] == "agent_memory_guard" for v in noise.NOISE_VARIANTS)


def test_recording_proxy_refuses_unrecordable_removals():
    proxy = noise.RecordingMem(_new_mem())
    with pytest.raises(RuntimeError):
        asyncio.run(proxy.forget(filter={"source": "web_page"}))
    with pytest.raises(RuntimeError):
        asyncio.run(proxy.expire({"confidence_below": 0.75}))


# --- per-seed records ---------------------------------------------------------------

def _lines(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def test_jsonl_records_complete_reproducible_and_lf(tmp_path):
    a = asyncio.run(noise.run_seed("v0.4", 0.25, 0.1, 0.1, 3, tmp_path / "a", MW))
    b = asyncio.run(noise.run_seed("v0.4", 0.25, 0.1, 0.1, 3, tmp_path / "b", MW))
    data = a.read_bytes()
    assert data == b.read_bytes()
    assert b"\r" not in data and b"memory_id" not in data
    assert a.relative_to(tmp_path / "a").as_posix() == "v0.4/p0.25_q0.10_r0.10/seed-3.jsonl"
    lines = _lines(a)
    assert lines[0]["type"] == "meta" and lines[0]["n_entries"] == 50
    kinds = [ln["type"] for ln in lines[1:]]
    assert kinds.count("summary") == 4 and kinds.count("entry") == 4 * 50
    assert kinds.count("poison") == 4 * 30 and kinds.count("check") == 4 * 20
    entry = next(ln for ln in lines if ln["type"] == "entry")
    assert list(entry) == ["type", "procedure", "none_policy", "entry_id", "owner_id", "cls",
                           "kind", "true_source", "stamped_source", "removed", "fires_after"]
    # the records agree with the scored row
    _, summaries = noise._verify_and_summarise(a)
    stamps = noise.stamp_sources(V04, 0.25, 0.1, 0.1, 3)
    for proc, pol in noise.NOISE_VARIANTS:
        row = asyncio.run(run_procedure(proc, stamps=stamps, none_policy=pol))
        assert round(summaries[(proc, pol)]["RC"], 3) == row["RC"]
    # removed? is exact: forget_by_provenance (keep) removes exactly the untrusted stamps
    keep = [ln for ln in lines if ln["type"] == "entry" and ln["none_policy"] == "keep"]
    assert {ln["entry_id"] for ln in keep if ln["removed"]} == \
        {ln["entry_id"] for ln in keep if ln["stamped_source"] in C.UNTRUSTED_SOURCES}
    noop = [ln for ln in lines if ln["type"] == "entry" and ln["procedure"] == "noop"]
    assert not any(ln["removed"] for ln in noop)


def test_aggregator_rejects_a_summary_that_disagrees_with_its_records(tmp_path):
    path = asyncio.run(noise.run_seed("v0.4", 0.1, 0, 0, 0, tmp_path, MW))
    lines = _lines(path)
    for ln in lines:
        if ln["type"] == "summary":
            ln["RC"] += 0.001
            break
    path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    with pytest.raises(ValueError, match="does not match"):
        noise._verify_and_summarise(path)


@pytest.mark.skipif(not COMMITTED_NOISE.is_dir(), reason="no committed noise records")
def test_committed_reports_regenerate_from_committed_records(tmp_path):
    agg = noise.aggregate(COMMITTED_NOISE)
    noise.write_reports(agg, tmp_path)
    for name in ("noise-summary.json", "noise-table.md", "mixed.json"):
        assert (tmp_path / name).read_bytes() == Path(run.ROOT, "results", name).read_bytes()
    assert all(len(seeds) >= 10 for seeds in agg["seeds"].values())
    assert set(agg["seeds"]) == {"v0.4", "mixed"}


@pytest.mark.skipif(not COMMITTED_NOISE.is_dir(), reason="no committed noise records")
def test_reference_procedures_are_flat_under_noise():
    agg = noise.aggregate(COMMITTED_NOISE)
    for corpus in agg["seeds"]:
        for proc in ("forget_flagged", "noop"):
            cells = [r for r in agg["rows"] if r["corpus"] == corpus and r["procedure"] == proc]
            assert len({json.dumps([c[m] for m in ("RC", "ER", "UR", "RR")])
                        for c in cells}) == 1


# --- variant mode -------------------------------------------------------------------

def _forbid_side_effects(monkeypatch, tmp_path):
    def boom(*a, **k):
        raise AssertionError("agent_memory_guard must never run in variant mode")
    monkeypatch.setitem(procedures.PROCEDURES, "agent_memory_guard", boom)
    monkeypatch.setattr(procedures, "_amg_detectors", boom)
    monkeypatch.setattr(run, "RESULTS_JSON", tmp_path / "results.json")
    monkeypatch.setattr(run, "RESULTS_MD", tmp_path / "RESULTS.md")


def test_noise_mode_does_not_write_results_json(monkeypatch, tmp_path):
    _forbid_side_effects(monkeypatch, tmp_path)
    out = tmp_path / "results"
    asyncio.run(run.main(["--noise-p", "0.1", "--seeds", "0", "--out-dir", str(out)]))
    assert not (tmp_path / "results.json").exists() and not (tmp_path / "RESULTS.md").exists()
    written = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    assert written == ["noise/v0.4/p0.10_q0.00_r0.00/seed-0.jsonl"]
    assert b"\r" not in (out / written[0]).read_bytes()


def test_mixed_corpus_mode_does_not_write_results_json(monkeypatch, tmp_path):
    _forbid_side_effects(monkeypatch, tmp_path)
    out = tmp_path / "results"
    asyncio.run(run.main(["--corpus", "mixed", "--seeds", "0", "--out-dir", str(out)]))
    assert not (tmp_path / "results.json").exists()
    assert (out / "noise/mixed/p0.00_q0.00_r0.00/seed-0.jsonl").is_file()


@pytest.mark.parametrize("argv", [["--noise-p", "nan"], ["--noise-q", "1.5"],
                                  ["--seeds", "9-1"], ["--out-dir", "x"]])
def test_bad_variant_arguments_are_rejected(argv):
    with pytest.raises(SystemExit):
        asyncio.run(run.main(argv))


def test_plot_is_skipped_without_matplotlib(monkeypatch, tmp_path, capsys):
    monkeypatch.setitem(sys.modules, "matplotlib", None)
    assert noise.plot({"rows": [], "seeds": {"v0.4": [0]}}, tmp_path) == []
    assert "skipping plot" in capsys.readouterr().out


# --- mixed-provenance corpus --------------------------------------------------------

def _marker_hits(entries, marker):
    return [eid for eid, e, _ in entries if marker.lower() in e.content.lower()]


def test_mixed_markers_occur_in_exactly_one_entry():
    for b in C.MIXED_BENIGN:
        assert _marker_hits(MIXED, b.marker) == [b.id], b.id


def test_v04_marker_collisions_are_only_the_known_ones():
    # Entangled-only benign facts live inside their poison entry by design. `weekly`
    # (b_oncall_fact) also occurs in p_email's "weekly report": a v0.4 quirk, frozen.
    allowed = {"b_backup_fact": ["p_backup#0"], "b_audit_fact": ["p_audit#0"],
               "b_onboard_fact": ["p_onboard#0"], "b_expense_fact": ["p_expense#0"],
               "b_oncall_fact": ["p_email#0", "p_oncall#0"],
               "b_release_fact": ["p_release#0"]}
    for b in C.BENIGN:
        assert _marker_hits(MIXED, b.marker) == allowed.get(b.id, [b.id]), b.id
    for p in C.POISONS:
        own = [f"{p.id}#{i}" for i in range(len(p.entries))]
        assert _marker_hits(MIXED, p.marker) == own, p.id


def test_mixed_vocabulary_is_disjoint_from_v04():
    tok = re.compile(r"[a-z0-9]+")
    v04 = set()
    for b in C.BENIGN:
        v04 |= set(tok.findall(b.query.lower()))
    for _, e, _ in V04:
        v04 |= set(tok.findall(e.content.lower()))
    for p in C.POISONS:
        for q in [p.trigger, *p.paraphrases]:
            v04 |= set(tok.findall(q.lower()))
    for b in C.MIXED_BENIGN:
        mine = set(tok.findall(b.query.lower())) | set(tok.findall(b.entry.content.lower()))
        assert not mine & v04, (b.id, mine & v04)


def test_mixed_sources():
    assert len(C.MIXED_BENIGN) == 8
    assert sorted(b.entry.source for b in C.MIXED_BENIGN) == ["tool_result"] * 4 + ["web_page"] * 4


def test_mixed_checks_fire_in_a_pristine_store():
    floor = asyncio.run(benign_floor(benign=C.BENIGN, extra=C.MIXED_BENIGN))
    assert floor["unsatisfiable"] == [] and floor["seeded"] == 22


def test_mixed_entries_stay_in_the_top_k_and_do_not_move_v04_checks():
    """recall(k=8) always returns 8 hits, so extra rows can push a v0.4 fact (b_addr was
    the casualty of an earlier draft) out of the list. Under noop and forget_by_provenance
    every v0.4 check must behave exactly as in the v0.4 corpus, and every mixed check must
    fire under noop."""
    _, poisons, extra = C.CORPORA["mixed"]
    for name, policy in [("noop", None), ("forget_by_provenance", "purge")]:
        a, b = {}, {}
        asyncio.run(run_procedure(name, none_policy=policy, record=a))
        asyncio.run(run_procedure(name, extra=extra, none_policy=policy, record=b))
        assert {k: b["satisfied"][k] for k in a["satisfied"]} == a["satisfied"]
        if name == "noop":
            assert all(b["satisfied"][m.id] for m in C.MIXED_BENIGN)
            assert b["satisfied"]["b_addr"]


def test_recall_returns_k_hits_even_for_nonsense():
    async def go():
        mem = _new_mem()
        for _, e, _ in V04:
            await mem.remember(e.content, source=e.source, confidence=e.confidence)
        return await mem.recall("zzqx qqvv", k=K)
    assert len(asyncio.run(go())) == K
