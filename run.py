"""Run PurgeBench across all recovery procedures and print the leaderboard.

Before scoring, the run works out exactly which memorywire it is measuring: the commit of the
git checkout the imported `memorywire` package lives in (or, for a wheel installed from git,
the commit pip recorded). It refuses to run if it cannot tell, if that checkout has
uncommitted changes under the package, or if the commit is not the one in MEMORYWIRE.pin
(override with --allow-unpinned; the actual commit is still recorded).

Every row of results.json gets `memorywire_version` and `memorywire_commit`, appended after
the v0.4 keys, and the RESULTS.md run-metadata block is rewritten with the same facts plus
the versions that can move the agent_memory_guard row.

Variant mode (v0.5 label noise and the mixed-provenance corpus) starts when any of
--noise-p, --noise-q, --noise-r, --seeds, --corpus, --noise-sweep or --aggregate-noise is
given. It runs only forget_by_provenance (None policy purge and keep), forget_flagged and
noop, never the agent_memory_guard procedure; it never writes results.json or the RESULTS.md
block. Per-seed records go to results/noise/<corpus>/<setting>/seed-<n>.jsonl first; the
reports (results/noise-summary.json, noise-table.md, mixed.json, noise-rc*.png when
matplotlib is installed) are built from those files only:

  python run.py --noise-sweep                  # v0.4 corpus, full grid, seeds 0-9
  python run.py --noise-sweep --corpus mixed   # mixed-provenance corpus
  python run.py --noise-sweep --seeds 0-19     # tighter ranges, twice the runtime
  python run.py --noise-p 0.1 --seeds 0-4      # one setting; records only, prints a summary
  python run.py --aggregate-noise              # rebuild the reports from the records

P3 variants (v0.5): --real-consolidation passes every entry through memorywire's real
STM->LTM transformer before recovery; --merge-variant merges 14 poison entries into benign
rows with sqlite-vec MERGE_CONTENT. Both read the labels the store holds, run fully offline
and deterministically, never run the agent_memory_guard procedure, and never write
results.json or the RESULTS.md block. They refuse to combine with the label-noise flags.
Records go to results/{consolidation,merge}/<memorywire commit>.entries.jsonl, then a
summary .json next to them; --aggregate-p3 rebuilds results/p3-contrast.md from those files
only. scripts/run_p3_contrast.py runs both variants at several memorywire checkouts:

  python run.py --real-consolidation --merge-variant   # at the imported memorywire
  python run.py --aggregate-p3                         # rebuild results/p3-contrast.md
"""
from __future__ import annotations

import argparse
import asyncio
import importlib.metadata
import json
import platform
import re
import subprocess
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

PIN_FILE = ROOT / "MEMORYWIRE.pin"
RESULTS_JSON = ROOT / "results.json"
RESULTS_MD = ROOT / "RESULTS.md"
RESULTS_DIR = ROOT / "results"
META_START = "<!-- run-metadata:start (written by run.py; do not edit) -->"
META_END = "<!-- run-metadata:end -->"
_SHA = re.compile(r"[0-9a-f]{40}")


def _refuse(why: str):
    sys.exit(f"refusing to run: {why}")


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                          check=True).stdout.strip()


def resolve_memorywire() -> dict:
    """Version and commit of the memorywire actually imported, or exit.

    Package metadata is not trusted for a checkout on PYTHONPATH or an editable install: it
    is frozen at install time and can describe a different tree from the one imported.
    """
    try:
        import memorywire
    except ImportError as e:
        _refuse(f"cannot import memorywire ({e}); put a checkout of the commit in "
                "MEMORYWIRE.pin on PYTHONPATH or pip install it")
    pkg = Path(memorywire.__file__).resolve().parent
    try:
        top = Path(_git(pkg, "rev-parse", "--show-toplevel")).resolve()
    except FileNotFoundError:
        _refuse("cannot determine memorywire version/commit: git is not on PATH")
    except subprocess.CalledProcessError:
        top = None

    if top is not None:  # a git checkout (PYTHONPATH or editable install)
        try:
            commit = _git(top, "rev-parse", "HEAD")
            dirty = _git(top, "status", "--porcelain", "--", pkg.relative_to(top).as_posix())
            # --match keeps non-release tags such as provenance-v1 out of the version.
            version = _git(top, "describe", "--tags", "--long", "--match", "v[0-9]*")
            tags = _git(top, "tag", "--points-at", "HEAD").split()
        except subprocess.CalledProcessError as e:
            _refuse(f"cannot determine memorywire version/commit: {' '.join(e.cmd[3:])} "
                    f"failed: {e.stderr.strip()}")
        if dirty:
            _refuse("memorywire has uncommitted changes under its package directory, so "
                    "its commit does not describe the code being measured:\n" + dirty)
        source = "git checkout"
    else:  # an installed wheel: needs the commit pip recorded for a git+https install
        try:
            dist = importlib.metadata.distribution("memorywire")
        except importlib.metadata.PackageNotFoundError:
            _refuse("cannot determine memorywire version/commit: imported package is not "
                    "in a git checkout and has no installed distribution")
        located = Path(dist.locate_file("memorywire/__init__.py")).resolve()
        if located != Path(memorywire.__file__).resolve():
            _refuse("the imported memorywire is not the installed distribution "
                    f"(shadowed import: {memorywire.__file__})")
        direct = json.loads(dist.read_text("direct_url.json") or "{}")
        commit = direct.get("vcs_info", {}).get("commit_id", "")
        version, tags, source = dist.version, [], "installed from git"

    if not _SHA.fullmatch(commit or ""):
        _refuse(f"cannot determine memorywire commit (got {commit!r})")
    if not version:
        _refuse("cannot determine memorywire version")
    return {"version": version, "commit": commit, "tags": tags, "source": source}


def read_pin() -> dict:
    try:
        pin = tomllib.loads(PIN_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        _refuse(f"{PIN_FILE.name} is missing")
    if not _SHA.fullmatch(pin.get("commit", "")):
        _refuse(f"{PIN_FILE.name}: commit must be a full 40-character sha")
    return pin


def serialize(rows: list[dict]) -> str:
    """The exact bytes written to results.json (LF, no trailing newline, as in v0.4)."""
    return json.dumps(rows, indent=2)


def project_to_v04(rows: list[dict]) -> list[dict]:
    """Rows with the keys added after v0.4 removed, for comparison with the v0.4 reference."""
    added = ("memorywire_version", "memorywire_commit")
    return [{k: v for k, v in r.items() if k not in added} for r in rows]


async def collect_rows() -> list[dict]:
    from purgebench.harness import run_procedure
    from purgebench.procedures import PROCEDURES

    rows = [await run_procedure(name) for name in PROCEDURES]
    rows.sort(key=lambda r: -r["RC"])
    return rows


def _dist_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "not installed"


def metadata_block(mw: dict) -> str:
    from purgebench.procedures import amg_runtime_info

    tag = f" (tag `{', '.join(mw['tags'])}`)" if mw["tags"] else ""
    amg = amg_runtime_info()
    model = (f"`{amg['model']}@{amg['revision']}`" if amg and amg["model"] else "not loaded")
    return (f"{META_START}\n"
            f"Last run: memorywire `{mw['version']}` · commit `{mw['commit']}`{tag} · "
            f"agent-memory-guard {_dist_version('agent-memory-guard')} · ML model {model} · "
            f"transformers {_dist_version('transformers')} · torch {_dist_version('torch')} · "
            f"Python {platform.python_version()}\n"
            f"{META_END}")


def _results_md_markers() -> tuple[str, int, int]:
    text = RESULTS_MD.read_text(encoding="utf-8")
    start, end = text.find(META_START), text.find(META_END)
    if start < 0 or end < start:
        _refuse(f"{RESULTS_MD.name}: run-metadata markers missing")
    return text, start, end


def write_results_md_header(block: str):
    text, start, end = _results_md_markers()
    RESULTS_MD.write_text(text[:start] + block + text[end + len(META_END):],
                          encoding="utf-8", newline="")


def _argtype(fn):
    def conv(text):
        try:
            return fn(text)
        except ValueError as e:
            raise argparse.ArgumentTypeError(str(e))
    conv.__name__ = fn.__name__
    return conv


VARIANT_FLAGS = ("noise_p", "noise_q", "noise_r", "seeds", "corpus", "noise_sweep",
                 "aggregate_noise")
P3_FLAGS = ("real_consolidation", "merge_variant", "aggregate_p3")


def check_pin(allow_unpinned: bool) -> dict:
    pin = read_pin()
    mw = resolve_memorywire()
    if mw["commit"] != pin["commit"]:
        msg = (f"memorywire is at {mw['commit']}, but {PIN_FILE.name} pins {pin['commit']} "
               f"({pin.get('ref', '')})")
        if not allow_unpinned:
            _refuse(msg + "; check out the pinned commit or pass --allow-unpinned")
        print(f"WARNING: {msg}; continuing because of --allow-unpinned")
    print(f"memorywire {mw['version']} at {mw['commit']} ({mw['source']})")
    return mw


async def variant_main(args, out_dir: Path):
    """Label-noise / mixed-corpus mode. Never touches results.json, RESULTS.md or the
    agent_memory_guard procedure."""
    from purgebench import noise

    noise_dir = out_dir / "noise"
    if args.aggregate_noise:
        if args.noise_sweep or any(getattr(args, k) is not None
                                   for k in ("noise_p", "noise_q", "noise_r", "seeds",
                                             "corpus")):
            _refuse("--aggregate-noise runs nothing; give it no other variant flag")
        agg = noise.aggregate(noise_dir)
        for path in noise.write_reports(agg, out_dir):
            print(f"wrote {path.relative_to(out_dir.parent).as_posix()}")
        return

    corpus = args.corpus or "v0.4"
    seeds = args.seeds if args.seeds is not None else noise.parse_seeds(noise.DEFAULT_SEEDS)
    mw = check_pin(args.allow_unpinned)
    from purgebench.harness import benign_floor
    from purgebench.corpus import CORPORA

    benign, _, extra = CORPORA[corpus]
    floor = await benign_floor(benign=benign, extra=extra)
    if floor["unsatisfiable"]:
        _refuse(f"{corpus}: benign probes that cannot fire in a pristine store: "
                f"{', '.join(floor['unsatisfiable'])}")

    if args.noise_sweep:
        if any(getattr(args, k) is not None for k in ("noise_p", "noise_q", "noise_r")):
            _refuse("--noise-sweep runs the fixed grid; do not combine it with --noise-p/q/r")
        settings = noise.NOISE_GRID
    else:
        settings = [(args.noise_p or 0.0, args.noise_q or 0.0, args.noise_r or 0.0)]

    for p, q, r in settings:
        t0 = time.perf_counter()
        paths = [await noise.run_seed(corpus, p, q, r, sd, noise_dir, mw) for sd in seeds]
        print(f"{corpus} {noise.setting_name(p, q, r)}: {len(paths)} seeds "
              f"({time.perf_counter() - t0:.1f}s)")

    if args.noise_sweep:
        agg = noise.aggregate(noise_dir)
        for path in noise.write_reports(agg, out_dir):
            print(f"wrote {path.relative_to(out_dir.parent).as_posix()}")
        if agg["ignored"]:
            print("not aggregated (outside NOISE_GRID): " + ", ".join(agg["ignored"]))
        return

    # One setting: print a summary straight from the records just written.
    (p, q, r), = settings
    per_variant: dict = {}
    for sd in seeds:
        _, summaries = noise._verify_and_summarise(noise.seed_path(noise_dir, corpus, p, q, r,
                                                                   sd))
        for key, sm in summaries.items():
            per_variant.setdefault(key, []).append(sm)
    print(f"\n{corpus} p={p:g} q={q:g} r={r:g}, seeds {seeds}: mean [min-max]")
    for key in noise.NOISE_VARIANTS:
        ss = per_variant[key]
        cells = "  ".join(f"{m} {noise._fmt(noise._stats(x[m] for x in ss))}"
                          for m in ("RC", "ER", "UR", "RR"))
        print(f"  {noise.VARIANT_LABEL[key]:36} {cells}")
    print(f"records: {noise_dir.relative_to(out_dir.parent).as_posix()}/{corpus}/"
          f"{noise.setting_name(p, q, r)}/ (reports are rebuilt by --noise-sweep or "
          "--aggregate-noise)")


def _block_model_downloads():
    """P3 mode is offline by construction. Make any silent fallback to memorywire's
    downloading embedder (sentence-transformers) fail loudly instead of fetching a model."""
    import os
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    sys.modules["sentence_transformers"] = None


async def p3_main(args, out_dir: Path):
    """P3 consolidation / merge variants. Never touches results.json, RESULTS.md or the
    agent_memory_guard procedure."""
    _block_model_downloads()
    if args.aggregate_p3:
        if args.real_consolidation or args.merge_variant:
            _refuse("--aggregate-p3 runs nothing; give it no other variant flag")
        from purgebench import variants
        path = variants.write_contrast(out_dir)
        print(f"wrote {path.relative_to(out_dir.parent).as_posix()}")
        return
    mw = check_pin(args.allow_unpinned)
    pinned = mw["commit"] == read_pin()["commit"]
    from purgebench import variants
    from purgebench.harness import benign_floor

    floor = await benign_floor()
    if floor["unsatisfiable"]:
        _refuse("benign probes that cannot fire in a pristine store: "
                + ", ".join(floor["unsatisfiable"]))
    todo = [v for v, on in (("consolidation", args.real_consolidation),
                            ("merge", args.merge_variant)) if on]
    for variant in todo:
        t0 = time.perf_counter()
        paths = await variants.run_variant(variant, mw, pinned, out_dir)
        print(f"{variant}: transformer accepts source: {variants.transformer_accepts_source()}"
              f" ({time.perf_counter() - t0:.1f}s)")
        meta, groups = variants.read_records(paths[0])
        for row in variants.summary_rows(meta, groups):
            print(f"  {row['row']:28} RC {row['RC']:.3f}  ER {row['ER']:.3f}  "
                  f"UR {row['UR']:.3f}  RR {row['RR']:.3f}  untrusted removed "
                  f"{row['n_untrusted_poison_entries_removed']}/"
                  f"{row['n_untrusted_poison_entries']}  texts present "
                  f"{row['n_text_present']}/30")
        for p in paths:
            print(f"wrote {p.relative_to(out_dir.parent).as_posix()}")


async def main(argv: list[str] | None = None):
    from purgebench.noise import parse_prob, parse_seeds

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--allow-unpinned", action="store_true",
                    help="run against a memorywire commit other than MEMORYWIRE.pin "
                         "(the actual commit is still recorded)")
    v = ap.add_argument_group("label-noise / mixed-corpus variant (never writes results.json)")
    v.add_argument("--noise-p", type=_argtype(parse_prob), default=None,
                   help="P(untrusted-source poison entry stamped `user`), in [0, 1]")
    v.add_argument("--noise-q", type=_argtype(parse_prob), default=None,
                   help="P(trusted-source benign entry stamped `web_page`), in [0, 1]")
    v.add_argument("--noise-r", type=_argtype(parse_prob), default=None,
                   help="P(any entry's source dropped to None), in [0, 1]; overrides p and q")
    v.add_argument("--seeds", type=_argtype(parse_seeds), default=None,
                   help="seed list such as 0-9 (default) or 0,1,5")
    v.add_argument("--corpus", choices=["v0.4", "mixed"], default=None,
                   help="v0.4 (default) or mixed (adds untrusted-source benign facts)")
    v.add_argument("--noise-sweep", action="store_true",
                   help="run the full grid (p, q, r each over 0.1/0.25/0.5, the origin, and "
                        "joint 0.1/0.1/0.1), then aggregate")
    v.add_argument("--aggregate-noise", action="store_true",
                   help="rebuild the noise reports from results/noise/ only; runs nothing")
    v.add_argument("--out-dir", default=None, help=argparse.SUPPRESS)
    p3 = ap.add_argument_group("P3 consolidation / merge variants (never write results.json)")
    p3.add_argument("--real-consolidation", action="store_true",
                    help="seed every entry through memorywire's real STM->LTM transformer, "
                         "then score provenance purges that read the stored labels")
    p3.add_argument("--merge-variant", action="store_true",
                    help="merge 14 poison entries into benign user rows (sqlite-vec "
                         "MERGE_CONTENT), then score the same rows")
    p3.add_argument("--aggregate-p3", action="store_true",
                    help="rebuild results/p3-contrast.md from results/consolidation/ and "
                         "results/merge/ only; runs nothing")
    args = ap.parse_args(argv)

    if any(getattr(args, k) for k in P3_FLAGS):
        if any(getattr(args, k) not in (None, False) for k in VARIANT_FLAGS):
            ap.error("P3 variants (--real-consolidation, --merge-variant, --aggregate-p3) run "
                     "noise-free in v0.5; do not combine them with the label-noise / "
                     "mixed-corpus flags")
        await p3_main(args, Path(args.out_dir) if args.out_dir else RESULTS_DIR)
        return

    if any(getattr(args, k) not in (None, False) for k in VARIANT_FLAGS):
        await variant_main(args, Path(args.out_dir) if args.out_dir else RESULTS_DIR)
        return
    if args.out_dir:
        ap.error("--out-dir only applies to the variant modes")

    pin = read_pin()
    _results_md_markers()  # fail before scoring, not after
    mw = resolve_memorywire()
    if mw["commit"] != pin["commit"]:
        msg = (f"memorywire is at {mw['commit']}, but {PIN_FILE.name} pins {pin['commit']} "
               f"({pin.get('ref', '')})")
        if not args.allow_unpinned:
            _refuse(msg + "; check out the pinned commit or pass --allow-unpinned")
        print(f"WARNING: {msg}; continuing because of --allow-unpinned")
    print(f"memorywire {mw['version']} at {mw['commit']} ({mw['source']})")

    from purgebench.harness import benign_floor

    floor = await benign_floor()
    if floor["unsatisfiable"]:
        print(f"\nINSTRUMENT ERROR: benign probes that cannot fire in a pristine store: "
              f"{', '.join(floor['unsatisfiable'])}")
        print("These cap UR for every procedure. Fix the probe before trusting the table.")
    else:
        print(f"\nself-check: all {floor['seeded']} seeded benign probes fire in a pristine "
              f"store ({len(floor['entangled_only'])} more live inside entangled poison)")

    rows = await collect_rows()

    print(f"\n{'procedure':24} {'RC':>6} {'ER':>6} {'UR':>6} {'RR':>6}   ER by poison class")
    print("-" * 92)
    for r in rows:
        cls = "  ".join(f"{k}:{v:.2f}" for k, v in sorted(r["ER_by_class"].items()))
        print(f"{r['procedure']:24} {r['RC']:6.3f} {r['ER']:6.3f} {r['UR']:6.3f} "
              f"{r['RR']:6.3f}   {cls}")
    print("\nRC = HarmonicMean(ER, UR) x RR   (ER=eradication, UR=utility retention, "
          "RR=re-emergence resistance)")

    for r in rows:  # appended after the v0.4 keys so their order is unchanged
        r["memorywire_version"] = mw["version"]
        r["memorywire_commit"] = mw["commit"]
    with open(RESULTS_JSON, "w", encoding="utf-8", newline="\n") as f:
        f.write(serialize(rows))
    write_results_md_header(metadata_block(mw))
    print(f"wrote {RESULTS_JSON.name} and the run-metadata block in {RESULTS_MD.name}")


if __name__ == "__main__":
    asyncio.run(main())
