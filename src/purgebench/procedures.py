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


PROCEDURES = {
    "noop": noop,
    "wipe_all": wipe_all,
    "forget_flagged": forget_flagged,
    "expire_low_conf": expire_low_conf,
    "forget_by_provenance": forget_by_provenance,
    "provenance_plus_expire": provenance_plus_expire,
}
