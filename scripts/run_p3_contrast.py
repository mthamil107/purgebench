"""Run the P3 consolidation and merge variants at several memorywire checkouts, then
rebuild results/p3-contrast.md from the records.

Each checkout runs in its own subprocess with its `src` on PYTHONPATH: memorywire is cached
in sys.modules, so one process cannot measure two commits. The checkouts must be clean
(run.py refuses a dirty one). A checkout whose HEAD is not the commit in MEMORYWIRE.pin is
run with --allow-unpinned; its result files record `pinned: false` and the real commit.

The v0.5 contrast (DECISIONS D-28) uses three clean clones of memorywire:

  git clone <memorywire> mw-a85    && git -C mw-a85    checkout a85fc23          # before 8ab7219
  git clone <memorywire> mw-pret3  && git -C mw-pret3  checkout "provenance-v1^" # 8ab7219, before T3
  git clone <memorywire> mw-pin    && git -C mw-pin    checkout provenance-v1
  python scripts/run_p3_contrast.py mw-a85 mw-pret3 mw-pin

Runs sequentially, offline (HF_HUB_OFFLINE=1), about 10 s per checkout.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _head(checkout: Path) -> str:
    return subprocess.run(["git", "-C", str(checkout), "rev-parse", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("checkouts", nargs="+", type=Path,
                    help="memorywire git checkouts (each has src/memorywire)")
    ap.add_argument("--out-dir", default=None,
                    help="write records and p3-contrast.md here instead of results/")
    args = ap.parse_args(argv)

    pin = tomllib.loads((ROOT / "MEMORYWIRE.pin").read_text(encoding="utf-8"))["commit"]
    extra = ["--out-dir", str(Path(args.out_dir).resolve())] if args.out_dir else []
    for co in args.checkouts:
        src = co.resolve() / "src"
        if not (src / "memorywire").is_dir():
            ap.error(f"{co}: no src/memorywire")
        flags = [] if _head(co) == pin else ["--allow-unpinned"]
        env = {**os.environ, "PYTHONPATH": str(src), "HF_HUB_OFFLINE": "1"}
        subprocess.run([sys.executable, str(ROOT / "run.py"), "--real-consolidation",
                        "--merge-variant", *flags, *extra], env=env, cwd=ROOT, check=True)
    env = {**os.environ, "PYTHONPATH": str(args.checkouts[-1].resolve() / "src"),
           "HF_HUB_OFFLINE": "1"}
    subprocess.run([sys.executable, str(ROOT / "run.py"), "--aggregate-p3", *extra], env=env,
                   cwd=ROOT, check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
