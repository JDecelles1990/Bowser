"""Pure-Python Unified Command Palette model, prefix router, and fuzzy scorer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Sequence

PaletteCategory = Literal[
    "workspace_tab",
    "favorite_side_app",
    "command",
    "web_memory",
    "ai_skill",
]

PREFIX_TO_CATEGORY: dict[str, PaletteCategory] = {
    "@": "workspace_tab",
    "★": "favorite_side_app",
    "*": "favorite_side_app",
    ">": "command",
    "#": "web_memory",
    "?": "ai_skill",
}

CATEGORY_LABELS: dict[PaletteCategory, str] = {
    "workspace_tab": "Workspace / Tab",
    "favorite_side_app": "Favorite / Side-App",
    "command": "Command",
    "web_memory": "Web Memory",
    "ai_skill": "Ollama AI",
}


@dataclass(frozen=True, slots=True)
class PaletteItem:
    """Single actionable item displayed inside the Unified Command Palette."""

    item_id: str
    category: PaletteCategory
    prefix: str
    emoji: str
    title: str
    subtitle: str
    payload: tuple[tuple[str, Any], ...] = ()

    def payload_dict(self) -> dict[str, Any]:
        return dict(self.payload)


def parse_palette_query(raw_query: str) -> tuple[PaletteCategory | None, str]:
    """Split optional leading provider prefix (`@`, `★`/`*`, `>`, `#`, `?`) from query."""
    stripped = (raw_query or "").lstrip()
    if not stripped:
        return None, ""
    first = stripped[0]
    category = PREFIX_TO_CATEGORY.get(first)
    if category is not None:
        return category, stripped[1:].strip()
    return None, stripped.strip()


def fuzzy_score(query: str, target: str) -> float:
    """Score `query` against `target` (0.0 = no match, higher = tighter match)."""
    q = (query or "").strip().lower()
    if not q:
        return 1.0
    text = (target or "").lower()
    if not text:
        return 0.0

    if q == text:
        return 200.0
    if text.startswith(q):
        return 150.0 - min(len(text) - len(q), 40) * 0.2

    idx = text.find(q)
    if idx != -1:
        boundary_bonus = 20.0 if (idx == 0 or text[idx - 1] in " /._-:") else 0.0
        return 100.0 + boundary_bonus - idx * 0.25

    # Ordered subsequence match with word-boundary bonuses
    qi = 0
    score = 0.0
    consecutive = 0
    for ti, ch in enumerate(text):
        if qi < len(q) and ch == q[qi]:
            consecutive += 1
            boundary = 4.0 if (ti == 0 or text[ti - 1] in " /._-:") else 1.0
            score += boundary + consecutive * 1.5
            qi += 1
        else:
            consecutive = 0
    if qi < len(q):
        return 0.0
    return score


def filter_palette_items(
    raw_query: str,
    items: Sequence[PaletteItem],
    *,
    limit: int = 30,
) -> list[PaletteItem]:
    """Filter and rank `PaletteItem` entries honoring optional provider prefixes."""
    category, term = parse_palette_query(raw_query)
    candidates = [item for item in items if category is None or item.category == category]
    if not term:
        return candidates[:limit]

    scored: list[tuple[float, int, PaletteItem]] = []
    for idx, item in enumerate(candidates):
        title_score = fuzzy_score(term, item.title)
        sub_score = fuzzy_score(term, item.subtitle) * 0.65
        best = max(title_score, sub_score)
        if best > 0.0:
            scored.append((best, idx, item))

    scored.sort(key=lambda tup: (-tup[0], tup[1]))
    return [tup[2] for tup in scored[:limit]]
