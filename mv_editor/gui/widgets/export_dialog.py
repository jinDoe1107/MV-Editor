from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from mv_editor.gui.last_dir import get_last_dir, save_last_dir
from mv_editor.model.clip import ClipItem
from mv_editor.video.exporter import ExportWorker

_FPS_MAP = {0: 30, 1: 60, 2: 24}


class ExportDialog(QDialog):
    def __init__(
        self,
        audio_path: str,
        clips: list[ClipItem],
        audio_duration_ms: int,
        output_width: int = 1920,
        output_height: int = 1080,
        audio_analysis=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("動画を書き出す")
        self.setMinimumWidth(500)
        self._audio_path        = audio_path
        self._clips             = clips
        self._audio_duration_ms = audio_duration_ms
        self._output_width      = output_width
        self._output_height     = output_height
        self._audio_analysis    = audio_analysis
        self._worker: ExportWorker | None = None
        self._build_ui()

    # ── UI ─────────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.setContentsMargins(16, 16, 16, 16)

        # Output path row
        path_group = QGroupBox("出力先")
        path_lay   = QHBoxLayout(path_group)
        self._out_edit = QLineEdit()
        self._out_edit.setPlaceholderText("出力ファイルパスを指定 (.mp4)")
        browse_btn = QPushButton("参照…")
        browse_btn.setFixedWidth(72)
        browse_btn.clicked.connect(self._on_browse)
        path_lay.addWidget(self._out_edit)
        path_lay.addWidget(browse_btn)
        root.addWidget(path_group)

        # Settings
        settings_group = QGroupBox("書き出し設定")
        settings_lay   = QVBoxLayout(settings_group)

        # Output size (from project settings — read-only info)
        size_row = QHBoxLayout()
        size_row.addWidget(QLabel("出力サイズ"))
        self._size_label = QLabel(f"{self._output_width} × {self._output_height} px")
        self._size_label.setStyleSheet("color:#aaa;")
        size_row.addWidget(self._size_label)
        size_row.addStretch()
        settings_lay.addLayout(size_row)

        fps_row = QHBoxLayout()
        fps_row.addWidget(QLabel("フレームレート"))
        self._fps_combo = QComboBox()
        self._fps_combo.addItems(["30 fps", "60 fps", "24 fps"])
        fps_row.addWidget(self._fps_combo)
        fps_row.addStretch()
        settings_lay.addLayout(fps_row)

        root.addWidget(settings_group)

        # Progress
        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.setVisible(False)
        root.addWidget(self._progress)

        self._status_label = QLabel("")
        self._status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._status_label.setStyleSheet("color:#888;font-size:11px;")
        root.addWidget(self._status_label)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self._export_btn = QPushButton("書き出し開始")
        self._export_btn.setDefault(True)
        self._export_btn.setFixedWidth(120)
        self._export_btn.clicked.connect(self._on_export)
        self._close_btn = QPushButton("閉じる")
        self._close_btn.setFixedWidth(88)
        self._close_btn.clicked.connect(self._on_close)
        btn_row.addWidget(self._export_btn)
        btn_row.addWidget(self._close_btn)
        root.addLayout(btn_row)

    # ── Slots ──────────────────────────────────────────────────────────

    @Slot()
    def _on_browse(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "書き出し先を選択",
            get_last_dir("export"),
            "動画ファイル (*.mp4)",
        )
        if path:
            if not path.lower().endswith(".mp4"):
                path += ".mp4"
            save_last_dir("export", path)
            self._out_edit.setText(path)

    @Slot()
    def _on_export(self) -> None:
        out_path = self._out_edit.text().strip()
        if not out_path:
            self._set_status("出力先ファイルを指定してください", error=True)
            return
        if not self._clips:
            self._set_status("タイムラインにクリップがありません", error=True)
            return

        fps = _FPS_MAP[self._fps_combo.currentIndex()]

        self._export_btn.setEnabled(False)
        self._progress.setVisible(True)
        self._progress.setValue(0)
        self._set_status("書き出し中…")

        self._worker = ExportWorker(
            self._audio_path, self._clips, out_path,
            width=self._output_width,
            height=self._output_height,
            fps=fps,
            audio_duration_ms=self._audio_duration_ms,
            audio_analysis=self._audio_analysis,
            parent=self,
        )
        self._worker.progress.connect(self._progress.setValue)
        self._worker.finished.connect(self._on_finished)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    @Slot()
    def _on_close(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait()
        self.reject()

    @Slot(str)
    def _on_finished(self, path: str) -> None:
        self.accept()
        msg = QMessageBox(self.parent())
        msg.setWindowTitle("書き出し完了")
        msg.setIcon(QMessageBox.Icon.Information)
        msg.setText("動画の書き出しが完了しました。")
        msg.setInformativeText(path)
        msg.setStandardButtons(QMessageBox.StandardButton.Ok)
        msg.exec()

    @Slot(str)
    def _on_error(self, msg: str) -> None:
        self._export_btn.setEnabled(True)
        self._set_status(msg, error=True)

    # ── Helpers ────────────────────────────────────────────────────────

    def _set_status(self, msg: str, error: bool = False) -> None:
        color = "#f88" if error else "#888"
        self._status_label.setStyleSheet(f"color:{color};font-size:11px;")
        self._status_label.setText(msg)

    def closeEvent(self, event) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait()
        super().closeEvent(event)
