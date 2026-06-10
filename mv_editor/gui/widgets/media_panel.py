from __future__ import annotations

import json
import subprocess
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QMimeData,
    QObject,
    QRunnable,
    Qt,
    QThreadPool,
    Signal,
    Slot,
)
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mv_editor.gui.last_dir import get_last_dir, save_last_dir

MIME_MEDIA = "application/x-mv-media-path"

_EXT_IMAGE = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"}
_EXT_VIDEO = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v"}
_EXT_ALL = _EXT_IMAGE | _EXT_VIDEO

# ── Column indices ────────────────────────────────────────────────────
_COL_TYPE    = 0
_COL_NAME    = 1
_COL_DUR     = 2
_COL_SIZE    = 3
_COL_RES     = 4
_COL_FPS     = 5
_COL_CODEC   = 6
_COL_BITRATE = 7

_HEADERS = ["種別", "ファイル名", "時間", "サイズ", "解像度", "fps", "コーデック", "ビットレート"]

_CODEC_NAMES: dict[str, str] = {
    "h264": "H.264", "hevc": "H.265", "prores": "ProRes",
    "vp9": "VP9", "av1": "AV1", "mpeg4": "MPEG-4",
    "mpeg2video": "MPEG-2", "mjpeg": "MJPEG",
}


# ── Formatters ────────────────────────────────────────────────────────

def _fmt_size(n: int) -> str:
    for unit, thr in (("GB", 1 << 30), ("MB", 1 << 20), ("KB", 1 << 10)):
        if n >= thr:
            return f"{n / thr:.1f} {unit}"
    return f"{n} B"


def _fmt_duration(ms: int) -> str:
    s = ms // 1000
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _fmt_fps(fps: float) -> str:
    return f"{fps:.0f}" if fps == int(fps) else f"{fps:.2f}"


def _fmt_bitrate(bps: int) -> str:
    if bps >= 1_000_000:
        return f"{bps / 1_000_000:.1f} Mbps"
    if bps >= 1_000:
        return f"{bps / 1_000:.0f} Kbps"
    return f"{bps} bps"


# ── Background metadata fetch ─────────────────────────────────────────

def _fetch_video_meta(path: str) -> dict:
    """Run ffprobe and return video metadata dict.  Called on worker thread."""
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json",
             "-show_format", "-show_streams", path],
            capture_output=True, text=True, timeout=8,
        )
        data = json.loads(result.stdout)
        fmt = data.get("format", {})

        duration_ms  = int(float(fmt.get("duration", 0)) * 1000)
        size_bytes   = int(fmt.get("size", 0)) or Path(path).stat().st_size
        bitrate_bps  = int(fmt.get("bit_rate", 0))

        video_stream = next(
            (s for s in data.get("streams", []) if s.get("codec_type") == "video"),
            None,
        )
        width = height = 0
        fps   = 0.0
        codec = ""
        if video_stream:
            width  = video_stream.get("width", 0)
            height = video_stream.get("height", 0)
            codec  = video_stream.get("codec_name", "")
            fps_str = (video_stream.get("avg_frame_rate")
                       or video_stream.get("r_frame_rate", "0/1"))
            try:
                num, den = fps_str.split("/")
                fps = int(num) / int(den) if int(den) else 0.0
            except (ValueError, ZeroDivisionError):
                fps = 0.0

        return {
            "duration_ms": duration_ms, "size_bytes": size_bytes,
            "bitrate_bps": bitrate_bps, "width": width, "height": height,
            "fps": fps, "codec": codec,
        }
    except Exception:
        try:
            return {"duration_ms": 0, "size_bytes": Path(path).stat().st_size}
        except Exception:
            return {}


class _MetaSignals(QObject):
    ready = Signal(str, dict)   # path, info dict


class _MetaWorker(QRunnable):
    def __init__(self, path: str, signals: _MetaSignals) -> None:
        super().__init__()
        self._path = path
        self._signals = signals
        self.setAutoDelete(True)

    def run(self) -> None:
        self._signals.ready.emit(self._path, _fetch_video_meta(self._path))


# ── Numeric-sort table item ───────────────────────────────────────────

class _NumericItem(QTableWidgetItem):
    """QTableWidgetItem that compares by UserRole numeric value for sorting."""
    def __lt__(self, other: QTableWidgetItem) -> bool:
        try:
            return float(self.data(Qt.ItemDataRole.UserRole) or 0) < \
                   float(other.data(Qt.ItemDataRole.UserRole) or 0)
        except (TypeError, ValueError):
            return super().__lt__(other)


# ── Draggable table ───────────────────────────────────────────────────

class _DraggableTable(QTableWidget):
    """QTableWidget that emits custom MIME data on drag for timeline D&D."""

    def startDrag(self, supported_actions: Qt.DropActions) -> None:
        row = self.currentRow()
        if row < 0:
            return
        item = self.item(row, _COL_TYPE)
        if item is None:
            return
        path: str = item.data(Qt.ItemDataRole.UserRole)
        if not path:
            return
        mime = QMimeData()
        mime.setData(MIME_MEDIA, path.encode("utf-8"))
        self._drag = QDrag(self)
        self._drag.setMimeData(mime)
        self._drag.exec(Qt.DropAction.CopyAction)
        self._drag = None


# ── Panel ─────────────────────────────────────────────────────────────

class MediaPanel(QGroupBox):
    assets_changed       = Signal(list)   # list[str] absolute paths
    asset_double_clicked = Signal(str)    # absolute path of double-clicked item

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("素材", parent)
        self._paths: list[str]     = []
        self._path_set: set[str]   = set()
        self._meta_cache: dict[str, dict] = {}
        self._meta_signals = _MetaSignals()
        self._meta_signals.ready.connect(self._on_meta_ready)
        self._thread_pool = QThreadPool.globalInstance()
        self._build_ui()
        self._connect_signals()

    # ------------------------------------------------------------------
    # Public
    # ------------------------------------------------------------------

    @property
    def paths(self) -> list[str]:
        return list(self._paths)

    def load_paths(self, paths: list[str]) -> None:
        """Programmatically add assets (called from project load)."""
        self._add_paths(paths)

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 16, 12, 12)
        root.setSpacing(8)

        # Button row
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self._add_folder_btn = QPushButton("フォルダを追加")
        self._add_files_btn  = QPushButton("ファイルを追加")
        self._clear_btn      = QPushButton("すべてクリア")
        self._clear_btn.setEnabled(False)
        btn_row.addWidget(self._add_folder_btn)
        btn_row.addWidget(self._add_files_btn)
        btn_row.addStretch()
        btn_row.addWidget(self._clear_btn)
        root.addLayout(btn_row)

        # Table
        self._table = _DraggableTable(0, len(_HEADERS))
        self._table.setHorizontalHeaderLabels(_HEADERS)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setDragEnabled(True)
        self._table.setAlternatingRowColors(True)
        self._table.setSortingEnabled(True)
        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(22)

        hh = self._table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(_COL_NAME, QHeaderView.ResizeMode.Stretch)

        self._table.installEventFilter(self)
        root.addWidget(self._table)

        # Total count
        self._info_label = QLabel("素材: 0 件")
        root.addWidget(self._info_label)

    def _connect_signals(self) -> None:
        self._add_folder_btn.clicked.connect(self._on_add_folder)
        self._add_files_btn.clicked.connect(self._on_add_files)
        self._clear_btn.clicked.connect(self._on_clear)
        self._table.customContextMenuRequested.connect(self._on_context_menu)
        self._table.cellDoubleClicked.connect(self._on_cell_double_clicked)

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot(int, int)
    def _on_cell_double_clicked(self, row: int, _col: int) -> None:
        item = self._table.item(row, _COL_TYPE)
        if item:
            self.asset_double_clicked.emit(item.data(Qt.ItemDataRole.UserRole))

    @Slot(str, dict)
    def _on_meta_ready(self, path: str, info: dict) -> None:
        self._meta_cache[path] = info
        self._update_row_meta(path, info)

    @Slot()
    def _on_add_folder(self) -> None:
        start = get_last_dir("media")
        folder = QFileDialog.getExistingDirectory(
            self, "素材フォルダを選択", start, QFileDialog.Option.ShowDirsOnly,
        )
        if not folder:
            return
        save_last_dir("media", folder)
        found = sorted(
            str(p) for p in Path(folder).rglob("*")
            if p.is_file() and p.suffix.lower() in _EXT_ALL
        )
        self._add_paths(found)

    @Slot()
    def _on_add_files(self) -> None:
        start = get_last_dir("media")
        img_exts = " ".join(f"*{e}" for e in sorted(_EXT_IMAGE))
        vid_exts = " ".join(f"*{e}" for e in sorted(_EXT_VIDEO))
        all_exts = " ".join(f"*{e}" for e in sorted(_EXT_ALL))
        paths, _ = QFileDialog.getOpenFileNames(
            self, "素材ファイルを選択", start,
            f"すべての素材 ({all_exts});;"
            f"画像 ({img_exts});;"
            f"動画 ({vid_exts});;"
            "すべてのファイル (*)",
        )
        if paths:
            save_last_dir("media", paths[0])
        self._add_paths(paths)

    @Slot()
    def _on_clear(self) -> None:
        self._paths.clear()
        self._path_set.clear()
        self._meta_cache.clear()
        self._table.setRowCount(0)
        self._clear_btn.setEnabled(False)
        self._refresh_label()
        self.assets_changed.emit([])

    def _on_context_menu(self, pos) -> None:
        rows = {idx.row() for idx in self._table.selectedIndexes()}
        if not rows:
            return
        menu = QMenu(self)
        act = menu.addAction(f"選択した {len(rows)} 件を削除")
        if menu.exec(self._table.viewport().mapToGlobal(pos)) == act:
            self._remove_selected()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _add_paths(self, new_paths: list[str]) -> None:
        added = 0
        for p in new_paths:
            if p in self._path_set:
                continue
            self._paths.append(p)
            self._path_set.add(p)
            self._insert_row(p)
            if Path(p).suffix.lower() in _EXT_VIDEO:
                self._queue_meta(p)
            added += 1
        if added:
            self._clear_btn.setEnabled(True)
            self._refresh_label()
            self.assets_changed.emit(list(self._paths))

    def _insert_row(self, path: str) -> None:
        p    = Path(path)
        ext  = p.suffix.lower()
        is_image = ext in _EXT_IMAGE

        self._table.setSortingEnabled(False)
        row = self._table.rowCount()
        self._table.insertRow(row)

        # Type
        type_item = QTableWidgetItem("[画像]" if is_image else "[動画]")
        type_item.setData(Qt.ItemDataRole.UserRole, path)
        type_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self._table.setItem(row, _COL_TYPE, type_item)

        # Name
        name_item = QTableWidgetItem(p.name)
        name_item.setToolTip(path)
        self._table.setItem(row, _COL_NAME, name_item)

        # Size (available immediately)
        try:
            size = p.stat().st_size
            size_item = _NumericItem(_fmt_size(size))
            size_item.setData(Qt.ItemDataRole.UserRole, size)
        except OSError:
            size_item = _NumericItem("")
        size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._table.setItem(row, _COL_SIZE, size_item)

        # Duration / fps / codec / bitrate — pending for videos, blank for images
        pending = "" if is_image else "…"
        for col in (_COL_DUR, _COL_RES, _COL_FPS, _COL_CODEC, _COL_BITRATE):
            item = QTableWidgetItem(pending)
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self._table.setItem(row, col, item)

        self._table.setSortingEnabled(True)

    def _queue_meta(self, path: str) -> None:
        if path in self._meta_cache:
            return
        self._thread_pool.start(_MetaWorker(path, self._meta_signals))

    def _row_for_path(self, path: str) -> int:
        for row in range(self._table.rowCount()):
            item = self._table.item(row, _COL_TYPE)
            if item and item.data(Qt.ItemDataRole.UserRole) == path:
                return row
        return -1

    def _update_row_meta(self, path: str, info: dict) -> None:
        row = self._row_for_path(path)
        if row < 0:
            return

        self._table.setSortingEnabled(False)

        dur  = info.get("duration_ms", 0)
        size = info.get("size_bytes", 0)
        w    = info.get("width", 0)
        h    = info.get("height", 0)
        fps  = info.get("fps", 0.0)
        codec = info.get("codec", "")
        bps  = info.get("bitrate_bps", 0)

        def _set(col: int, text: str, sort_val=None) -> None:
            if sort_val is not None:
                it = _NumericItem(text)
                it.setData(Qt.ItemDataRole.UserRole, sort_val)
            else:
                it = QTableWidgetItem(text)
            it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self._table.setItem(row, col, it)

        _set(_COL_DUR,     _fmt_duration(dur) if dur else "",  dur)
        _set(_COL_RES,     f"{w}×{h}" if w and h else "")
        _set(_COL_FPS,     _fmt_fps(fps) if fps else "",       fps)
        _set(_COL_CODEC,   _CODEC_NAMES.get(codec, codec.upper()) if codec else "")
        _set(_COL_BITRATE, _fmt_bitrate(bps) if bps else "",   bps)

        # Refresh file size from ffprobe (more accurate than stat)
        if size:
            it = _NumericItem(_fmt_size(size))
            it.setData(Qt.ItemDataRole.UserRole, size)
            it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._table.setItem(row, _COL_SIZE, it)

        self._table.setSortingEnabled(True)

    def _remove_selected(self) -> None:
        rows = sorted(
            {idx.row() for idx in self._table.selectedIndexes()},
            reverse=True,
        )
        for row in rows:
            item = self._table.item(row, _COL_TYPE)
            if item:
                path: str = item.data(Qt.ItemDataRole.UserRole)
                self._paths.remove(path)
                self._path_set.discard(path)
                self._meta_cache.pop(path, None)
            self._table.removeRow(row)
        self._clear_btn.setEnabled(bool(self._paths))
        self._refresh_label()
        self.assets_changed.emit(list(self._paths))

    def _refresh_label(self) -> None:
        n    = len(self._paths)
        imgs = sum(1 for p in self._paths if Path(p).suffix.lower() in _EXT_IMAGE)
        vids = n - imgs
        if n == 0:
            text = "素材: 0 件"
        elif imgs and vids:
            text = f"素材: {n} 件  (画像 {imgs} · 動画 {vids})"
        elif imgs:
            text = f"素材: {n} 件  (画像 {imgs})"
        else:
            text = f"素材: {n} 件  (動画 {vids})"
        self._info_label.setText(text)

    # ------------------------------------------------------------------
    # Event filter — Delete / Backspace to remove selected
    # ------------------------------------------------------------------

    def eventFilter(self, obj, event) -> bool:
        if obj is self._table and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                self._remove_selected()
                return True
        return super().eventFilter(obj, event)
