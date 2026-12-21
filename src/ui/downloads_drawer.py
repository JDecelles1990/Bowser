"""Direct-child floating Dark Neon Glass Downloads Drawer (Ctrl+J, zero reflow)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.core.models import DownloadRecord
from src.services.downloads_service import format_bytes, format_speed
from src.ui.overlays import _make_emoji_btn

_STATE_LABELS = {
    "requested": "Starting",
    "in_progress": "Downloading",
    "paused": "Paused",
    "completed": "Completed",
    "cancelled": "Cancelled",
    "interrupted": "Failed",
}


class DownloadsDrawer(QFrame):
    """Floating Dark Neon Glass drawer listing active and recent downloads."""

    pause_requested = Signal(int)
    resume_requested = Signal(int)
    cancel_requested = Signal(int)
    open_requested = Signal(str)
    reveal_requested = Signal(str)
    copy_url_requested = Signal(str)
    remove_requested = Signal(int)
    clear_completed_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("DownloadsDrawer")
        self.setFixedWidth(520)
        self.setMaximumHeight(460)
        self._row_count: int = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(6)
        title = QLabel("📥 Downloads", self)
        title.setProperty("class", "SectionTitle")

        self.clear_btn = _make_emoji_btn(
            "🧹",
            "Clear completed downloads",
            self,
            object_name="DownloadsClearBtn",
        )
        self.clear_btn.clicked.connect(self.clear_completed_requested)

        self.close_btn = _make_emoji_btn(
            "×",
            "Close Downloads drawer (Esc)",
            self,
            object_name="DownloadsCloseBtn",
        )
        self.close_btn.clicked.connect(self.hide)

        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.clear_btn)
        header.addWidget(self.close_btn)
        root.addLayout(header)

        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._list_host = QWidget(self._scroll)
        self._list_layout = QVBoxLayout(self._list_host)
        self._list_layout.setContentsMargins(0, 0, 4, 0)
        self._list_layout.setSpacing(8)
        self._list_layout.addStretch(1)
        self._scroll.setWidget(self._list_host)
        root.addWidget(self._scroll, stretch=1)

        self.set_downloads([])

    @property
    def row_count(self) -> int:
        return self._row_count

    def _clear_rows(self) -> None:
        while self._list_layout.count():
            item = self._list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def set_downloads(self, records: list[DownloadRecord]) -> None:
        """Render active and recent download items."""
        self._clear_rows()
        self._row_count = len(records)

        if not records:
            empty = QLabel("No downloads yet — press Ctrl+J anytime to check here.", self._list_host)
            empty.setProperty("class", "MutedLabel")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setContentsMargins(0, 20, 0, 20)
            self._list_layout.addWidget(empty)
            self._list_layout.addStretch(1)
            self.resize(self.width(), 160)
            return

        for rec in records:
            self._list_layout.addWidget(self._build_row(rec))
        self._list_layout.addStretch(1)
        desired_h = min(460, max(180, len(records) * 86 + 76))
        self.resize(self.width(), desired_h)

    def _build_row(self, rec: DownloadRecord) -> QFrame:
        row = QFrame(self._list_host)
        row.setObjectName("DownloadRow")
        outer = QVBoxLayout(row)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(6)
        name_lbl = QLabel(rec.filename or "download", row)
        name_lbl.setProperty("class", "SectionTitle")
        name_lbl.setToolTip(rec.file_path)

        badge_text = _STATE_LABELS.get(rec.state, rec.state.title())
        if rec.is_ephemeral:
            badge_text = f"⚡ {badge_text}"
        state_lbl = QLabel(badge_text, row)
        state_lbl.setProperty("class", "MutedLabel")

        top.addWidget(name_lbl, stretch=1)
        top.addWidget(state_lbl)
        outer.addLayout(top)

        if rec.state in ("requested", "in_progress", "paused"):
            bar = QProgressBar(row)
            bar.setObjectName("DownloadProgress")
            bar.setTextVisible(False)
            bar.setFixedHeight(6)
            if rec.total_bytes > 0:
                bar.setRange(0, 100)
                pct = int(min(100, round((rec.received_bytes / rec.total_bytes) * 100)))
                bar.setValue(pct)
            else:
                bar.setRange(0, 0)
            outer.addWidget(bar)

        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        meta_parts: list[str] = []
        if rec.total_bytes > 0 and rec.state != "completed":
            meta_parts.append(f"{format_bytes(rec.received_bytes)} / {format_bytes(rec.total_bytes)}")
        elif rec.received_bytes > 0:
            meta_parts.append(format_bytes(rec.received_bytes))
        elif rec.total_bytes > 0:
            meta_parts.append(format_bytes(rec.total_bytes))
        speed_txt = format_speed(rec.speed_bytes_per_sec) if rec.state == "in_progress" else ""
        if speed_txt:
            meta_parts.append(speed_txt)
        meta_lbl = QLabel(" · ".join(meta_parts) if meta_parts else rec.url[:48], row)
        meta_lbl.setProperty("class", "MutedLabel")
        meta_lbl.setToolTip(rec.url)
        bottom.addWidget(meta_lbl, stretch=1)

        if rec.state == "in_progress":
            pause_btn = _make_emoji_btn("⏸️", "Pause download", row)
            pause_btn.clicked.connect(lambda _c=False, d=rec.id: self.pause_requested.emit(d))
            cancel_btn = _make_emoji_btn("✕", "Cancel download", row)
            cancel_btn.clicked.connect(lambda _c=False, d=rec.id: self.cancel_requested.emit(d))
            bottom.addWidget(pause_btn)
            bottom.addWidget(cancel_btn)
        elif rec.state == "paused":
            resume_btn = _make_emoji_btn("▶️", "Resume download", row)
            resume_btn.clicked.connect(lambda _c=False, d=rec.id: self.resume_requested.emit(d))
            cancel_btn = _make_emoji_btn("✕", "Cancel download", row)
            cancel_btn.clicked.connect(lambda _c=False, d=rec.id: self.cancel_requested.emit(d))
            bottom.addWidget(resume_btn)
            bottom.addWidget(cancel_btn)
        elif rec.state == "completed":
            open_btn = _make_emoji_btn("📄", "Open file", row)
            open_btn.clicked.connect(lambda _c=False, p=rec.file_path: self.open_requested.emit(p))
            reveal_btn = _make_emoji_btn("📂", "Show in folder", row)
            reveal_btn.clicked.connect(
                lambda _c=False, p=rec.file_path: self.reveal_requested.emit(p)
            )
            bottom.addWidget(open_btn)
            bottom.addWidget(reveal_btn)

        copy_btn = _make_emoji_btn("📋", "Copy download URL", row)
        copy_btn.clicked.connect(lambda _c=False, u=rec.url: self.copy_url_requested.emit(u))
        rem_btn = _make_emoji_btn("🗑️", "Remove from list", row)
        rem_btn.clicked.connect(lambda _c=False, d=rec.id: self.remove_requested.emit(d))
        bottom.addWidget(copy_btn)
        bottom.addWidget(rem_btn)

        outer.addLayout(bottom)
        return row
