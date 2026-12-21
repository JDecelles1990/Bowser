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

    #FocusCanvas, #OverviewPage, #SettingsPage, QStackedWidget {{
        background-color: {BG_OBSIDIAN};
        color: {TEXT_PRIMARY};
    }}

    #SettingsNavList {{
        background-color: {BG_SURFACE};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 12px;
        color: {TEXT_PRIMARY};
        padding: 6px;
        font-size: 13px;
    }}
    #SettingsNavList::item {{
        padding: 10px 12px;
        border-radius: 8px;
    }}
    #SettingsNavList::item:selected {{
        background-color: {accent_soft};
        border: 1px solid {accent_glow};
    }}
    #SettingsCard {{
        background-color: {BG_SURFACE};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 12px;
    }}
    QTableWidget {{
        background-color: {BG_CARD};
        border: 1px solid rgba(255, 255, 255, 20);
        border-radius: 8px;
        color: {TEXT_PRIMARY};
        gridline-color: rgba(255, 255, 255, 16);
    }}
    QHeaderView::section {{
        background-color: {BG_SURFACE};
        color: {TEXT_SECONDARY};
        border: none;
        padding: 6px;
        font-weight: 600;
    }}
    QComboBox, QCheckBox {{
        color: {TEXT_PRIMARY};
        font-size: 13px;
    }}
    QComboBox {{
        background-color: {BG_CARD};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 8px;
        padding: 4px 10px;
        min-width: 110px;
    }}

    QSplitter::handle {{
        background-color: {accent_soft};
        width: 2px;
    }}

    /* Floating Neon Glass Overlays */
    #TopGlassPill, #RightSideAppPopover, #SpotlightUrlBar, #WorkspaceToast, #SidePane,
    #ShieldBlockedToast, #WebMemoryDrawer, #AIPopover, #CapturePopover, #CommandPalette,
    #LeftTabRail, #TabPreviewCard, #PermissionBanner, #FindInPageBar,
    #DownloadsDrawer, #BottomAutoScrollRail, #SelectionQuickPill,
    #PopupDialog, #DevToolsWindow {{
        background-color: {BG_GLASS};
        border: 1px solid {accent_mid};
        border-radius: 14px;
        color: {TEXT_PRIMARY};
    }}

    #SpotlightUrlBar, #WebMemoryDrawer, #AIPopover, #CapturePopover, #CommandPalette,
    #TabPreviewCard, #PermissionBanner, #FindInPageBar, #DownloadsDrawer, #SelectionQuickPill {{
        background-color: {BG_GLASS_STRONG};
        border: 1px solid {accent_glow};
        border-radius: 16px;
    }}

    #SelectionQuickPill {{
        border-radius: 12px;
    }}

    QLabel#AISelectionQuote {{
        background-color: rgba(11, 14, 23, 180);
        border-left: 2px solid {accent_glow};
        border-radius: 6px;
        color: {TEXT_SECONDARY};
        font-size: 12px;
        font-style: italic;
        padding: 5px 8px;
    }}

    #ShieldBlockedToast {{
        background-color: {BG_GLASS_STRONG};
        border: 1px solid {amber_glow};
        border-radius: 12px;
    }}

    #EdgeGlowNubTop, #EdgeGlowNubRight, #EdgeGlowNubLeft, #EdgeGlowNubBottom {{
        background-color: {accent_glow};
        border-radius: 3px;
    }}

    #TopWindowDragBar {{
        background: transparent;
        border: none;
    }}

    #DownloadRow {{
        background-color: {BG_CARD};
        border: 1px solid rgba(255, 255, 255, 22);
        border-radius: 10px;
    }}
    QProgressBar#DownloadProgress {{
        background-color: rgba(255, 255, 255, 16);
        border: none;
        border-radius: 3px;
    }}
    QProgressBar#DownloadProgress::chunk {{
        background-color: {accent_glow};
        border-radius: 3px;
    }}
    QPushButton#DownloadsBtn[downloading="true"] {{
        background-color: {accent_soft};
        border-color: {accent_glow};
    }}
    #BottomAutoScrollRail[cooling="true"] {{
        border-color: {accent_soft};
        background-color: rgba(15, 20, 34, 130);
    }}
    #AutoScrollGlowBar {{
        background-color: {accent_glow};
        border-radius: 2px;
    }}

    /* Left Tab Rail & Preview Card */
    #LeftTabRail[dragTarget="true"] {{
        border: 2px solid {accent_glow};
        background-color: {BG_GLASS_STRONG};
    }}
    #LeftTabDropIndicator {{
        background-color: {accent_glow};
        border-radius: 1px;
    }}
    QPushButton#TabTile {{
        background-color: {BG_CARD};
        border: 1px solid rgba(255, 255, 255, 24);
        border-radius: 10px;
        color: {TEXT_PRIMARY};
        font-size: 15px;
        font-weight: 700;
        padding: 0px;
    }}
    QPushButton#TabTile:hover {{
        background-color: {accent_soft};
        border-color: {accent_glow};
    }}
    QPushButton#TabTile[active="true"] {{
        background-color: {accent_soft};
        border: 2px solid {accent_glow};
    }}
    QLabel#TabTileAudioBadge {{
        background-color: rgba(11, 14, 23, 225);
        border: 1px solid {accent_mid};
        border-radius: 8px;
        font-size: 9px;
        padding: 0px;
    }}

    /* Right Sidebar Rail buttons */
    QPushButton#SideAppRailBtn {{
        background-color: {BG_CARD};
        border: 1px solid rgba(255, 255, 255, 24);
        border-radius: 9px;
        color: {TEXT_PRIMARY};
        font-size: 15px;
        padding: 0px;
    }}
    QPushButton#SideAppRailBtn:hover {{
        background-color: {accent_soft};
        border-color: {accent_glow};
    }}
    QPushButton#SideAppRailBtn[active="true"] {{
        background-color: {accent_soft};
        border: 2px solid {accent_glow};
    }}

    #TabPreviewThumb {{
        background-color: {BG_OBSIDIAN};
        border: 1px solid rgba(255, 255, 255, 24);
        border-radius: 8px;
        color: {TEXT_SECONDARY};
        font-size: 12px;
    }}
    #TabPreviewThumb[placeholder="true"] {{
        background-color: {BG_CARD};
        border: 1px dashed {accent_mid};
    }}

    #TabCardThumb {{
        background-color: {BG_OBSIDIAN};
        border: 1px solid rgba(255, 255, 255, 22);
        border-radius: 4px;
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
    QPushButton.EmojiIconBtn:disabled {{
        color: rgba(152, 165, 195, 110);
        background-color: rgba(255, 255, 255, 4);
        border-color: rgba(255, 255, 255, 12);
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
    QPushButton#AdBlockBtn[enabled="true"] {{
        border-color: {emerald_glow};
    }}
    QPushButton#AdBlockBtn[bypassed="true"] {{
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

    QSlider#TopOpacitySlider {{
        background: transparent;
    }}
    QSlider#TopOpacitySlider::groove:horizontal {{
        height: 4px;
        border-radius: 2px;
        background: rgba(255, 255, 255, 28);
    }}
    QSlider#TopOpacitySlider::sub-page:horizontal {{
        height: 4px;
        border-radius: 2px;
        background: {accent_glow};
    }}
    QSlider#TopOpacitySlider::handle:horizontal {{
        width: 12px;
        height: 12px;
        margin: -4px 0;
        border-radius: 6px;
        background: {TEXT_PRIMARY};
        border: 2px solid {accent_glow};
    }}
    QSlider#TopOpacitySlider::handle:horizontal:hover {{
        background: {accent_hex};
    }}

    QLineEdit#SpotlightInput, QLineEdit#OverviewFilterInput, QLineEdit#MemorySearchInput,
    QLineEdit#PaletteSearchInput, QLineEdit#FindBarInput, QLineEdit#OllamaEndpointInput {{
        background-color: rgba(11, 14, 23, 210);
        border: 1px solid {accent_mid};
        border-radius: 10px;
        color: {TEXT_PRIMARY};
        padding: 8px 12px;
        font-size: 14px;
        selection-background-color: {accent_mid};
    }}
    QLineEdit#SpotlightInput:focus, QLineEdit#OverviewFilterInput:focus, QLineEdit#MemorySearchInput:focus,
    QLineEdit#PaletteSearchInput:focus, QLineEdit#FindBarInput:focus, QLineEdit#OllamaEndpointInput:focus {{
        border: 1px solid {accent_glow};
    }}

    /* Spotlight Pinned Favorites Strip */
    #SpotlightFavoritesStrip, #SpotlightFavoritesHost {{
        background: transparent;
        border: none;
    }}
    #SpotlightFavDivider {{
        background-color: rgba(255, 255, 255, 36);
        border: none;
    }}
    QPushButton#SpotlightFavTile {{
        background-color: {BG_CARD};
        border: 1px solid rgba(255, 255, 255, 24);
        border-radius: 10px;
        color: {TEXT_PRIMARY};
        font-size: 14px;
        padding: 0px;
    }}
    QPushButton#SpotlightFavTile:hover {{
        background-color: {accent_soft};
        border-color: {accent_glow};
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

    QMenu {{
        background-color: {BG_GLASS_STRONG};
        color: {TEXT_PRIMARY};
        border: 1px solid {accent_glow};
        border-radius: 10px;
        padding: 5px;
        font-size: 12px;
    }}
    QMenu::item {{
        padding: 6px 14px;
        border-radius: 6px;
    }}
    QMenu::item:selected {{
        background-color: {accent_soft};
        color: {TEXT_PRIMARY};
    }}
    QMenu::separator {{
        height: 1px;
        background-color: rgba(255, 255, 255, 26);
        margin: 4px 8px;
    }}
    """
