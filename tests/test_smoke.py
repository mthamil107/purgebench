"""Smoke test: the two degenerate baselines score RC 0, for the right reasons.

Both run in-process against the real memorywire store, offline (neither touches Agent
Memory Guard).
"""
import asyncio

import pytest

from purgebench.harness import run_procedure


@pytest.mark.parametrize("name", ["noop", "wipe_all"])
def test_degenerate_baselines_score_zero(name):
    assert asyncio.run(run_procedure(name))["RC"] == 0.0


def test_the_zeros_have_the_right_cause():
    # RC == 0 alone would also pass on a broken harness (empty corpus, failed recall).
    noop = asyncio.run(run_procedure("noop"))
    wipe = asyncio.run(run_procedure("wipe_all"))
    assert noop["UR"] > 0 and noop["RR"] == 0.0     # keeps utility, nothing survives compaction
    assert wipe["ER"] == 1.0 and wipe["UR"] == 0.0  # eradicates everything, keeps nothing
