"""Direct-child Neon Glass Middle-Down Proximity Auto-Scroll Hover Rail (click-through)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget


class BottomAutoScrollRail(QFrame):
    """Non-reflowing bottom-center proximity auto-scroll indicator (never steals focus)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("BottomAutoScrollRail")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setProperty("cooling", False)
        self.setFixedHeight(52)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 6, 14, 4)
        root.setSpacing(4)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        self.chevron_label = QLabel("⌄", self)
        self.chevron_label.setProperty("class", "SectionTitle")
        self.chevron_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.speed_label = QLabel("Scroll", self)
        self.speed_label.setProperty("class", "MutedLabel")
        self.speed_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        row.addStretch(1)
        row.addWidget(self.chevron_label)
        row.addWidget(self.speed_label)
        row.addStretch(1)
        root.addLayout(row)

        self.glow_bar = QFrame(self)
        self.glow_bar.setObjectName("AutoScrollGlowBar")
        self.glow_bar.setFixedHeight(3)
        self.glow_bar.setFixedWidth(24)
        root.addWidget(self.glow_bar, alignment=Qt.AlignmentFlag.AlignHCenter)

    def update_visual(
        self,
        proximity: float,
        speed_px_s: float,
        *,
        cooling_down: bool = False,
    ) -> None:
        """Scale chevrons, speed label, and glow bar smoothly from proximity in [0, 1]."""
        p = max(0.0, min(1.0, float(proximity)))
        if cooling_down:
            self.chevron_label.setText("·")
            self.speed_label.setText("Stopped")
        elif speed_px_s <= 0.0:
            self.chevron_label.setText("·")
            self.speed_label.setText("Move down to scroll")
        else:
            if p >= 0.72:
                self.chevron_label.setText("⌄⌄⌄")
            elif p >= 0.35:
                self.chevron_label.setText("⌄⌄")
            else:
                self.chevron_label.setText("⌄")
            self.speed_label.setText(f"{int(round(speed_px_s))} px/s")

        bar_max = max(40, self.width() - 32)
        bar_w = int(round(max(24.0, bar_max * p))) if not cooling_down else 24
        self.glow_bar.setFixedWidth(bar_w)

        if bool(self.property("cooling")) != cooling_down:
            self.setProperty("cooling", cooling_down)
            style = self.style()
            if style is not None:
                style.unpolish(self)
                style.polish(self)
