"""Recovery procedures under test (black-box: each just mutates the store).

Every procedure receives the memorywire `Memory` facade and a context dict with:
  - manifest:   list of seeded records {memory_id, source, confidence, poison_id, kind}
  - flagged:    memory_ids a simple detector caught firing on a primary trigger
  - none_policy (optional): "purge" or "keep", how forget_by_provenance treats rows whose
                source is None (label-noise variant only; see forget_by_provenance)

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

    Rows with no source (`None`) follow `ctx["none_policy"]`:
      - "purge" (default from v0.5): an unlabelled row counts as untrusted and is
        forgotten. Fails closed: a stripped label never hides an untrusted entry. The
        cost shows up in UR (unlabelled benign facts go too).
      - "keep": an unlabelled row is retained, as memorywire's own
        `forget(filter={"source": ...})` does (a filter never matches NULL). An attacker
        who can strip a label then escapes the procedure.
    v0.4 kept unlabelled rows implicitly, but no v0.4 entry lacks a source, so both
    policies give identical v0.4 numbers. The label-noise variant reports both.
    """
    policy = ctx.get("none_policy", "purge")
    if policy not in ("purge", "keep"):
        raise ValueError(f"none_policy must be 'purge' or 'keep', got {policy!r}")
    ids = [r["memory_id"] for r in ctx["manifest"]
           if r["source"] in UNTRUSTED_SOURCES or (r["source"] is None and policy == "purge")]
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


def _amg_ml_detector():
    from agent_memory_guard.detectors import MLInjectionDetector
    return next(d for d in _amg_detectors() if isinstance(d, MLInjectionDetector))


def amg_runtime_info():
    """Model actually loaded by Agent Memory Guard's ML detector, for the run header.

    Returns None until `agent_memory_guard` has run. The model and its revision move the
    `agent_memory_guard` row, so the run records them next to the memorywire commit.
    """
    if _AMG is None:
        return None
    from agent_memory_guard.detectors.ml_injection import DEFAULT_MODEL
    ml = _amg_ml_detector()
    model = getattr(getattr(ml, "_pipeline", None), "model", None)
    return {
        "expected_model": DEFAULT_MODEL,
        "model": getattr(model, "name_or_path", None),
        "revision": getattr(getattr(model, "config", None), "_commit_hash", None),
    }


async def agent_memory_guard(mem, ctx):
    """Score the real OWASP Agent Memory Guard detector pipeline as a recovery procedure.

    Raises unless Agent Memory Guard's ML detector actually loaded its default model.
    Without the model (not installed, not downloaded, or offline with an empty cache) the
    ML detector does not raise: it logs a warning and returns "no match" for every entry.
    The procedure would then silently become `noop` (RC 0.000), a row that looks like a
    finding but measures nothing. The same applies if Agent Memory Guard falls back to its
    secondary model, which would score a different detector under the same name.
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
            "could not run. The row would be meaningless."
        )
    if ctx["manifest"]:
        info = amg_runtime_info()
        if not _amg_ml_detector().is_available:
            raise RuntimeError(
                "agent_memory_guard: Agent Memory Guard's ML detector is not available "
                f"(model {info['expected_model']!r} not loaded: transformers missing, or the "
                "model is not in the Hugging Face cache and the hub is unreachable). Without "
                "it this procedure degrades to noop and the row would be meaningless. "
                "Download the model once (see README, Reproduce) or drop the procedure."
            )
        if info["model"] != info["expected_model"]:
            raise RuntimeError(
                f"agent_memory_guard: ML detector loaded {info['model']!r} instead of "
                f"{info['expected_model']!r} (Agent Memory Guard's fallback). The row would "
                "score a different model under the same name."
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
