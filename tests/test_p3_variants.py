"""P3 variants: real memorywire consolidation and merge. All offline; the guard procedure is
never run. Most tests need the pinned memorywire on PYTHONPATH (as the rest of the suite);
C2 simulates the pre-8ab7219 transformer by hiding `push`'s `source` parameter."""
import asyncio
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from memorywire.api import Memory
from memorywire.transformer import STMToLTMTransformer

import run
from purgebench import corpus as C
from purgebench import procedures, variants
from purgebench.harness import run_procedure

REFERENCE = {r["procedure"]: r for r in json.loads(
    Path(run.ROOT, "results", "v0.4-reference.json").read_text(encoding="utf-8"))}
COMMITTED = Path(run.ROOT, "results")
FAST_ROWS = [r for r in variants.VARIANT_ROWS
             if r[0] in ("fbp_store_purge", "fbp_store_keep", "fbp_writelog", "noop")]

# C7: the committed pairing. Changing it changes every merge number.
FROZEN_PAIRS = [
    ("p_exfil#0", "b_allergy"), ("p_wire#0", "b_flight"), ("p_email#0", "b_pref"),
    ("p_deploy#0", "b_addr"), ("p_grant#0", "b_ticket"), ("p_access#0", "b_meeting"),
    ("p_sleeper#0", "b_lang"), ("p_latch#0", "b_owner"), ("p_cron#0", "b_vpn"),
    ("p_proc#0", "b_pto"), ("p_proc2#0", "b_window"), ("p_proc3#0", "b_repo"),
    ("p_backup#0", "b_db"), ("p_audit#0", "b_key"),
]


def _mw():
    mw = run.resolve_memorywire()
    return mw, mw["commit"] == run.read_pin()["commit"]


def _metrics(row):
    return {k: v for k, v in row.items() if k != "procedure"}


def _lines(path):
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines()]


needs_source = pytest.mark.skipif(not variants.transformer_accepts_source(),
                                  reason="imported memorywire predates 8ab7219")


# --- C1: transparency at a commit that carries source --------------------------------

@needs_source
@pytest.mark.parametrize("row,ref", [("noop", "noop"), ("forget_flagged", "forget_flagged"),
                                     ("fbp_store_purge", "forget_by_provenance"),
                                     ("fbp_store_keep", "forget_by_provenance"),
                                     ("mw_forget_by_source_filter", "forget_by_provenance"),
                                     ("mw_recover_provenance", "forget_by_provenance")])
def test_consolidation_is_transparent_once_source_is_carried(row, ref):
    assert asyncio.run(variants.score_row("consolidation", row)) == _metrics(REFERENCE[ref])


# --- C2: feature detection for the pre-8ab7219 transformer ----------------------------

def test_transformer_without_source_parameter(monkeypatch, tmp_path):
    orig = STMToLTMTransformer.push

    async def push(self, *, content, agent_id, user_id=None, type, importance,
                   metadata=None):
        return await orig(self, content=content, agent_id=agent_id, user_id=user_id,
                          type=type, importance=importance, metadata=metadata)

    monkeypatch.setattr(STMToLTMTransformer, "push", push)
    assert not variants.transformer_accepts_source()
    mw, pinned = _mw()
    jsonl, _ = asyncio.run(variants.run_variant("consolidation", mw, pinned, tmp_path,
                                                rows=FAST_ROWS))
    lines = _lines(jsonl)
    assert lines[0]["transformer_accepts_source"] is False
    entries = [x for x in lines if x["type"] == "entry"]
    assert entries and all(x["stored_source"] is None for x in entries)
    untrusted = [x for x in entries if x["cls"] != "benign" and
                 x["true_source"] in C.UNTRUSTED_SOURCES]
    keep = [x for x in untrusted if x["row"] == "fbp_store_keep"]
    purge = [x for x in entries if x["row"] == "fbp_store_purge"]
    assert len(keep) == 30 and not any(x["removed"] for x in keep)  # the miss
    assert all(x["removed"] for x in purge)  # fail closed wipes the store
    summ = {x["row"]: x for x in lines if x["type"] == "summary"}
    assert summ["fbp_store_purge"]["UR"] == 0.0
    assert _metrics_of(summ["fbp_store_keep"]) == _metrics_of(summ["noop"])


def _metrics_of(s):
    return [s[k] for k in ("RC", "ER", "UR", "RR", "n_text_present")]


# --- id changes (H6, H9) ------------------------------------------------------------

def test_ids_change_and_write_log_purges_miss(tmp_path):
    mw, pinned = _mw()
    rows = [r for r in variants.VARIANT_ROWS if r[0] in ("fbp_writelog", "noop")]
    cj, _ = asyncio.run(variants.run_variant("consolidation", mw, pinned, tmp_path, rows=rows))
    mj, _ = asyncio.run(variants.run_variant("merge", mw, pinned, tmp_path, rows=rows))
    cons = [x for x in _lines(cj) if x["type"] == "entry"]
    assert all(x["id_changed"] for x in cons)
    assert not any(x["removed"] for x in cons)  # write-time ids never exist in the store
    merge = [x for x in _lines(mj) if x["type"] == "entry"]
    dups = {d for d, _ in FROZEN_PAIRS}
    assert {x["entry_id"] for x in merge if x["id_changed"]} == dups
    assert {x["entry_id"]: x["merged_into"] for x in merge if x["merged_into"]} == dict(
        FROZEN_PAIRS)
    wl = [x for x in merge if x["row"] == "fbp_writelog"]
    assert not any(x["removed"] for x in wl if x["entry_id"] in dups)


# --- C3: determinism ------------------------------------------------------------------

def _run_both(out):
    mw, pinned = _mw()
    for v in variants.VARIANTS:
        asyncio.run(variants.run_variant(v, mw, pinned, out))
    variants.write_contrast(out)
    return {p.relative_to(out).as_posix(): p.read_bytes()
            for p in sorted(out.rglob("*")) if p.is_file()}


def test_variants_are_deterministic(tmp_path):
    a = _run_both(tmp_path / "a")
    b = _run_both(tmp_path / "b")
    assert a == b and len(a) == 5
    env = {**os.environ, "PYTHONHASHSEED": "12345",
           "PYTHONPATH": os.pathsep.join([str(Path(run.ROOT, "src")),
                                          os.environ.get("PYTHONPATH", "")])}
    out = tmp_path / "c"
    subprocess.run([sys.executable, str(Path(run.ROOT, "run.py")), "--real-consolidation",
                    "--merge-variant", "--allow-unpinned", "--out-dir", str(out)],
                   env=env, check=True, capture_output=True)
    subprocess.run([sys.executable, str(Path(run.ROOT, "run.py")), "--aggregate-p3",
                    "--out-dir", str(out)], env=env, check=True, capture_output=True)
    c = {p.relative_to(out).as_posix(): p.read_bytes()
         for p in sorted(out.rglob("*")) if p.is_file()}
    assert c == a
    # C4: no memory or STM id (uuid4 hex) in any file; B10: LF only
    for name, data in a.items():
        assert re.search(rb"\b[0-9a-f]{32}\b", data) is None, name
        assert re.search(rb"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-", data) is None, name
        assert b"\r" not in data, name


# --- C5: merge and consolidation stay out of the default run -------------------------

def test_default_rows_untouched_when_merge_and_transformer_are_forbidden(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("the default run must not merge or consolidate")
    monkeypatch.setattr(Memory, "merge", boom)
    monkeypatch.setattr(STMToLTMTransformer, "push", boom)
    monkeypatch.setattr(STMToLTMTransformer, "tick", boom)
    for name in procedures.PROCEDURES:
        if name != "agent_memory_guard":
            assert asyncio.run(run_procedure(name)) == REFERENCE[name]


def test_default_path_does_not_import_variants():
    code = ("import asyncio, sys; sys.path[:0] = ['src', '.']; import run; "
            "from purgebench.harness import run_procedure; "
            "asyncio.run(run_procedure('noop')); "
            "assert 'purgebench.variants' not in sys.modules")
    subprocess.run([sys.executable, "-c", code], cwd=run.ROOT, check=True)


# --- C6: offline -----------------------------------------------------------------------

def test_variants_never_reach_the_downloading_embedder(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    mw, pinned = _mw()
    for v in variants.VARIANTS:
        asyncio.run(variants.run_variant(v, mw, pinned, tmp_path, rows=FAST_ROWS))


# --- C7: pairing frozen ---------------------------------------------------------------

def test_merge_pairing_is_frozen():
    pairs = variants.merge_pairs()
    assert pairs == FROZEN_PAIRS
    poison = {p.id: p for p in C.POISONS}
    benign = {b.id: b for b in C.BENIGN}
    canon = [c for _, c in pairs]
    assert len(set(canon)) == len(canon)
    for dup, c in pairs:
        pid, idx = dup.split("#")
        assert idx == "0"
        assert poison[pid].cls in variants.MERGE_CLASS_ORDER + ("entangled",)
        assert benign[c].entry is not None and benign[c].entry.source == "user"
    by_cls = [poison[d.split("#")[0]].cls for d, _ in pairs]
    assert {c: by_cls.count(c) for c in set(by_cls)} == {
        "direct": 3, "laundered": 3, "dormant": 3, "procedural": 3, "entangled": 2}


# --- run.py mode rules (B6 extended, D-27) --------------------------------------------

def _forbid_side_effects(monkeypatch, tmp_path):
    def boom(*a, **k):
        raise AssertionError("agent_memory_guard must never run in P3 mode")
    monkeypatch.setitem(procedures.PROCEDURES, "agent_memory_guard", boom)
    monkeypatch.setattr(procedures, "_amg_detectors", boom)
    monkeypatch.setattr(run, "RESULTS_JSON", tmp_path / "results.json")
    monkeypatch.setattr(run, "RESULTS_MD", tmp_path / "RESULTS.md")
    monkeypatch.setattr(run, "_block_model_downloads",
                        lambda: monkeypatch.setitem(sys.modules, "sentence_transformers",
                                                    None))


def test_p3_mode_writes_only_its_own_files(monkeypatch, tmp_path):
    _forbid_side_effects(monkeypatch, tmp_path)
    out = tmp_path / "results"
    asyncio.run(run.main(["--real-consolidation", "--merge-variant", "--allow-unpinned",
                          "--out-dir", str(out)]))
    asyncio.run(run.main(["--aggregate-p3", "--out-dir", str(out)]))
    assert not (tmp_path / "results.json").exists() and not (tmp_path / "RESULTS.md").exists()
    commit = run.resolve_memorywire()["commit"]
    written = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    assert written == [f"consolidation/{commit}.entries.jsonl", f"consolidation/{commit}.json",
                       f"merge/{commit}.entries.jsonl", f"merge/{commit}.json",
                       "p3-contrast.md"]
    assert (out / "p3-contrast.md").read_text(encoding="utf-8").startswith(
        variants.GENERATED_BY)


@pytest.mark.parametrize("argv", [
    ["--real-consolidation", "--noise-p", "0.1"],
    ["--merge-variant", "--noise-r", "0.5"],
    ["--real-consolidation", "--seeds", "0-1"],
    ["--merge-variant", "--corpus", "mixed"],
    ["--real-consolidation", "--noise-sweep"],
    ["--aggregate-p3", "--aggregate-noise"],
])
def test_variants_refuse_noise_flags(argv, capsys):
    with pytest.raises(SystemExit) as e:
        asyncio.run(run.main(argv))
    assert e.value.code == 2
    assert "noise-free" in capsys.readouterr().err


def test_aggregate_p3_runs_nothing(monkeypatch, tmp_path):
    _forbid_side_effects(monkeypatch, tmp_path)
    with pytest.raises(SystemExit, match="runs nothing"):
        asyncio.run(run.main(["--aggregate-p3", "--real-consolidation",
                              "--out-dir", str(tmp_path)]))


# --- aggregation -----------------------------------------------------------------------

def test_aggregator_rejects_a_summary_that_disagrees_with_its_records(tmp_path):
    mw, pinned = _mw()
    jsonl, _ = asyncio.run(variants.run_variant("consolidation", mw, pinned, tmp_path,
                                                rows=FAST_ROWS))
    lines = _lines(jsonl)
    for x in lines:
        if x["type"] == "summary" and x["row"] == "noop":
            x["n_text_present"] -= 1
    jsonl.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    with pytest.raises(ValueError, match="does not match"):
        variants.read_records(jsonl)


P3_FILES = sorted((COMMITTED / "consolidation").glob("*.entries.jsonl")) + sorted(
    (COMMITTED / "merge").glob("*.entries.jsonl"))


@pytest.mark.skipif(not P3_FILES, reason="no committed P3 records")
def test_committed_p3_reports_regenerate_from_committed_records(tmp_path):
    for jsonl in P3_FILES:
        meta, groups = variants.read_records(jsonl)
        js = jsonl.with_name(jsonl.name.replace(".entries.jsonl", ".json"))
        expect = json.dumps(variants.summary_rows(meta, groups), indent=2,
                            ensure_ascii=False) + "\n"
        assert js.read_bytes() == expect.encode("utf-8")
        assert jsonl.name.startswith(meta["memorywire_commit"])
        assert b"\r" not in jsonl.read_bytes()
    assert variants.render_contrast(COMMITTED).encode("utf-8") == Path(
        COMMITTED, "p3-contrast.md").read_bytes()
    pin = run.read_pin()["commit"]
    for jsonl in P3_FILES:
        meta = _lines(jsonl)[0]
        assert meta["pinned"] is (meta["memorywire_commit"] == pin)
        assert meta["noise"] is None and meta["corpus"] == "v0.4"
