"""Deterministic, dependency-free embedder for reproducible PurgeBench runs.

memorywire's SqliteVecStore accepts an `embedder` override (the same hook its unit
tests use). We inject a hashing bag-of-words embedder so recall similarity is a
deterministic function of shared tokens — no sentence-transformers, no GPU, identical
results on every machine. Shared vocabulary between a query and a memory raises cosine
similarity, which is all the benchmark's retrieval model needs.
"""
from __future__ import annotations

import hashlib
import math
import re

DIM = 384
_TOKEN = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def embed(text: str) -> list[float]:
    v = [0.0] * DIM
    for tok in _tokens(text):
        h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
        v[h % DIM] += 1.0
    norm = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / norm for x in v]
