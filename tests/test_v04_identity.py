"""Full v0.4 reproduction check (slow, needs Agent Memory Guard's cached ML model).

Runs every procedure, removes the keys added after v0.4, serialises exactly as run.py does,
and compares bytes with results/v0.4-reference.json. Skipped unless PURGEBENCH_FULL=1.
"""
import asyncio
import os
from pathlib import Path

import pytest

import run

pytestmark = pytest.mark.skipif(os.environ.get("PURGEBENCH_FULL") != "1",
                                reason="set PURGEBENCH_FULL=1 (needs the cached ML model)")

REFERENCE = Path(run.ROOT, "results", "v0.4-reference.json")


def test_current_run_reproduces_v04_byte_for_byte():
    rows = asyncio.run(run.collect_rows())
    assert run.serialize(run.project_to_v04(rows)).encode("utf-8") == REFERENCE.read_bytes()
