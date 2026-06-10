from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal, Slot

from mv_editor.gui.last_dir import get_last_dir, save_last_dir
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from mv_editor.lyrics.parser import lines_to_lrc, parse_lrc, parse_srt, parse_text
from mv_editor.model.lyrics import LyricLine

_C_NORMAL     = QColor(200, 200, 200)
_C_CURRENT    = QColor(255, 230, 80)
_C_CURRENT_BG = QColor(255, 200, 0, 55)


class _ManualInputDialog(QDialog):
    """Text editor dialog for manual lyric entry."""

    def __init__(self, existing: list[LyricLine], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("歌詞を手動入力")
        self.setMinimumSize(460, 340)
        self.resize(520, 400)

        hint = QLabel(
            "1行ずつ歌詞を入力してください。\n"
            "タイムスタンプは行頭に <b>[mm:ss]</b> または <b>[mm:ss.xx]</b> 形式で付けられます。\n"
            "タイムスタンプなしで入力した行はリストには表示されますが、再生位置との同期は行われません。"
        )
        hint.setWordWrap(True)
        hint.setTextFormat(Qt.TextFormat.RichText)
        hint.setStyleSheet("color: #aaa; font-size: 11px;")

        self._editor = QPlainTextEdit()
        self._editor.setPlaceholderText(
            "[00:10.00] 最初の行\n[00:30.00] 二行目\n[01:00.00] サビ"
        )
        font = QFont("Courier New", 12)
        font.setStyleHint(QFont.StyleHint.Monospace)
        self._editor.setFont(font)

        if existing:
            self._editor.setPlainText(lines_to_lrc(existing))

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("適用")
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText("キャンセル")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self._editor, stretch=1)
        layout.addWidget(btns)

    def text(self) -> str:
        return self._editor.toPlainText()


class LyricsPanel(QGroupBox):
    """Panel for loading and displaying time-synced lyrics."""

    lyrics_loaded = Signal(list)   # list[LyricLine]
    stem_loaded   = Signal(str)    # vocal stem file path

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("歌詞", parent)
        self._lines: list[LyricLine] = []
        self._current_idx: int = -1
        self._stem_path: str = ""
        self._aligner = None   # LyricsAligner | None
        self._build_ui()

    # ── Public API ────────────────────────────────────────────────────

    @Slot(int)
    def update_position(self, ms: int) -> None:
        """Highlight the lyric line active at *ms* milliseconds."""
        if not self._lines:
            return

        new_idx = -1
        for i, line in enumerate(self._lines):
            if line.timed and line.start_ms <= ms:
                new_idx = i

        if new_idx == self._current_idx:
            return

        # Restore previous item
        if self._current_idx >= 0:
            prev = self._list.item(self._current_idx)
            if prev:
                prev.setForeground(_C_NORMAL)
                prev.setBackground(Qt.GlobalColor.transparent)

        # Highlight new item
        if new_idx >= 0:
            cur = self._list.item(new_idx)
            if cur:
                cur.setForeground(_C_CURRENT)
                cur.setBackground(_C_CURRENT_BG)
                self._list.scrollToItem(cur, QAbstractItemView.ScrollHint.PositionAtCenter)

        self._current_idx = new_idx

    # ── UI construction ───────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 16, 12, 10)
        root.setSpacing(6)

        # Row 1: lyrics file controls
        ctrl = QHBoxLayout()
        ctrl.setSpacing(6)

        self._browse_btn = QPushButton("ファイル読み込み…")
        self._browse_btn.setFixedWidth(128)

        self._manual_btn = QPushButton("手動入力…")
        self._manual_btn.setFixedWidth(88)

        self._clear_btn = QPushButton("クリア")
        self._clear_btn.setFixedWidth(60)
        self._clear_btn.setEnabled(False)

        self._src_label = QLabel()
        self._src_label.setStyleSheet("color: #888; font-size: 11px;")

        ctrl.addWidget(self._browse_btn)
        ctrl.addWidget(self._manual_btn)
        ctrl.addWidget(self._clear_btn)
        ctrl.addSpacing(6)
        ctrl.addWidget(self._src_label, stretch=1)
        root.addLayout(ctrl)

        # Row 2: vocal stem + analyze
        stem_row = QHBoxLayout()
        stem_row.setSpacing(6)

        self._stem_btn = QPushButton("ボーカルステム…")
        self._stem_btn.setFixedWidth(128)
        self._stem_btn.setToolTip("ボーカルステムファイルを選択 (mp3 / wav)")

        self._stem_label = QLabel("未選択")
        self._stem_label.setStyleSheet("color: #777; font-size: 11px;")

        self._analyze_btn = QPushButton("解析")
        self._analyze_btn.setFixedWidth(60)
        self._analyze_btn.setEnabled(False)
        self._analyze_btn.setToolTip(
            "ボーカルステムを解析して歌詞のタイムスタンプを自動生成します"
        )

        stem_row.addWidget(self._stem_btn)
        stem_row.addWidget(self._stem_label, stretch=1)
        stem_row.addWidget(self._analyze_btn)
        root.addLayout(stem_row)

        # Lyrics list
        self._list = QListWidget()
        self._list.setAlternatingRowColors(True)
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        mono = QFont("Courier New", 11)
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self._list.setFont(mono)
        root.addWidget(self._list)

        # Connections
        self._browse_btn.clicked.connect(self._on_browse)
        self._manual_btn.clicked.connect(self._on_manual)
        self._clear_btn.clicked.connect(self._on_clear)
        self._stem_btn.clicked.connect(self._on_stem_browse)
        self._analyze_btn.clicked.connect(self._on_analyze)

    # ── List population ───────────────────────────────────────────────

    def _populate(self) -> None:
        self._list.clear()
        self._current_idx = -1
        for line in self._lines:
            ts = f"[{line.timestamp_str()}]" if line.timed else "[--:--]"
            item = QListWidgetItem(f"{ts}  {line.text}")
            item.setForeground(_C_NORMAL)
            self._list.addItem(item)

    def _apply(self, lines: list[LyricLine], source_label: str) -> None:
        self._lines = lines
        self._populate()
        self._src_label.setText(source_label)
        self._clear_btn.setEnabled(bool(lines))
        self._update_analyze_btn()
        self.lyrics_loaded.emit(lines)

    def _update_analyze_btn(self) -> None:
        self._analyze_btn.setEnabled(
            bool(self._stem_path) and bool(self._lines) and self._aligner is None
        )

    # ── Slots — lyrics ────────────────────────────────────────────────

    @Slot()
    def _on_browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "歌詞ファイルを開く",
            get_last_dir("lyrics"),
            "歌詞ファイル (*.lrc *.srt);;すべてのファイル (*)",
        )
        if not path:
            return
        save_last_dir("lyrics", path)
        try:
            raw = Path(path).read_text(encoding="utf-8", errors="replace")
            suffix = Path(path).suffix.lower()
            lines = parse_lrc(raw) if suffix != ".srt" else parse_srt(raw)
            self._apply(lines, Path(path).name)
        except Exception as exc:
            QMessageBox.warning(self, "読み込みエラー", str(exc))

    @Slot()
    def _on_manual(self) -> None:
        dlg = _ManualInputDialog(self._lines, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            lines = parse_text(dlg.text())
            self._apply(lines, "手動入力")

    @Slot()
    def _on_clear(self) -> None:
        self._apply([], "")

    # ── Slots — vocal stem ────────────────────────────────────────────

    @Slot()
    def _on_stem_browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "ボーカルステムを開く",
            get_last_dir("audio"),
            "音声ファイル (*.mp3 *.wav *.aac *.flac);;すべてのファイル (*)",
        )
        if not path:
            return
        save_last_dir("audio", path)
        self._stem_path = path
        self._stem_label.setText(Path(path).name)
        self._stem_label.setStyleSheet("color: #aaa; font-size: 11px;")
        self._update_analyze_btn()
        self.stem_loaded.emit(path)

    # ── Slots — analysis ──────────────────────────────────────────────

    @Slot()
    def _on_analyze(self) -> None:
        if not self._stem_path or not self._lines:
            return
        from mv_editor.audio.aligner import LyricsAligner
        self._analyze_btn.setEnabled(False)
        self._analyze_btn.setText("解析中…")
        self._aligner = LyricsAligner(self._stem_path, list(self._lines), parent=self)
        self._aligner.progress.connect(self._on_analyze_progress)
        self._aligner.aligned.connect(self._on_analyze_done)
        self._aligner.failed.connect(self._on_analyze_failed)
        self._aligner.start()

    @Slot(str)
    def _on_analyze_progress(self, msg: str) -> None:
        short = msg[:10] + "…" if len(msg) > 10 else msg
        self._analyze_btn.setText(short)

    @Slot(list)
    def _on_analyze_done(self, lines: list) -> None:
        source = Path(self._stem_path).name + " [解析済]"
        self._apply(lines, source)
        self._analyze_btn.setText("解析")
        self._aligner = None
        self._update_analyze_btn()

    @Slot(str)
    def _on_analyze_failed(self, msg: str) -> None:
        QMessageBox.warning(self, "解析エラー", msg)
        self._analyze_btn.setText("解析")
        self._aligner = None
        self._update_analyze_btn()
