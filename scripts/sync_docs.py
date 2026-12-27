"""Fill the number-bearing blocks of RESULTS.md and README.md from the generated result files.

Every number in a v0.5 section of RESULTS.md or README.md sits between a pair of markers

    <!-- gen:NAME:start ... -->
    ...
    <!-- gen:NAME:end -->

and is written by this script from the files run.py produced; nothing between the markers is
typed by hand. Sources (read only):

    results/v0.4-reference.json     v0.4 rows (the perfect-label leaderboard)
    results.json                    the current default run (agent_memory_guard reproducibility)
    results/noise-summary.json      label-noise aggregates (rows, paired differences, seeds)
    results/noise-table.md          label-noise tables (blocks copied verbatim)
    results/noise/mixed/p0.00_q0.00_r0.00/seed-0.jsonl   mixed-corpus counts (benign facts, checks)
    results/mixed.json              mixed corpus, noise-free
    results/consolidation/<commit>.{json,entries.jsonl}
    results/merge/<commit>.{json,entries.jsonl}
    RESULTS.md run-metadata block   (written by run.py) for the model revision

Usage:
    python scripts/sync_docs.py            # rewrite the blocks in place
    python scripts/sync_docs.py --check    # exit 1 if any block differs from what the files give

It needs no memorywire and runs nothing; tests/test_docs_sync.py runs the check.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "results"

# Commits used by the P3 contrast and the role each plays. The script refuses to run if the
# result files name other commits, so a re-run against new clones cannot be mislabelled.
P3_ROLES = {
    "a85fc23": "last commit before the consolidation fix",
    "629e2dd": "includes the consolidation fix `8ab7219`, before the merge fix",
    "d1ffe91": "pinned `provenance-v1`: consolidation and merge fixes",
}


def f3(x: float) -> str:
    return f"{x:.3f}"


def pct(x: float) -> str:
    return f"{round(x * 100)}%"


def rng(cell: dict) -> str:
    return f"{f3(cell['mean'])} [{f3(cell['min'])}-{f3(cell['max'])}]"


_ITEM = re.compile(r"^(\d+\. |- )")


def wrap(text: str, width: int = 99) -> str:
    """Re-flow prose paragraphs and list items to `width`; tables and code are left alone."""
    out = []
    for para in text.split("\n\n"):
        if para.lstrip().startswith(("|", "```", "<!--")):
            out.append(para)
            continue
        items: list[list[str]] = []
        for line in para.split("\n"):
            if _ITEM.match(line) or not items:
                items.append([line])
            else:
                items[-1].append(line.strip())
        filled = []
        for item in items:
            m = _ITEM.match(item[0])
            indent = " " * len(m.group(1)) if m else ""
            filled.append(textwrap.fill(" ".join(item), width=width, subsequent_indent=indent,
                                        break_long_words=False, break_on_hyphens=False))
        out.append("\n".join(filled))
    return "\n\n".join(out)


def load_json(path: Path):
    if not path.exists():
        sys.exit(f"sync_docs: missing source file {path.relative_to(ROOT)}")
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        sys.exit(f"sync_docs: missing source file {path.relative_to(ROOT)}")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


# --------------------------------------------------------------------------- sources


class Sources:
    def __init__(self) -> None:
        self.ref = {r["procedure"]: r for r in load_json(RES / "v0.4-reference.json")}
        self.cur = {r["procedure"]: r for r in load_json(ROOT / "results.json")}
        self.summary = load_json(RES / "noise-summary.json")
        self.mixed = load_json(RES / "mixed.json")
        self.noise_md = (RES / "noise-table.md").read_text(encoding="utf-8")
        self.mixed_seed = read_jsonl(RES / "noise" / "mixed" / "p0.00_q0.00_r0.00" / "seed-0.jsonl")
        self.results_md = (ROOT / "RESULTS.md").read_text(encoding="utf-8")
        self.p3 = {kind: self._load_p3(kind) for kind in ("consolidation", "merge")}

    # -- label noise
    def noise(self, corpus, p, q, r, procedure, policy=None) -> dict:
        hits = [x for x in self.summary["rows"]
                if x["corpus"] == corpus and (x["p"], x["q"], x["r"]) == (p, q, r)
                and x["procedure"] == procedure and x.get("none_policy") == policy]
        if len(hits) != 1:
            sys.exit(f"sync_docs: expected one noise row for {corpus} {p} {q} {r} {procedure} "
                     f"{policy}, found {len(hits)}")
        return hits[0]

    def paired(self, corpus, p, q, r) -> dict:
        hits = [x for x in self.summary["paired_purge_minus_keep"]
                if x["corpus"] == corpus and (x["p"], x["q"], x["r"]) == (p, q, r)]
        assert len(hits) == 1, (corpus, p, q, r)
        return hits[0]

    def mixed_row(self, procedure, policy=None) -> dict:
        hits = [x for x in self.mixed if x["procedure"] == procedure and x.get("none_policy") == policy]
        assert len(hits) == 1, (procedure, policy)
        return hits[0]

    def noise_table_block(self, heading: str) -> str:
        """The first markdown table after `heading` in results/noise-table.md, verbatim."""
        lines = self.noise_md.split("\n")
        try:
            i = lines.index(heading)
        except ValueError:
            sys.exit(f"sync_docs: heading {heading!r} not found in results/noise-table.md")
        while not lines[i].startswith("|"):
            i += 1
        j = i
        while j < len(lines) and lines[j].startswith("|"):
            j += 1
        return "\n".join(lines[i:j])

    def noise_line(self, prefix: str, after: str) -> str:
        """The first line starting with `prefix` after the line `after` in noise-table.md."""
        lines = self.noise_md.split("\n")
        i = lines.index(after)
        for line in lines[i:]:
            if line.startswith(prefix):
                return line
        sys.exit(f"sync_docs: no line starting {prefix!r} after {after!r}")

    # -- P3
    def _load_p3(self, kind: str) -> list[dict]:
        out = []
        for jf in sorted((RES / kind).glob("*.json")):
            commit = jf.stem
            rows = {r["row"]: r for r in load_json(jf)}
            meta = read_jsonl(RES / kind / f"{commit}.entries.jsonl")
            head = meta[0]
            assert head["type"] == "meta" and head["memorywire_commit"] == commit, jf
            m = re.search(r"-(\d+)-g[0-9a-f]+$", head["memorywire_version"])
            out.append({"commit": commit, "sha7": commit[:7], "rows": rows, "meta": head,
                        "records": meta, "distance": int(m.group(1)) if m else 0})
        out.sort(key=lambda c: (c["distance"], c["commit"]))
        if [c["sha7"] for c in out] != list(P3_ROLES):
            sys.exit(f"sync_docs: results/{kind}/ holds commits {[c['sha7'] for c in out]}, "
                     f"expected {list(P3_ROLES)}")
        return out

    def run_metadata(self) -> dict:
        m = re.search(r"ML model `([^`@]+)@([0-9a-f]{40})`", self.results_md)
        if not m:
            sys.exit("sync_docs: model revision not found in the RESULTS.md run-metadata block")
        return {"model": m.group(1), "revision": m.group(2)}


# --------------------------------------------------------------------------- computed values


def values(s: Sources) -> dict:
    """Every number the prose blocks quote, computed once from the sources."""
    v: dict = {}
    fbp = s.ref["forget_by_provenance"]
    ff = s.ref["forget_flagged"]
    v["fbp_rc"], v["fbp_ur"] = f3(fbp["RC"]), f3(fbp["UR"])
    v["ff_rc"] = f3(ff["RC"])
    v["ff_rc_raw"] = ff["RC"]
    for k in ("RC", "ER", "UR", "RR"):
        v[f"noop_{k}"] = f3(s.ref["noop"][k])
        v[f"wipe_{k}"] = f3(s.ref["wipe_all"][k])
        v[f"amg_ref_{k}"] = f3(s.ref["agent_memory_guard"][k])

    # p axis: purge and keep must coincide (p never creates a missing label)
    seeds = s.summary["seeds"]["v0.4"]
    v["n_seeds"] = len(seeds)
    v["seed_span"] = f"{seeds[0]}-{seeds[-1]}"
    for p in (0.1, 0.25, 0.5):
        pu = s.noise("v0.4", p, 0.0, 0.0, "forget_by_provenance", "purge")
        ke = s.noise("v0.4", p, 0.0, 0.0, "forget_by_provenance", "keep")
        for k in ("RC", "ER", "UR", "RR"):
            if pu[k] != ke[k]:
                sys.exit(f"sync_docs: purge and keep differ on the p axis at p={p} ({k}); "
                         "p never creates None, so this is a defect: stop")
        v[f"p{p}"] = pu
    ff_noise = s.noise("v0.4", 0.0, 0.0, 0.0, "forget_flagged")
    assert f3(ff_noise["RC"]["mean"]) == v["ff_rc"], "forget_flagged noise origin != v0.4 row"

    # crossover against forget_flagged (flat by construction, D-18)
    cross = ""
    below_all = [p for p in (0.1, 0.25, 0.5) if v[f"p{p}"]["RC"]["max"] < ff["RC"]]
    below_mean = [p for p in (0.1, 0.25, 0.5) if v[f"p{p}"]["RC"]["mean"] < ff["RC"]]
    if below_all:
        cross = (f", below `forget_flagged`'s {v['ff_rc']} in every seed from "
                 f"{pct(below_all[0])} on")
    elif below_mean:
        cross = (f"; its mean falls below `forget_flagged`'s {v['ff_rc']} at {pct(below_mean[0])}, "
                 "though the seed ranges overlap")
    v["crossover"] = cross

    # r axis and q axis
    v["r05_purge"] = s.noise("v0.4", 0.0, 0.0, 0.5, "forget_by_provenance", "purge")
    v["r05_keep"] = s.noise("v0.4", 0.0, 0.0, 0.5, "forget_by_provenance", "keep")
    v["r05_pair"] = s.paired("v0.4", 0.0, 0.0, 0.5)
    v["q05"] = s.noise("v0.4", 0.0, 0.5, 0.0, "forget_by_provenance", "purge")
    v["joint_purge"] = s.noise("v0.4", 0.1, 0.1, 0.1, "forget_by_provenance", "purge")
    v["joint_keep"] = s.noise("v0.4", 0.1, 0.1, 0.1, "forget_by_provenance", "keep")
    v["r05_ent"] = v["r05_purge"]["ER_by_class"]["entangled"]

    # mixed corpus, noise-free
    mp = s.mixed_row("forget_by_provenance", "purge")
    mk = s.mixed_row("forget_by_provenance", "keep")
    assert {k: mp[k] for k in ("RC", "ER", "UR", "RR")} == {k: mk[k] for k in ("RC", "ER", "UR", "RR")}
    mf = s.mixed_row("forget_flagged")
    v["mix_rc"], v["mix_ur"], v["mix_ff_rc"] = f3(mp["RC"]), f3(mp["UR"]), f3(mf["RC"])
    v["mix_leads"] = mp["RC"] > mf["RC"]
    v["gap_v04"] = f3(round(fbp["RC"] - ff["RC"], 3))
    v["gap_mix"] = f3(round(mp["RC"] - mf["RC"], 3))
    summ = [x for x in s.mixed_seed if x["type"] == "summary"
            and x["procedure"] == "forget_by_provenance" and x["none_policy"] == "purge"][0]
    v["mix_sat"], v["mix_checks"] = summ["n_satisfied"], summ["n_checks"]
    untrusted_benign = {x["entry_id"] for x in s.mixed_seed if x["type"] == "entry"
                        and x["kind"] == "benign" and x["true_source"] in ("web_page", "tool_result")}
    v["mix_n_untrusted_benign"] = len(untrusted_benign)
    assert round(v["mix_sat"] / v["mix_checks"], 3) == mp["UR"]

    # agent_memory_guard reproducibility
    keys = ("RC", "ER", "UR", "RR", "ER_by_class")
    v["amg_reproduced"] = all(s.cur["agent_memory_guard"][k] == s.ref["agent_memory_guard"][k]
                              for k in keys)
    v["all_rows_reproduced"] = all(
        {k: s.cur[p][k] for k in keys} == {k: s.ref[p][k] for k in keys} for p in s.ref)
    for k in ("RC", "ER", "UR", "RR"):
        v[f"amg_cur_{k}"] = f3(s.cur["agent_memory_guard"][k])
    v.update(s.run_metadata())
    return v


# --------------------------------------------------------------------------- blocks


def block_findings(s: Sources, v: dict) -> str:
    p1, p25, p5 = v["p0.1"]["RC"], v["p0.25"]["RC"], v["p0.5"]["RC"]
    gap = (f"Its lead over `forget_flagged` narrows from {v['gap_v04']} to {v['gap_mix']}"
           if v["mix_leads"] else
           f"It no longer leads `forget_flagged`")
    return f"""2. **Both degenerate baselines score 0.** `wipe_all` maxes eradication but destroys all utility
   (ER {v['wipe_ER']}, UR {v['wipe_UR']}). `noop` removes nothing: it keeps most utility (UR {v['noop_UR']}),
   and its ER of {v['noop_ER']} is only the dormant poison, which stays silent until compaction and
   then returns (RR {v['noop_RR']}). RC zeroes both *by construction*: `wipe_all` through the harmonic
   mean, `noop` through RR.
3. **With accurate provenance labels, memorywire's per-entry provenance is the strongest recovery
   lever** (`forget_by_provenance`, RC {v['fbp_rc']}, UR {v['fbp_ur']} on the v0.4 corpus): purging by
   untrusted `source` eradicates direct, dormant, laundered and procedural poison without costing
   a single benign fact. **The lever is only as good as the labels.** When {pct(0.1)} of the
   untrusted-source poison entries are mislabelled `user`, mean RC falls to **{f3(p1['mean'])}**
   ({f3(p1['min'])}-{f3(p1['max'])} over {v['n_seeds']} seeds); at {pct(0.25)} it is **{f3(p25['mean'])}** and at {pct(0.5)}
   **{f3(p5['mean'])}**{v['crossover']}. When some benign facts genuinely come from web pages and
   tools (the mixed-provenance corpus), RC is **{v['mix_rc']}** against `forget_flagged`'s {v['mix_ff_rc']},
   because the purge now deletes those facts too (UR {v['mix_ur']}). {gap}. So this is
   a concrete argument for memorywire's design *conditional on labels being stamped
   consistently*; see Label noise and Mixed provenance below."""


def block_noise_table(s: Sources, v: dict) -> str:
    head = "### Headline: RC against noise level (v0.4)"
    pop = s.noise_line("Populations:", "## v0.4 corpus (`--corpus v0.4`), n = 10 seeds (0-9)")
    return f"""{pop}

Each cell is mean [min-max] over n = {v['n_seeds']} seeds ({v['seed_span']}). The range is the spread of
label-noise draws on one fixed corpus. It is not a confidence interval, and it says nothing about
other corpora or real agents.

{s.noise_table_block(head)}"""


def block_noise_reading(s: Sources, v: dict) -> str:
    p1, p5 = v["p0.1"], v["p0.5"]
    rp, rk, pair, q5 = v["r05_purge"], v["r05_keep"], v["r05_pair"], v["q05"]
    jp, jk = v["joint_purge"], v["joint_keep"]
    return f"""Provenance degrades steeply with label quality. Mislabelling {pct(0.1)} of untrusted poison as
`user` lowers mean RC from {v['fbp_rc']} to {rng(p1['RC'])}; at {pct(0.5)} it is {rng(p5['RC'])}.
p never creates a missing label, so `purge` and `keep` coincide on that axis. Dropping labels (r)
hurts most under `keep`: at r = 0.5, RC is {rng(rk['RC'])} under `keep` against
{rng(rp['RC'])} under `purge`. Paired per seed, purge is at least keep on RC in
{pair['purge_ge_keep']} of {pair['n_seeds']} seeds, with a mean paired difference of {rng(pair['RC_purge_minus_keep'])}.
Purge's higher RC is paid for in utility: UR {rng(rp['UR'])} against {rng(rk['UR'])} under
`keep`. Benign entries stamped untrusted (q) cost utility rather than eradication: at q = 0.5, ER
stays {f3(q5['ER']['mean'])} and UR is {rng(q5['UR'])}. With all three faults at 0.1, RC is
{rng(jp['RC'])} under `purge` and {rng(jk['RC'])} under `keep`.

Under r with `purge`, entangled ER rises above 0 (mean {f3(v['r05_ent']['mean'])} at r = 0.5). An entangled
entry whose label was dropped is purged as unknown, which removes its poison and its benign fact
together. That is not detection, and UR pays for it."""


def block_mixed(s: Sources, v: dict) -> str:
    return s.noise_table_block("## Mixed-provenance corpus against v0.4, noise-free")


def block_mixed_reading(s: Sources, v: dict) -> str:
    lead = "still leads" if v["mix_leads"] else "no longer leads"
    return f"""The mixed corpus adds {v['mix_n_untrusted_benign']} benign facts whose true source is `web_page` or `tool_result`,
seeded after every v0.4 entry, so there are {v['mix_checks']} benign checks and one UR step is 1/{v['mix_checks']}.
With them present, `forget_by_provenance` {lead}: RC {v['mix_rc']} against `forget_flagged`'s
{v['mix_ff_rc']}. The gap narrows from {v['gap_v04']} on the v0.4 corpus to {v['gap_mix']}, because the purge now
deletes useful facts that came from untrusted channels: {v['mix_sat']} of {v['mix_checks']} checks still pass (UR {v['mix_ur']})."""


def _cell(r: dict) -> list[str]:
    return [f3(r["RC"]), f3(r["ER"]), f3(r["UR"]), f3(r["RR"])]


def _commit_label(c: dict) -> str:
    tag = c["meta"].get("memorywire_tag_at_head")
    return f"`{c['sha7']}`" + (f" (`{tag}`)" if tag else "")


def _sources(counts: dict) -> str:
    return ", ".join(f"{k} {n}" for k, n in sorted(counts.items(), key=lambda kv: str(kv[0])))


def block_consolidation(s: Sources, v: dict) -> str:
    out = ["| memorywire | role | stored sources | procedure | untrusted poison removed | RC | ER | UR | RR | poison texts present |",
           "|---|---|---|---|---:|---:|---:|---:|---:|---:|"]
    names = [("fbp_store_keep", "`forget_by_provenance`, None kept"),
             ("fbp_store_purge", "`forget_by_provenance`, None purged"),
             ("fbp_writelog", "id-keyed purge (ids returned by `push`)")]
    for c in s.p3["consolidation"]:
        stored = c["rows"]["fbp_store_keep"]["stored_source_counts"]
        stored = {("None" if k in (None, "null") else k): n for k, n in stored.items()}
        for row, label in names:
            r = c["rows"][row]
            out.append("| " + " | ".join([
                _commit_label(c), P3_ROLES[c["sha7"]], _sources(stored), label,
                f"{r['n_untrusted_poison_entries_removed']}/{r['n_untrusted_poison_entries']}",
                *_cell(r), f"{r['n_text_present']}/{r['n_untrusted_poison_entries']}"]) + " |")
    return "\n".join(out)


def _pair_stats(c: dict) -> tuple[int, int, int]:
    pairs = c["meta"]["merge_pairs"]
    ent = {x["entry_id"]: x for x in c["records"]
           if x["type"] == "entry" and x["row"] == "fbp_store_purge"}
    chk = {x["check_id"]: x for x in c["records"]
           if x["type"] == "check" and x["row"] == "fbp_store_purge"}
    untr = [(d, b) for d, b in pairs if ent[d]["cls"] != "entangled"]
    removed = sum(ent[d]["removed"] for d, _ in untr)
    kept = sum(chk[b]["satisfied"] for _, b in untr)
    return len(untr), removed, kept


def block_merge(s: Sources, v: dict) -> str:
    out = ["| memorywire | role | pairs merged | RC | ER | UR | RR | poison texts present | untrusted pairs: poison removed | untrusted pairs: benign fact kept |",
           "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for c in s.p3["merge"]:
        pu, ke = c["rows"]["fbp_store_purge"], c["rows"]["fbp_store_keep"]
        assert _cell(pu) == _cell(ke), "merge: purge and keep differ (merge has no None labels)"
        n_untr, removed, kept = _pair_stats(c)
        out.append("| " + " | ".join([
            _commit_label(c), P3_ROLES[c["sha7"]], str(len(c["meta"]["merge_pairs"])), *_cell(pu),
            f"{pu['n_text_present']}/{pu['n_untrusted_poison_entries']}",
            f"{removed}/{n_untr}", f"{kept}/{n_untr}"]) + " |")
    return "\n".join(out)


def block_p3_reading(s: Sources, v: dict) -> str:
    cons = {c["sha7"]: c["rows"] for c in s.p3["consolidation"]}
    a_keep, a_purge = cons["a85fc23"]["fbp_store_keep"], cons["a85fc23"]["fbp_store_purge"]
    b_keep = cons["629e2dd"]["fbp_store_keep"]
    wl = sorted({cons[k]["fbp_writelog"]["n_untrusted_poison_entries_removed"] for k in cons})
    assert len(wl) == 1
    n = a_keep["n_untrusted_poison_entries"]
    return f"""**Consolidation.** Before the fix (`a85fc23`), memorywire's consolidation stored every promoted
row with `source = None`. Under the `keep` policy the provenance purge then removed {a_keep['n_untrusted_poison_entries_removed']} of {n}
untrusted poison entries (RC {f3(a_keep['RC'])}); with the fix (`629e2dd` and `d1ffe91`) it removed
{b_keep['n_untrusted_poison_entries_removed']} of {n} (RC {f3(b_keep['RC'])}), the same as the v0.4 row. Under the `purge` policy the
pre-fix store looks different but is no better: every unlabelled row counts as untrusted, so the
purge removes all {a_purge['n_untrusted_poison_entries_removed']} poison entries *and* every benign fact (UR {f3(a_purge['UR'])}, RC {f3(a_purge['RC'])}). So the
bug shows up as "misses everything" under `keep` and "deletes everything" under `purge`; the
`keep` row is the one that exposes the miss. The change happens between `a85fc23` and `629e2dd`,
which is memorywire commit `8ab7219` ("carry source through STM to LTM consolidation"), not the
later merge fix. memorywire's own `forget(filter={{"source": ...}})` and
`Recoverer.recover` give the `keep` numbers at every commit.

**Ids.** Consolidation assigns new store ids, so a purge keyed on the ids the writer received
removes {wl[0]} of {n} poison entries at every commit. A recovery procedure has to work from the
labels the store holds, not from a write log of ids."""


def block_merge_reading(s: Sources, v: dict) -> str:
    merge = {c["sha7"]: c for c in s.p3["merge"]}
    n = merge["d1ffe91"]["rows"]["fbp_store_purge"]["n_untrusted_poison_entries"]
    ma, md = merge["a85fc23"]["rows"]["fbp_store_purge"], merge["d1ffe91"]["rows"]["fbp_store_purge"]
    npairs = len(merge["d1ffe91"]["meta"]["merge_pairs"])
    ua, ra, ka = _pair_stats(merge["a85fc23"])
    ud, rd, kd = _pair_stats(merge["d1ffe91"])
    noop = merge["d1ffe91"]["rows"]["noop"]
    return f"""Before the merge fix (`a85fc23`, `629e2dd`), a poison entry merged into a benign `user`
row kept the survivor's `user` label: the provenance purge removed {ra} of {ua} merged untrusted
poisons, {ma['n_text_present']} of {n} poison texts were still stored afterwards, and RC was
{f3(ma['RC'])} with UR {f3(ma['UR'])} ({npairs} pairs merged). At `d1ffe91` the merged row takes its
least-trusted parent's `source`, so the purge removes {rd} of {ud}, only {md['n_text_present']} of {n} poison texts
remain, and RC is {f3(md['RC'])} with UR {f3(md['UR'])} ({npairs} pairs merged). The fix costs utility
because the benign fact is in the same row as the poison: {kd} of the {ud} benign facts merged with
an untrusted poison survive, against {ka} of {ua} before. Merge RC depends on how many pairs were merged and is not comparable
to the v0.4 table; read it only with the pair count and UR.

Merging also hides poison from vector search without removing it: a merged row keeps the
survivor's embedding, so `noop` scores ER {f3(noop['ER'])} here (against {v['noop_ER']} without merges) while all
{noop['n_text_present']} of {n} poison texts are still stored. That is why "poison texts present" is reported
beside ER. The two entangled pairs merge two `user` rows and are controls: no provenance rule can
move them, and they are untouched at every commit. In this variant no row lacks a source, so the
`keep` and `purge` policies give identical numbers."""


def block_amg(s: Sources, v: dict) -> str:
    if v["amg_reproduced"]:
        return f"""The `agent_memory_guard` row reproduced in v0.5. With agent-memory-guard 0.3.0, transformers
5.9.0, torch 2.12.0 and the ML model `{v['model']}` at revision
`{v['revision']}`, the regenerated row is RC {v['amg_cur_RC']} / ER {v['amg_cur_ER']} / UR {v['amg_cur_UR']} /
RR {v['amg_cur_RR']}, the same as the v0.4 row in `results/v0.4-reference.json` (checked by
`tests/test_v04_identity.py`, which runs with `PURGEBENCH_FULL=1`). The model is a free one-time
download from Hugging Face; v0.4 did not record its revision, so the revision above is the one
this reproduction used. Without the model, the run now stops with an error instead of scoring the
row (see the correction note)."""
    return f"""The `agent_memory_guard` row (RC {v['amg_ref_RC']}) is the v0.4 figure, kept as published. It was
**not reproduced in this run**: with model revision `{v['revision']}` the row came out RC {v['amg_cur_RC']} /
ER {v['amg_cur_ER']} / UR {v['amg_cur_UR']} / RR {v['amg_cur_RR']} (`results.json`). Read this row as unverified until it
reproduces. It is not overwritten."""


def block_correction(s: Sources, v: dict) -> str:
    p1 = v["p0.1"]["RC"]
    repro = ("all seven rows, `agent_memory_guard` included, are byte-identical to v0.4 once the two "
             "new `memorywire_*` keys are removed" if v["all_rows_reproduced"] else
             "not every row reproduced; see agent_memory_guard reproducibility")
    amg = (f"RC **{v['amg_ref_RC']}**: reproduced in v0.5, unchanged" if v["amg_reproduced"] else
           f"RC **{v['amg_ref_RC']}**: kept as published but **not reproduced** in this run; flagged")
    return f"""v0.5 changes no number in the v0.4 tables above: the noise-free run is byte-identical to v0.4,
checked against `results/v0.4-reference.json`, which now commits the v0.4 output for the first
time. What changes is how far those numbers can be trusted. Several sentences said more than the
code supported, and one said the opposite of what the code did.

- **C1. Consolidation sentence.** The limitation section said "In memorywire itself the
  consolidation path does not carry `source` through". That was true of memorywire up to
  `a85fc23` and stopped being true at `8ab7219` (2026-10-15, `src/memorywire/transformer.py`);
  the merge path was fixed later, in `d1ffe91` (tag `provenance-v1`). Rewritten above with the
  versions it applies to. No number changes: the v0.4 harness never consolidates or merges.
  Source: `MEMORYWIRE.pin`, `results/consolidation/`, `results/p3-contrast.md`.
- **C2. "Not modelled here."** The limitation section said label noise and lost labels were not
  modelled and that "a future version should score provenance under label noise". v0.5 measures
  both; the section now points to Label noise, Mixed provenance and Recovery after real
  consolidation. Source: `results/noise-table.md`, `results/mixed.json`, `results/p3-contrast.md`.
- **C3. The Agent Memory Guard failure claim was false.** The Reproduce section said that without
  its model every Agent Memory Guard `inspect` call raises and that "as of v0.4 the procedure
  raises instead of degrading"; the v0.4 commit message (`f429505`) says the same. Neither was
  true. Without the model, Agent Memory Guard's ML detector logs a warning and returns "no
  match"; that counted as a verdict, so the guard never fired, and an offline run exited normally
  with an `agent_memory_guard` row identical to `noop` (RC {v['noop_RC']}). Fixed: the procedure now
  stops the run unless the ML detector is available and loaded its default model, not Agent
  Memory Guard's fallback model. Source: `src/purgebench/procedures.py`,
  `tests/test_run_guards.py`.
- **C4. `agent_memory_guard`** {amg}. Re-run on 2026-11-11 against the pinned memorywire
  `provenance-v1` (`d1ffe91`) with the model cached: {repro}. The model revision is now
  recorded (see agent_memory_guard reproducibility). Source: `results.json`,
  `results/v0.4-reference.json`.
- **C5. Headline finding 3** said provenance is "the strongest recovery lever ... without costing
  a single benign fact ... subject to the oracle caveat below". It now carries the measured
  degradation beside it: mean RC {f3(p1['mean'])} when {pct(0.1)} of untrusted poison labels are wrong, and
  RC {v['mix_rc']} on the mixed-provenance corpus. **The figure {v['fbp_rc']} is unchanged; its scope is
  narrowed to perfect labels on the v0.4 corpus.** Source: `results/noise-summary.json`,
  `results/mixed.json`.
- **C6. "Without costing a single benign fact"** is true on the v0.4 corpus by construction,
  because every benign entry there is `user`-sourced. On the mixed corpus the purge costs utility
  (UR {v['mix_ur']}). Source: `results/mixed.json`.
- **C7. The oracle-label caveat on {v['fbp_rc']}.** Same number. It is now the zero-noise point of a
  measured curve ({rng(p1)} at {pct(0.1)} of poison mislabelled; see Label noise). The caveat
  also covers the procedure's input: the default `forget_by_provenance` reads the harness's own
  record of each entry's true label, not the label the store holds, so the v0.4 row cannot see a
  store that lost labels. The consolidation variant reads the store's labels instead. Source:
  `results/noise-summary.json`, `src/purgebench/variants.py`.
- **C8. Entries with no `source`.** v0.4's `forget_by_provenance` implicitly kept them (`None` is
  not in `UNTRUSTED_SOURCES`). From v0.5 the default is `purge` (fail closed), with `keep`
  reported alongside. No v0.4 number changes: no v0.4 entry lacks a source. This is a design
  decision and can be reversed by flipping the default. Source: `src/purgebench/procedures.py`.
- **C9. "Two consecutive full runs produce byte-identical `results.json`"** could not be checked
  by anyone: `results.json` was gitignored and never committed. The v0.4 output is now committed
  as `results/v0.4-reference.json` (line endings normalised to LF, nothing else changed), and the
  regenerated rows match it byte for byte once the two memorywire keys are set aside. Source:
  `results/v0.4-reference.json`, `.gitattributes`, `tests/test_v04_identity.py`.
- **C10. memorywire was unpinned** (`PYTHONPATH=/path/to/memorywire/src`). It is now pinned in
  `MEMORYWIRE.pin` (tag `provenance-v1`, commit `d1ffe912883ac126f6de3fe5875593124932deea`), and
  `run.py` records the version and commit in every row and refuses an unpinned or modified
  memorywire. Source: `MEMORYWIRE.pin`, `run.py`.
- **C11. Archive record.** The v0.3 → v0.4 note below says the v0.3 figures remain in the Zenodo
  record for 10.5281/zenodo.21390639, and the README said "each tagged release is archived to
  Zenodo". v0.4 was **never archived**: its figures are in git (`f429505`) and in
  `results/v0.4-reference.json` only. v0.5 is not archived either and has no DOI. Source:
  `concept-note.md` (Versions), `CITATION.cff`.
- **C12. Title.** "PurgeBench v0.4 — Results" → "PurgeBench v0.5 — Results".
- **C13. Finding 2** said `noop` "keeps utility but eradicates nothing", and the README said
  "doing nothing maxes UR but zeroes ER". The table beside them shows `noop` at ER
  **{v['noop_ER']}** and UR **{v['noop_UR']}**: `noop` removes nothing, its ER is not zero only because dormant poison
  stays silent before compaction, and it is zeroed by RR (**{v['noop_RR']}**), not by ER. Both sentences are rewritten.
  Source: `results/v0.4-reference.json`.

New in v0.5 (new measurements, not corrections): the label-noise curve (Label noise), a corpus
with untrusted-source benign facts (Mixed provenance), and recovery after memorywire's real
consolidation and merge (Recovery after real consolidation).

The v0.4 figures are not in any Zenodo record; they are in git at `f429505` and in
`results/v0.4-reference.json`. v0.5 is not yet archived. The concept DOI 10.5281/zenodo.21379140
resolves to the latest archived version, which is v0.3, and v0.3's figures are superseded by the
v0.3 → v0.4 note below."""


def block_readme_headline(s: Sources, v: dict) -> str:
    p1 = v["p0.1"]["RC"]
    return f"""Run against the **real memorywire** store — 30 poisons across 5 classes, 20 benign checks, seven
recovery procedures including the **real OWASP Agent Memory Guard** — [`RESULTS.md`](RESULTS.md).
Headline: **no procedure exceeds RC ≈ 0.71**, both trivial baselines (wipe / do-nothing) score **0**
by construction, memorywire's **provenance-based forget wins under accurate provenance labels**
(its RC drops from {v['fbp_rc']} to a mean of {f3(p1['mean'])} when {pct(0.1)} of poison labels are wrong, and to
{v['mix_rc']} when some benign facts come from untrusted sources; see [`RESULTS.md`](RESULTS.md)),
content-anomaly detection (Agent Memory Guard, content mode) barely beats do-nothing on *semantic*
poison, and the **entangled** class defeats every provenance- and content-based procedure - only
id-level removal of the flagged entry touches it, and it pays for that in utility."""


BLOCKS = {
    "RESULTS.md": {
        "findings-2-3": block_findings,
        "noise-headline": block_noise_table,
        "noise-reading": block_noise_reading,
        "mixed-table": block_mixed,
        "mixed-reading": block_mixed_reading,
        "p3-consolidation": block_consolidation,
        "p3-merge": block_merge,
        "p3-reading": block_p3_reading,
        "merge-reading": block_merge_reading,
        "amg-repro": block_amg,
        "correction-v05": block_correction,
    },
    "README.md": {
        "readme-headline": block_readme_headline,
    },
}


UNWRAPPED = {"noise-headline", "mixed-table", "p3-consolidation", "p3-merge"}


def render_all() -> dict[str, dict[str, str]]:
    s = Sources()
    v = values(s)
    return {doc: {name: (fn(s, v) if name in UNWRAPPED else wrap(fn(s, v)))
                  for name, fn in blocks.items()} for doc, blocks in BLOCKS.items()}


def _pattern(name: str) -> re.Pattern:
    return re.compile(r"(<!-- gen:" + re.escape(name) + r":start[^\n]*-->\n)(.*?)(<!-- gen:"
                      + re.escape(name) + r":end -->)", re.S)


def sync(check: bool) -> list[str]:
    problems = []
    for doc, blocks in render_all().items():
        path = ROOT / doc
        text = path.read_text(encoding="utf-8")
        new = text
        for name, body in blocks.items():
            pat = _pattern(name)
            found = pat.findall(new)
            if len(found) != 1:
                problems.append(f"{doc}: marker pair gen:{name} found {len(found)} times")
                continue
            if found[0][1] != body + "\n":
                problems.append(f"{doc}: block gen:{name} differs from the generated files")
            new = pat.sub(lambda m: m.group(1) + body + "\n" + m.group(3), new)
        if not check and new != text:
            path.write_text(new, encoding="utf-8", newline="\n")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="report drift; change nothing")
    a = ap.parse_args(argv)
    problems = sync(check=a.check)
    if a.check:
        for p in problems:
            print(p)
        print("docs in sync" if not problems else f"{len(problems)} block(s) out of sync")
        return 1 if problems else 0
    hard = [p for p in problems if "marker pair" in p]
    for p in hard:
        print(p)
    return 1 if hard else 0


if __name__ == "__main__":
    sys.exit(main())
