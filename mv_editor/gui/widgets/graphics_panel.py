from __future__ import annotations

from PySide6.QtCore import QMimeData, Qt
from PySide6.QtGui import QColor, QDrag, QFont, QPainter, QPixmap
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

MIME_GRAPHIC = "application/x-mv-graphic"

_ITEMS = [
    ("text",       "T", "テキスト",             QColor(40, 180, 180)),
    ("visualizer", "♪", "オーディオビジュアライザ", QColor(40, 80, 200)),
]


class GraphicsPanel(QGroupBox):
    """Palette of insertable graphic elements (text, shapes, …)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("グラフィック", parent)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 14, 8, 8)
        root.setSpacing(6)

        hint = QLabel("タイムラインへドラッグして配置")
        hint.setStyleSheet("color:#777;font-size:10px;")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self._list = QListWidget()
        self._list.setDragEnabled(True)
        self._list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._list.setStyleSheet(
            "QListWidget{background:#1a1a1a;border:1px solid #333;}"
            "QListWidget::item{padding:6px 8px;color:#ccc;font-size:12px;}"
            "QListWidget::item:selected{background:#2a4060;}"
            "QListWidget::item:hover{background:#222;}"
        )

        for gtype, symbol, label, color in _ITEMS:
            icon_px = self._make_icon(symbol, color)
            item = QListWidgetItem(label)
            from PySide6.QtGui import QIcon
            item.setIcon(QIcon(icon_px))
            item.setData(Qt.ItemDataRole.UserRole, gtype)
            self._list.addItem(item)

        self._list.startDrag = self._start_drag
        root.addWidget(self._list)
        root.addStretch()

    # ── Drag ──────────────────────────────────────────────────────────

    def _start_drag(self, _supported_actions) -> None:
        item = self._list.currentItem()
        if item is None:
            return
        gtype = item.data(Qt.ItemDataRole.UserRole)

        mime = QMimeData()
        mime.setData(MIME_GRAPHIC, gtype.encode())

        preview = QPixmap(120, 28)
        preview.fill(QColor(40, 140, 180, 200))
        p = QPainter(preview)
        p.setPen(QColor(255, 255, 255))
        f = QFont()
        f.setPixelSize(13)
        p.setFont(f)
        p.drawText(preview.rect(), Qt.AlignmentFlag.AlignCenter, item.text())
        p.end()

        drag = QDrag(self._list)
        drag.setMimeData(mime)
        drag.setPixmap(preview)
        drag.setHotSpot(preview.rect().center())
        drag.exec(Qt.DropAction.CopyAction)

    # ── Helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _make_icon(symbol: str, color: QColor) -> QPixmap:
        px = QPixmap(24, 24)
        px.fill(QColor(0, 0, 0, 0))
        p = QPainter(px)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(color)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(0, 0, 24, 24, 4, 4)
        p.setPen(QColor(255, 255, 255))
        f = QFont()
        f.setPixelSize(13)
        f.setBold(True)
        p.setFont(f)
        p.drawText(px.rect(), Qt.AlignmentFlag.AlignCenter, symbol)
        p.end()
        return px
