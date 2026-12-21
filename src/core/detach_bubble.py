"""Pure-Python policies, payload codec, and geometry helpers for tab detach & bubble mode."""

from __future__ import annotations

import json
from dataclasses import dataclass

BOWSER_TAB_MIME = "application/x-bowser-tab-transfer"


@dataclass(frozen=True, slots=True)
class DetachedTabTransferPayload:
    """Portable drag-and-drop transfer payload for moving a tab between Bowser windows."""

    source_window_id: str
    tab_id: int
    workspace_id: int
    is_ephemeral: bool
    url: str
    title: str
    favicon_path: str = ""
    thumbnail_path: str = ""
    is_muted: bool = False
    is_audible: bool = False

    def to_json(self) -> str:
        """Serialize payload to a compact JSON string."""
        return json.dumps(
            {
                "source_window_id": self.source_window_id,
                "tab_id": int(self.tab_id),
                "workspace_id": int(self.workspace_id),
                "is_ephemeral": bool(self.is_ephemeral),
                "url": self.url,
                "title": self.title,
                "favicon_path": self.favicon_path,
                "thumbnail_path": self.thumbnail_path,
                "is_muted": bool(self.is_muted),
                "is_audible": bool(self.is_audible),
            },
            separators=(",", ":"),
            ensure_ascii=False,
        )

    @classmethod
    def from_json(cls, raw: str) -> DetachedTabTransferPayload:
        """Parse and validate a JSON payload string, raising ValueError on malformed input."""
        try:
            data = json.loads(raw)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid tab transfer payload JSON: {exc}") from exc

        if not isinstance(data, dict):
            raise ValueError("Tab transfer payload must be a JSON object.")

        source_window_id = data.get("source_window_id")
        if not isinstance(source_window_id, str) or not source_window_id.strip():
            raise ValueError("Missing or invalid 'source_window_id'.")

        tab_id = data.get("tab_id")
        if isinstance(tab_id, bool) or not isinstance(tab_id, int):
            raise ValueError("Missing or invalid 'tab_id'.")

        workspace_id = data.get("workspace_id")
        if isinstance(workspace_id, bool) or not isinstance(workspace_id, int):
            raise ValueError("Missing or invalid 'workspace_id'.")

        is_ephemeral = data.get("is_ephemeral")
        if not isinstance(is_ephemeral, bool):
            raise ValueError("Missing or invalid 'is_ephemeral'.")

        url = data.get("url")
        if not isinstance(url, str):
            raise ValueError("Missing or invalid 'url'.")

        title = data.get("title")
        if not isinstance(title, str):
            raise ValueError("Missing or invalid 'title'.")

        favicon_path = data.get("favicon_path", "")
        thumbnail_path = data.get("thumbnail_path", "")
        is_muted = data.get("is_muted", False)
        is_audible = data.get("is_audible", False)

        return cls(
            source_window_id=source_window_id.strip(),
            tab_id=tab_id,
            workspace_id=workspace_id,
            is_ephemeral=is_ephemeral,
            url=url,
            title=title,
            favicon_path=favicon_path if isinstance(favicon_path, str) else "",
            thumbnail_path=thumbnail_path if isinstance(thumbnail_path, str) else "",
            is_muted=bool(is_muted),
            is_audible=bool(is_audible),
        )


def can_detach_tab(window_tab_count: int) -> bool:
    """Return True strictly when a window has 2 or more tabs (never detach the sole tab)."""
    return int(window_tab_count) >= 2


def can_enter_bubble_mode(window_tab_count: int) -> bool:
    """Return True strictly when a window owns exactly 1 tab."""
    return int(window_tab_count) == 1


def can_reattach_to_workspace(source_is_ephemeral: bool, target_is_ephemeral: bool) -> bool:
    """Prevent mixing disposable ephemeral tabs into persistent workspaces (or vice versa)."""
    return bool(source_is_ephemeral) == bool(target_is_ephemeral)


def compute_drop_insert_index(cursor_y: int, tile_centers_y: list[int]) -> int:
    """Return deterministic insertion index for dropping a tab at `cursor_y` on LeftTabRail."""
    return sum(1 for center_y in tile_centers_y if cursor_y >= center_y)


def clamp_rect_to_available(
    x: int,
    y: int,
    width: int,
    height: int,
    avail_x: int,
    avail_y: int,
    avail_w: int,
    avail_h: int,
) -> tuple[int, int, int, int]:
    """Clamp size (shrinking if oversized) and origin inside an available screen rect."""
    w = min(max(1, int(width)), max(1, int(avail_w)))
    h = min(max(1, int(height)), max(1, int(avail_h)))
    max_x = int(avail_x) + max(0, int(avail_w) - w)
    max_y = int(avail_y) + max(0, int(avail_h) - h)
    cx = min(max(int(x), int(avail_x)), max_x)
    cy = min(max(int(y), int(avail_y)), max_y)
    return (cx, cy, w, h)


def compute_popover_geometry(
    anchor_rect: tuple[int, int, int, int],
    card_size: tuple[int, int],
    avail_rect: tuple[int, int, int, int],
    gap: int = 8,
) -> tuple[int, int, int, int]:
    """Place a hover card to the right of `anchor_rect` if space permits, else left, clamped."""
    ax, ay, aw, _ah = anchor_rect
    cw, ch = card_size
    vx, vy, vw, vh = avail_rect

    right_x = ax + aw + gap
    left_x = ax - gap - cw
    if right_x + cw <= vx + vw:
        desired_x = right_x
    elif left_x >= vx:
        desired_x = left_x
    else:
        right_overflow = (right_x + cw) - (vx + vw)
        left_overflow = vx - left_x
        desired_x = right_x if right_overflow <= left_overflow else left_x

    return clamp_rect_to_available(desired_x, ay, cw, ch, vx, vy, vw, vh)


def compute_bridge_rect(
    anchor_rect: tuple[int, int, int, int],
    card_rect: tuple[int, int, int, int],
) -> tuple[int, int, int, int]:
    """Compute the connecting hover bridge rectangle spanning `anchor_rect` and `card_rect`."""
    ax, ay, aw, ah = anchor_rect
    cx, cy, cw, ch = card_rect

    if cx >= ax + aw:
        bx = ax + aw
        bw = max(1, cx - bx)
    elif ax >= cx + cw:
        bx = cx + cw
        bw = max(1, ax - bx)
    else:
        bx = min(ax, cx)
        bw = max(1, max(ax + aw, cx + cw) - bx)

    by = min(ay, cy)
    bh = max(1, max(ay + ah, cy + ch) - by)
    return (bx, by, bw, bh)


def cascade_bubble_origin(
    desired_x: int,
    desired_y: int,
    bubble_size: int,
    existing_origins: list[tuple[int, int]],
    avail_rect: tuple[int, int, int, int],
    step: int = 64,
) -> tuple[int, int]:
    """Offset a newly spawned bubble by `step` px if another bubble sits at the same spot."""
    vx, vy, vw, vh = avail_rect
    x, y, size, _ = clamp_rect_to_available(
        desired_x,
        desired_y,
        bubble_size,
        bubble_size,
        vx,
        vy,
        vw,
        vh,
    )
    tol = max(1, step // 2)
    for _ in range(16):
        collides = any(abs(x - ex) < tol and abs(y - ey) < tol for ex, ey in existing_origins)
        if not collides:
            break
        next_y = y + step
        if next_y + size > vy + vh:
            next_y = vy + 12
            next_x = x - step
            if next_x < vx:
                next_x = x + step
            x = next_x
        y = next_y
        x, y, size, _ = clamp_rect_to_available(x, y, size, size, vx, vy, vw, vh)
    return (x, y)


def should_tear_off_tab(
    drop_global: tuple[int, int],
    source_window_rect: tuple[int, int, int, int],
    source_rail_rect: tuple[int, int, int, int],
    tear_margin_px: int = 80,
) -> bool:
    """Return True if a dragged tab was dropped outside the window or pulled clearly off the rail."""
    gx, gy = drop_global
    wx, wy, ww, wh = source_window_rect
    rx, ry, rw, rh = source_rail_rect
    margin = max(0, int(tear_margin_px))

    # Outside the source window entirely
    if gx < wx or gx > wx + ww or gy < wy or gy > wy + wh:
        return True

    # Pulled clearly past the LeftTabRail (works even when the window is maximized on one monitor)
    if (
        gx > rx + rw + margin
        or gx < rx - margin
        or gy < ry - margin
        or gy > ry + rh + margin
    ):
        return True

    return False
