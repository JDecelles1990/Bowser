"""Dark Neon Glass palette tokens, QSS builder, and multi-monitor geometry helpers."""

from __future__ import annotations

from PySide6.QtCore import QRect

BG_OBSIDIAN = "#0B0E17"
BG_SURFACE = "#111626"
BG_CARD = "#141B2D"
BG_GLASS = "rgba(15, 20, 34, 215)"
BG_GLASS_STRONG = "rgba(15, 20, 34, 240)"
BORDER_SUBTLE = "rgba(255, 255, 255, 28)"
TEXT_PRIMARY = "#F1F5F9"
TEXT_SECONDARY = "#94A3B8"
BRAND_EMBER = "#FF4D2E"
SHIELD_EMERALD = "#10B981"
SHIELD_AMBER = "#F59E0B"


def hex_to_rgba(hex_color: str, alpha: int) -> str:
    """Convert #RRGGBB into a Qt stylesheet rgba(r, g, b, a) string."""
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) != 6:
        return f"rgba(0, 229, 255, {alpha})"
    try:
        r = int(cleaned[0:2], 16)
        g = int(cleaned[2:4], 16)
        b = int(cleaned[4:6], 16)
    except ValueError:
        return f"rgba(0, 229, 255, {alpha})"
    return f"rgba({r}, {g}, {b}, {max(0, min(255, alpha))})"


def clamp_rect_to_screen(rect: QRect, available: QRect) -> QRect:
    """Clamp a window or overlay QRect inside the active screen's availableGeometry()."""
    if not available.isValid():
        return rect

    w = min(max(120, rect.width()), available.width())
    h = min(max(80, rect.height()), available.height())

    max_x = available.right() - w + 1
    max_y = available.bottom() - h + 1
    x = min(max(rect.x(), available.left()), max(available.left(), max_x))
    y = min(max(rect.y(), available.top()), max(available.top(), max_y))
    return QRect(x, y, w, h)


def build_stylesheet(accent_hex: str) -> str:
    """Generate the Dark Neon Glass QSS stylesheet tinted to `accent_hex`."""
    accent_soft = hex_to_rgba(accent_hex, 55)
    accent_mid = hex_to_rgba(accent_hex, 130)
    accent_glow = hex_to_rgba(accent_hex, 215)
    ember_soft = hex_to_rgba(BRAND_EMBER, 55)
    ember_glow = hex_to_rgba(BRAND_EMBER, 200)
    emerald_soft = hex_to_rgba(SHIELD_EMERALD, 65)
    emerald_glow = hex_to_rgba(SHIELD_EMERALD, 215)
    amber_soft = hex_to_rgba(SHIELD_AMBER, 75)
    amber_glow = hex_to_rgba(SHIELD_AMBER, 225)

    return f"""
    QMainWindow {{
        background-color: {BG_OBSIDIAN};
        color: {TEXT_PRIMARY};
    }}

    #BowserRootFrame {{
        background-color: {BG_OBSIDIAN};
        border: 2px solid {accent_glow};
        border-radius: 12px;
    }}

    #FocusCanvas, #OverviewPage, QStackedWidget {{
        background-color: {BG_OBSIDIAN};
        color: {TEXT_PRIMARY};
    }}

    QSplitter::handle {{
        background-color: {accent_soft};
        width: 2px;
    }}

    /* Floating Neon Glass Overlays */
    #TopGlassPill, #RightSideAppPopover, #SpotlightUrlBar, #WorkspaceToast, #SidePane,
    #ShieldBlockedToast, #WebMemoryDrawer, #AIPopover, #CapturePopover, #CommandPalette {{
        background-color: {BG_GLASS};
        border: 1px solid {accent_mid};
        border-radius: 14px;
        color: {TEXT_PRIMARY};
    }}

    #SpotlightUrlBar, #WebMemoryDrawer, #AIPopover, #CapturePopover, #CommandPalette {{
        background-color: {BG_GLASS_STRONG};
        border: 1px solid {accent_glow};
        border-radius: 16px;
    }}

    #ShieldBlockedToast {{
        background-color: {BG_GLASS_STRONG};
        border: 1px solid {amber_glow};
        border-radius: 12px;
    }}

    #EdgeGlowNubTop, #EdgeGlowNubRight {{
        background-color: {accent_glow};
        border-radius: 3px;
    }}

    /* Compact Emoji Icon Buttons */
    QPushButton.EmojiIconBtn {{
        background-color: rgba(255, 255, 255, 10);
        border: 1px solid rgba(255, 255, 255, 22);
        border-radius: 8px;
        color: {TEXT_PRIMARY};
        font-size: 14px;
        min-width: 28px;
        min-height: 28px;
        max-width: 32px;
        max-height: 32px;
        padding: 2px;
    }}
    QPushButton.EmojiIconBtn:hover {{
        background-color: {accent_soft};
        border-color: {accent_glow};
    }}
    QPushButton.EmojiIconBtn:pressed {{
        background-color: {accent_mid};
    }}
    QPushButton.EmojiIconBtn[active="true"] {{
        background-color: {accent_soft};
        border-color: {accent_glow};
    }}

    QPushButton#PassThroughBtn[passthrough="true"] {{
        background-color: {ember_soft};
        border-color: {ember_glow};
    }}

    QPushButton#ShieldBtn[shielded="true"] {{
        background-color: {emerald_soft};
        border-color: {emerald_glow};
    }}
    QPushButton#ShieldBtn[blocked="true"] {{
        background-color: {amber_soft};
        border-color: {amber_glow};
    }}

    QPushButton#AIBtn[online="false"] {{
        color: {TEXT_SECONDARY};
        background-color: rgba(255, 255, 255, 6);
    }}
    QPushButton#AIBtn[online="true"] {{
        border-color: {accent_mid};
    }}

    QPushButton#PillUrlReadout {{
        background-color: rgba(255, 255, 255, 12);
        border: 1px solid rgba(255, 255, 255, 26);
        border-radius: 9px;
        color: {TEXT_PRIMARY};
        padding: 4px 12px;
        font-size: 12px;
        text-align: left;
    }}
    QPushButton#PillUrlReadout:hover {{
        border-color: {accent_glow};
        background-color: {accent_soft};
    }}

    QLineEdit#SpotlightInput, QLineEdit#OverviewFilterInput, QLineEdit#MemorySearchInput,
    QLineEdit#PaletteSearchInput {{
        background-color: rgba(11, 14, 23, 210);
        border: 1px solid {accent_mid};
        border-radius: 10px;
        color: {TEXT_PRIMARY};
        padding: 8px 12px;
        font-size: 14px;
        selection-background-color: {accent_mid};
    }}
    QLineEdit#SpotlightInput:focus, QLineEdit#OverviewFilterInput:focus, QLineEdit#MemorySearchInput:focus,
    QLineEdit#PaletteSearchInput:focus {{
        border: 1px solid {accent_glow};
    }}

    /* Overview Page Zones */
    #OverviewCommandBar, #GlobalFavoritesDock {{
        background-color: {BG_GLASS};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 12px;
    }}

    QPushButton.FavoriteChip {{
        background-color: rgba(255, 255, 255, 12);
        border: 1px solid rgba(255, 255, 255, 24);
        border-radius: 10px;
        color: {TEXT_PRIMARY};
        padding: 5px 10px;
        font-size: 12px;
    }}
    QPushButton.FavoriteChip:hover {{
        background-color: {accent_soft};
        border-color: {accent_glow};
    }}

    QPushButton.ActionPillBtn {{
        background-color: {accent_soft};
        border: 1px solid {accent_mid};
        border-radius: 9px;
        color: {TEXT_PRIMARY};
        padding: 6px 12px;
        font-size: 12px;
        font-weight: 600;
    }}
    QPushButton.ActionPillBtn:hover {{
        background-color: {accent_mid};
        border-color: {accent_glow};
    }}

    QPushButton#NewTaskBtn {{
        background-color: {ember_soft};
        border: 1px solid {ember_glow};
    }}
    QPushButton#NewTaskBtn:hover {{
        background-color: {ember_glow};
    }}

    #WorkspaceColumn {{
        background-color: {BG_SURFACE};
        border: 1px solid rgba(255, 255, 255, 24);
        border-radius: 12px;
    }}
    #WorkspaceColumn[hibernated="true"] {{
        background-color: rgba(17, 22, 38, 130);
    }}

    #TabCard {{
        background-color: {BG_CARD};
        border: 1px solid rgba(255, 255, 255, 20);
        border-radius: 9px;
    }}
    #TabCard:hover {{
        border-color: {accent_mid};
        background-color: rgba(26, 35, 58, 235);
    }}
    #TabCard[active="true"] {{
        border: 1px solid {accent_glow};
        background-color: rgba(22, 32, 54, 245);
    }}

    #EphemeralShelf {{
        background-color: rgba(15, 20, 34, 195);
        border: 1px dashed {ember_glow};
        border-radius: 12px;
    }}
    #EphemeralCard {{
        background-color: {BG_CARD};
        border: 1px dashed rgba(255, 77, 46, 150);
        border-radius: 10px;
    }}

    /* Web Memory & AI Popover Components */
    #OverviewMemorySection {{
        background-color: rgba(15, 20, 34, 195);
        border: 1px solid {accent_soft};
        border-radius: 12px;
    }}
    #MemoryHitCard, #PaletteItemCard {{
        background-color: {BG_CARD};
        border: 1px solid rgba(255, 255, 255, 20);
        border-radius: 10px;
    }}
    #MemoryHitCard:hover, #MemoryHitCard[selected="true"],
    #PaletteItemCard:hover, #PaletteItemCard[selected="true"] {{
        border-color: {accent_glow};
        background-color: rgba(24, 34, 58, 240);
    }}
    #CapturePreviewLabel {{
        background-color: rgba(11, 14, 23, 220);
        border: 1px solid rgba(255, 255, 255, 20);
        border-radius: 10px;
    }}
    QLabel#MemoryModeBadge, QLabel#OllamaStatusBadge {{
        background-color: rgba(255, 255, 255, 14);
        border: 1px solid rgba(255, 255, 255, 28);
        border-radius: 8px;
        padding: 2px 8px;
        font-size: 11px;
        color: {TEXT_SECONDARY};
    }}
    QLabel#OllamaStatusBadge[online="true"] {{
        background-color: {emerald_soft};
        border-color: {emerald_glow};
        color: {TEXT_PRIMARY};
    }}
    QPushButton.AIActionChip {{
        background-color: rgba(255, 255, 255, 10);
        border: 1px solid rgba(255, 255, 255, 24);
        border-radius: 9px;
        color: {TEXT_PRIMARY};
        padding: 4px 9px;
        font-size: 12px;
    }}
    QPushButton.AIActionChip:hover {{
        background-color: {accent_soft};
        border-color: {accent_glow};
    }}
    QPushButton.AIActionChip[active="true"] {{
        background-color: {accent_mid};
        border-color: {accent_glow};
    }}
    QTextEdit#AIOutputViewer {{
        background-color: rgba(11, 14, 23, 210);
        border: 1px solid rgba(255, 255, 255, 22);
        border-radius: 10px;
        color: {TEXT_PRIMARY};
        padding: 8px;
        font-size: 13px;
    }}

    #StubViewport {{
        background-color: {BG_OBSIDIAN};
        border: none;
    }}
    #StubViewportCard {{
        background-color: {BG_GLASS};
        border: 1px solid {accent_mid};
        border-radius: 16px;
    }}

    QLabel.MutedLabel {{
        color: {TEXT_SECONDARY};
        font-size: 12px;
    }}
    QLabel.SectionTitle {{
        color: {TEXT_PRIMARY};
        font-size: 13px;
        font-weight: 700;
    }}

    QScrollArea {{
        background: transparent;
        border: none;
    }}
    QScrollBar:vertical, QScrollBar:horizontal {{
        background: transparent;
        width: 8px;
        height: 8px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{
        background: rgba(148, 163, 184, 90);
        border-radius: 4px;
        min-height: 24px;
        min-width: 24px;
    }}
    QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{
        background: {accent_mid};
    }}
    QScrollBar::add-line, QScrollBar::sub-line {{
        width: 0px;
        height: 0px;
    }}

    QToolTip {{
        background-color: {BG_SURFACE};
        color: {TEXT_PRIMARY};
        border: 1px solid {accent_glow};
        border-radius: 6px;
        padding: 4px 8px;
        font-size: 12px;
    }}
    """
