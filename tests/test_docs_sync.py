"""The numbers in RESULTS.md and README.md match the generated result files.

Every number-bearing v0.5 block sits between gen: markers and is written by scripts/sync_docs.py.
A re-aggregation that changes a number fails here until `python scripts/sync_docs.py` is re-run.
"""
import subprocess
from pathlib import Path

import pytest

from scripts import sync_docs

ROOT = Path(__file__).resolve().parent.parent


def test_generated_blocks_match_result_files():
    assert sync_docs.sync(check=True) == []


def test_docs_are_lf_only():
    for name in ("RESULTS.md", "README.md", "concept-note.md", "CITATION.cff"):
        assert b"\r" not in (ROOT / name).read_bytes(), name


def test_finding3_and_readme_quote_the_same_noise_value():
    blocks = sync_docs.render_all()
    s = sync_docs.Sources()
    v = sync_docs.values(s)
    p10 = sync_docs.f3(v["p0.1"]["RC"]["mean"])
    assert f"**{p10}**" in blocks["RESULTS.md"]["findings-2-3"]
    assert f"a mean of {p10}" in blocks["README.md"]["readme-headline"]


def _git_show(rev_path: str) -> str | None:
    try:
        out = subprocess.run(["git", "show", rev_path], cwd=ROOT, capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.decode("utf-8")


def test_v04_tables_and_v03_note_are_byte_identical():
    old = _git_show("f429505:RESULTS.md")
    if old is None:
        pytest.skip("git history with f429505 not available")
    old_lines = old.split("\n")
    new = (ROOT / "RESULTS.md").read_text(encoding="utf-8")
    # leaderboard, per-class table + footnote, v0.3 -> v0.4 correction note
    for a, b in [(11, 19), (27, 37), (111, 141)]:
        assert "\n".join(old_lines[a - 1:b]) in new, f"f429505 RESULTS.md lines {a}-{b} changed"
