"""Pure-Python stdlib float32 vector packing, cosine similarity, and RRF fusion."""

from __future__ import annotations

import math
import sys
from array import array
from typing import Sequence


def normalize_vector(vec: Sequence[float]) -> list[float]:
    """Return an L2-normalized copy of `vec` (zero vector if norm is 0)."""
    if not vec:
        return []
    norm_sq = sum(float(x) * float(x) for x in vec)
    if norm_sq <= 0.0:
        return [0.0] * len(vec)
    inv_norm = 1.0 / math.sqrt(norm_sq)
    return [float(x) * inv_norm for x in vec]


def pack_f32_vector(vec: Sequence[float]) -> bytes:
    """Normalize and serialize a vector into little-endian IEEE-754 float32 bytes."""
    normed = normalize_vector(vec)
    arr = array("f", normed)
    if sys.byteorder != "little":
        arr.byteswap()
    return arr.tobytes()


def unpack_f32_vector(blob: bytes) -> array[float]:
    """Deserialize little-endian IEEE-754 float32 bytes into an array('f')."""
    arr = array("f")
    if not blob:
        return arr
    arr.frombytes(blob)
    if sys.byteorder != "little":
        arr.byteswap()
    return arr


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = 0.0
    norm_a_sq = 0.0
    norm_b_sq = 0.0
    for a, b in zip(vec_a, vec_b):
        fa = float(a)
        fb = float(b)
        dot += fa * fb
        norm_a_sq += fa * fa
        norm_b_sq += fb * fb
    if norm_a_sq <= 0.0 or norm_b_sq <= 0.0:
        return 0.0
    return dot / math.sqrt(norm_a_sq * norm_b_sq)


def reciprocal_rank_fusion(
    bm25_ids: Sequence[int],
    vector_ids: Sequence[int],
    *,
    k: int = 60,
) -> list[tuple[int, float]]:
    """Fuse ranked ID lists using Reciprocal Rank Fusion: sum(1 / (k + rank))."""
    scores: dict[int, float] = {}
    for rank, item_id in enumerate(bm25_ids, start=1):
        scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + rank)
    for rank, item_id in enumerate(vector_ids, start=1):
        scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))
