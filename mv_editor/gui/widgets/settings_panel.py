from __future__ import annotations

from PySide6.QtCore import Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from mv_editor.gui.last_dir import get_last_dir, save_last_dir

_PRESETS: list[tuple[str, int, int]] = [
    ("YouTube 横長",             1920, 1080),
    ("YouTube ショート",         1080, 1920),
    ("Instagram リール",         1080, 1920),
    ("Instagram ポートレート",   1080, 1350),
    ("Instagram スクエア",       1080, 1080),
    ("カスタム",                    0,    0),
]

_DEFAULT_W = 1920
_DEFAULT_H = 1080


class SettingsPanel(QGroupBox):
    """Project settings: output video size and project file I/O."""

    size_changed          = Signal(int, int)   # width, height
    project_save_requested = Signal(str)        # file path chosen by user
    project_load_requested = Signal(str)        # file path chosen by user
    export_requested       = Signal()           # user clicked export button

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("設定", parent)
        self._building = False
        self._build_ui()
        # Apply default preset without emitting (main window initialises preview)
        self._apply_preset(0, emit=False)

    # ── UI ─────────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 16, 10, 10)
        root.setSpacing(10)

        root.addWidget(_hdr("プロジェクト"))

        proj_row = QHBoxLayout()
        proj_row.setSpacing(6)
        self._save_btn = QPushButton("保存…")
        self._load_btn = QPushButton("開く…")
        self._save_btn.setFixedHeight(26)
        self._load_btn.setFixedHeight(26)
        self._save_btn.clicked.connect(self._on_save_clicked)
        self._load_btn.clicked.connect(self._on_load_clicked)
        proj_row.addWidget(self._save_btn)
        proj_row.addWidget(self._load_btn)
        proj_row.addStretch()
        root.addLayout(proj_row)

        root.addSpacing(8)
        root.addWidget(_hdr("出力サイズ"))

        # Preset selector
        self._preset_combo = QComboBox()
        for name, w, h in _PRESETS:
            label = f"{name}  ({w} × {h})" if w else name
            self._preset_combo.addItem(label)
        self._preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        root.addWidget(self._preset_combo)

        # Width / Height row
        wh_row = QHBoxLayout()
        wh_row.setSpacing(6)

        wh_row.addWidget(_lbl("幅"))
        self._w_spin = QSpinBox()
        self._w_spin.setRange(1, 7680)
        self._w_spin.setSuffix(" px")
        self._w_spin.setFixedWidth(90)
        wh_row.addWidget(self._w_spin)

        wh_row.addWidget(_lbl("高さ"))
        self._h_spin = QSpinBox()
        self._h_spin.setRange(1, 4320)
        self._h_spin.setSuffix(" px")
        self._h_spin.setFixedWidth(90)
        wh_row.addWidget(self._h_spin)
        wh_row.addStretch()

        root.addLayout(wh_row)

        # Current size info
        self._info = QLabel()
        self._info.setStyleSheet("color:#666;font-size:10px;")
        root.addWidget(self._info)

        root.addStretch()

        root.addSpacing(8)
        root.addWidget(_hdr("書き出し"))

        self._export_btn = QPushButton("動画を書き出す…")
        self._export_btn.setFixedHeight(30)
        self._export_btn.setEnabled(False)
        self._export_btn.clicked.connect(self.export_requested)
        root.addWidget(self._export_btn)

        self._w_spin.valueChanged.connect(self._on_custom_changed)
        self._h_spin.valueChanged.connect(self._on_custom_changed)

    # ── Public API ──────────────────────────────────────────────────────

    def set_export_enabled(self, enabled: bool) -> None:
        self._export_btn.setEnabled(enabled)

    def current_size(self) -> tuple[int, int]:
        return self._w_spin.value(), self._h_spin.value()

    def set_output_size(self, width: int, height: int) -> None:
        """Apply output size from project data without emitting size_changed."""
        # Try to match a preset
        for i, (_name, pw, ph) in enumerate(_PRESETS):
            if pw == width and ph == height:
                self._building = True
                self._preset_combo.setCurrentIndex(i)
                self._building = False
                self._apply_preset(i, emit=False)
                return
        # カスタム
        self._building = True
        self._preset_combo.setCurrentIndex(len(_PRESETS) - 1)
        self._w_spin.setValue(width)
        self._h_spin.setValue(height)
        self._w_spin.setEnabled(True)
        self._h_spin.setEnabled(True)
        self._building = False
        self._update_info(width, height)

    # ── Slots ───────────────────────────────────────────────────────────

    @Slot()
    def _on_save_clicked(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "プロジェクトを保存",
            get_last_dir("project"),
            "MV Editor プロジェクト (*.mvp);;すべてのファイル (*)",
        )
        if path:
            if not path.endswith(".mvp"):
                path += ".mvp"
            save_last_dir("project", path)
            self.project_save_requested.emit(path)

    @Slot()
    def _on_load_clicked(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "プロジェクトを開く",
            get_last_dir("project"),
            "MV Editor プロジェクト (*.mvp);;すべてのファイル (*)",
        )
        if path:
            save_last_dir("project", path)
            self.project_load_requested.emit(path)

    @Slot(int)
    def _on_preset_changed(self, idx: int) -> None:
        self._apply_preset(idx)

    @Slot()
    def _on_custom_changed(self) -> None:
        if self._building:
            return
        # Only emit when カスタム is selected
        if _PRESETS[self._preset_combo.currentIndex()][1] == 0:
            w, h = self._w_spin.value(), self._h_spin.value()
            self._update_info(w, h)
            self.size_changed.emit(w, h)

    # ── Internal ────────────────────────────────────────────────────────

    def _apply_preset(self, idx: int, emit: bool = True) -> None:
        self._building = True
        _name, pw, ph = _PRESETS[idx]
        is_custom = (pw == 0)
        self._w_spin.setEnabled(is_custom)
        self._h_spin.setEnabled(is_custom)
        if not is_custom:
            self._w_spin.setValue(pw)
            self._h_spin.setValue(ph)
        self._building = False
        w, h = self._w_spin.value(), self._h_spin.value()
        self._update_info(w, h)
        if not is_custom and emit:
            self.size_changed.emit(w, h)

    def _update_info(self, w: int, h: int) -> None:
        from math import gcd
        g = gcd(w, h)
        ar_w, ar_h = w // g, h // g
        self._info.setText(f"{w} × {h} px  ({ar_w}:{ar_h})")


# ── Helpers ────────────────────────────────────────────────────────────

def _hdr(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet("color:#88aaff;font-size:10px;font-weight:bold;")
    return lbl


def _lbl(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet("color:#aaa;font-size:11px;")
    return lbl
