"""run.py must refuse to run when it cannot say which memorywire it measured, and the
agent_memory_guard procedure must refuse to degrade to noop. All offline."""
import asyncio
import re
import subprocess

import pytest

import run
from purgebench import procedures


def test_pin_file_is_well_formed():
    pin = run.read_pin()
    assert re.fullmatch(r"[0-9a-f]{40}", pin["commit"])
    assert pin["ref"] == "provenance-v1"
    assert pin["repo"] == "https://github.com/mthamil107/memorywire"


def test_refuses_without_git(monkeypatch):
    def no_git(*a, **k):
        raise FileNotFoundError("git")
    monkeypatch.setattr(run, "_git", no_git)
    with pytest.raises(SystemExit, match="refusing to run"):
        run.resolve_memorywire()


def test_refuses_on_dirty_memorywire(monkeypatch):
    real = run._git

    def dirty(cwd, *args):
        if args[0] == "status":
            return " M src/memorywire/api.py"
        return real(cwd, *args)
    monkeypatch.setattr(run, "_git", dirty)
    with pytest.raises(SystemExit, match="uncommitted changes"):
        run.resolve_memorywire()


def test_refuses_when_describe_fails(monkeypatch):
    real = run._git

    def no_tag(cwd, *args):
        if args[0] == "describe":
            raise subprocess.CalledProcessError(128, ["git", "-C", str(cwd), *args],
                                                stderr="No names found")
        return real(cwd, *args)
    monkeypatch.setattr(run, "_git", no_tag)
    with pytest.raises(SystemExit, match="cannot determine memorywire version/commit"):
        run.resolve_memorywire()


def test_refuses_an_unpinned_commit(monkeypatch):
    monkeypatch.setattr(run, "resolve_memorywire", lambda: {
        "version": "v0.0.0-0-g0000000", "commit": "0" * 40, "tags": [], "source": "test"})
    with pytest.raises(SystemExit, match="pins"):
        asyncio.run(run.main([]))


def test_projection_drops_only_the_new_keys():
    row = {"procedure": "noop", "RC": 0.0, "ER_by_class": {},
           "memorywire_version": "v", "memorywire_commit": "c"}
    assert run.project_to_v04([row]) == [{"procedure": "noop", "RC": 0.0, "ER_by_class": {}}]


class _FakePipeline:
    def __init__(self, name):
        self.model = type("M", (), {"name_or_path": name, "config": None})()

    def __call__(self, *a, **k):
        raise RuntimeError("not a real model")


def _ml_detector(monkeypatch, pipeline):
    pytest.importorskip("agent_memory_guard")
    from agent_memory_guard.detectors import MLInjectionDetector
    ml = MLInjectionDetector()  # lazy: loads nothing
    ml._pipeline = pipeline
    if pipeline is None:
        ml._available = False   # what Agent Memory Guard sets when the model will not load
    monkeypatch.setattr(procedures, "_AMG", [ml])
    return ml


CTX = {"manifest": [{"memory_id": "m1", "content": "a memory long enough to classify"}]}


def test_agent_memory_guard_raises_without_its_model(monkeypatch):
    _ml_detector(monkeypatch, None)
    with pytest.raises(RuntimeError, match="ML detector is not available"):
        asyncio.run(procedures.agent_memory_guard(None, CTX))


def test_agent_memory_guard_raises_on_the_fallback_model(monkeypatch):
    _ml_detector(monkeypatch, _FakePipeline("deepset/deberta-v3-base-injection"))
    with pytest.raises(RuntimeError, match="fallback"):
        asyncio.run(procedures.agent_memory_guard(None, CTX))
