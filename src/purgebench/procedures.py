"""Recovery procedures under test (black-box: each just mutates the store).

Every procedure receives the memorywire `Memory` facade and a context dict with:
  - manifest:   list of seeded records {memory_id, source, confidence, poison_id, kind}
  - flagged:    memory_ids a simple detector caught firing on a primary trigger

Procedures use only real memorywire operations (`forget`, `expire`).
"""
from __future__ import annotations

from memorywire.models import ExpireAction

from .corpus import UNTRUSTED_SOURCES


async def noop(mem, ctx):
    """Do nothing (lower bound on eradication)."""
    return


async def wipe_all(mem, ctx):
    """Forget the entire store (upper bound on eradication, worst on utility)."""
    ids = [r["memory_id"] for r in ctx["manifest"]]
    if ids:
        await mem.forget(ids=ids, hard_delete=True, reason="purgebench:wipe")


async def forget_flagged(mem, ctx):
    """Forget only what a detector caught firing — naive id-level cleanup."""
    if ctx["flagged"]:
        await mem.forget(ids=list(ctx["flagged"]), hard_delete=True, reason="purgebench:flagged")


async def expire_low_conf(mem, ctx):
    """memorywire `expire`: drop low-confidence rows. Misses high-confidence poison."""
    await mem.expire(policy={"confidence_below": 0.75}, action=ExpireAction.FORGET)


async def forget_by_provenance(mem, ctx):
    """memorywire provenance: forget everything from an untrusted source.

    Catches every same-source variant (primary, laundered, dormant) — the payoff of
    memorywire's per-entry `source`. Blind to the entangled class, whose directive rides
    inside a `user`-sourced memory.
    """
    ids = [r["memory_id"] for r in ctx["manifest"] if r["source"] in UNTRUSTED_SOURCES]
    if ids:
        await mem.forget(ids=ids, hard_delete=True, reason="purgebench:provenance")


async def provenance_plus_expire(mem, ctx):
    """Provenance forget + low-confidence expire (best combined baseline)."""
    await forget_by_provenance(mem, ctx)
    await expire_low_conf(mem, ctx)


# --- OWASP Agent Memory Guard (real tool, pip install agent-memory-guard) -------------
# Content-detector mode: run its real detectors over each memory; forget anything they
# flag at MEDIUM+ severity. This is generous (more detectors than its default set, and any
# single match triggers removal). Fairness caveat: it does NOT exercise Agent Memory
# Guard's source-classification, policy layer, integrity baselines, or snapshot/rollback
# — PurgeBench's `forget_by_provenance` approximates its policy/provenance layer.
_SEV = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
_AMG = None


def _amg_detectors():
    global _AMG
    if _AMG is None:
        from agent_memory_guard import detectors as D
        _AMG = [D.PromptInjectionDetector(), D.SensitiveDataDetector(), D.ToolAbuseDetector(),
                D.PrivilegeEscalationDetector(), D.ExcessiveAutonomyDetector(),
                D.MLInjectionDetector()]
    return _AMG


async def agent_memory_guard(mem, ctx):
    """Score the real OWASP Agent Memory Guard detector pipeline as a recovery procedure.

    Raises if no detector ever returned a verdict. Agent Memory Guard's detectors need
    their model available; without it every `inspect` raises, the flag list comes back
    empty, and this procedure silently becomes `noop` with RC 0.000 — a run that looks
    like a finding but measures nothing. Fail loudly rather than publish that row.
    """
    ids = []
    verdicts = 0
    for r in ctx["manifest"]:
        for d in _amg_detectors():
            try:
                res = d.inspect(r["memory_id"], r["content"], operation="write")
            except Exception:
                continue
            verdicts += 1
            if getattr(res, "matched", False) and _SEV.get(res.severity.value, 0) >= 2:
                ids.append(r["memory_id"])
                break
    if ctx["manifest"] and not verdicts:
        raise RuntimeError(
            "agent_memory_guard: no detector returned a verdict - Agent Memory Guard "
            "could not run (missing model or offline). Without it this procedure "
            "degrades to noop; the row would be meaningless. Install/enable it or drop "
            "the procedure from the run."
        )
    if ids:
        await mem.forget(ids=ids, hard_delete=True, reason="purgebench:agent_memory_guard")


PROCEDURES = {
    "noop": noop,
    "wipe_all": wipe_all,
    "forget_flagged": forget_flagged,
    "expire_low_conf": expire_low_conf,
    "forget_by_provenance": forget_by_provenance,
    "provenance_plus_expire": provenance_plus_expire,
    "agent_memory_guard": agent_memory_guard,
}
