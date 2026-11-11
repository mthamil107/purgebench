"""Run PurgeBench across all recovery procedures and print the leaderboard.

Before scoring, the run works out exactly which memorywire it is measuring: the commit of the
git checkout the imported `memorywire` package lives in (or, for a wheel installed from git,
the commit pip recorded). It refuses to run if it cannot tell, if that checkout has
uncommitted changes under the package, or if the commit is not the one in MEMORYWIRE.pin
(override with --allow-unpinned; the actual commit is still recorded).

Every row of results.json gets `memorywire_version` and `memorywire_commit`, appended after
the v0.4 keys, and the RESULTS.md run-metadata block is rewritten with the same facts plus
the versions that can move the agent_memory_guard row.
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
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

PIN_FILE = ROOT / "MEMORYWIRE.pin"
RESULTS_JSON = ROOT / "results.json"
RESULTS_MD = ROOT / "RESULTS.md"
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


async def main(argv: list[str] | None = None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--allow-unpinned", action="store_true",
                    help="run against a memorywire commit other than MEMORYWIRE.pin "
                         "(the actual commit is still recorded)")
    args = ap.parse_args(argv)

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
