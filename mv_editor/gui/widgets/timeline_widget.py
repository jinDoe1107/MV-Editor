from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
from PySide6.QtCore import QMimeData, QPoint, QRect, Qt, Signal, QThread
from PySide6.QtGui import QColor, QDrag, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QWidget

from mv_editor.model.clip import ClipItem, get_media_duration_ms

# ── constants ────────────────────────────────────────────────────────
RULER_H:         int = 26   # height of the time ruler at the top
CLIP_ROW_H:      int = 44   # height of each clip track row
TRACK_LABEL_W:   int = 90   # width of left track-label column (name + M + × buttons)
ADD_TRACK_BTN_H: int = 26   # height of the "+ add track" button row
_BTN_W:          int = 24   # track mute/delete button width
_BTN_H:          int = 18   # track mute/delete button height
MIME_MEDIA   = "application/x-mv-media-path"


def _fmt_time(ms: int) -> str:
    ms = max(0, ms)
    m  = ms // 60_000
    s  = (ms % 60_000) // 1000
    return f"{m:02d}:{s:02d}"


def _fmt_time_full(ms: int) -> str:
    ms  = max(0, ms)
    m   = ms // 60_000
    s   = (ms % 60_000) // 1000
    sss = ms % 1000
    return f"{m:02d}:{s:02d}.{sss:03d}"
MIME_EFFECT  = "application/x-mv-effect"
MIME_GRAPHIC = "application/x-mv-graphic"

_EXT_IMAGE = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"}

_TEXT_CLIP_COLOR  = (QColor(40, 180, 180, 200), QColor(80, 210, 210))
_VIZ_CLIP_COLOR   = (QColor(40, 80, 200, 200),  QColor(80, 120, 240))

_EFFECT_COLORS: dict[str, QColor] = {
    "fade_in":    QColor(255, 160, 40),
    "fade_out":   QColor(240, 120, 30),
    "grayscale":  QColor(70, 130, 210),
    "sepia":      QColor(160, 120, 65),
    "brightness": QColor(60, 165, 235),
    "contrast":   QColor(50, 140, 215),
    "saturation": QColor(65, 185, 235),
    "blur":       QColor(145, 80, 215),
    "sharpen":    QColor(165, 95, 225),
    "vignette":   QColor(125, 60, 195),
    "flip_h":     QColor(75, 195, 90),
    "flip_v":     QColor(55, 170, 75),
    "zoom_in":    QColor(90, 215, 125),
    "zoom_out":   QColor(70, 195, 105),
}
EDGE_HIT:      int = 8
VOCAL_LABEL_H: int = 18
VOCAL_WAVE_H:  int = 44

_CLIP_PALETTE = [
    (QColor(210, 75, 75, 170),  QColor(235, 120, 120)),
    (QColor(75, 165, 75, 170),  QColor(115, 205, 115)),
    (QColor(75, 120, 225, 170), QColor(115, 160, 250)),
    (QColor(205, 160, 55, 170), QColor(240, 195, 80)),
    (QColor(160, 75, 205, 170), QColor(200, 120, 240)),
    (QColor(55, 185, 185, 170), QColor(90, 220, 220)),
]

_C_LABEL_BG = QColor(28, 32, 40)
_C_LABEL_FG = QColor(120, 140, 170)
_C_ADD_BG   = QColor(30, 48, 30)
_C_ADD_FG   = QColor(90, 195, 90)


class _AudioLoader(QThread):
    ready = Signal(object, int)   # np.ndarray, duration_ms
    failed = Signal(str)

    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self._path = path

    def run(self) -> None:
        try:
            proc = subprocess.run(
                ["ffmpeg", "-i", self._path, "-f", "f32le", "-ac", "1",
                 "-ar", "4000", "-loglevel", "quiet", "-"],
                capture_output=True,
            )
            samples = np.frombuffer(proc.stdout, dtype=np.float32).copy()
            self.ready.emit(samples, int(len(samples) / 4000 * 1000))
        except Exception as exc:
            self.failed.emit(str(exc))


class TimelineWidget(QWidget):
    """Audio waveform + multi-track clip strips + drag-and-drop timeline."""

    seek_requested      = Signal(int)     # ms
    clips_changed       = Signal(list)    # list[ClipItem]
    clip_double_clicked = Signal(object)  # ClipItem

    # colours — audio track
    _C_BG        = QColor(28, 28, 28)
    _C_STRIP_BG  = QColor(34, 34, 34)
    _C_SEP       = QColor(55, 55, 55)
    _C_CENTER    = QColor(60, 60, 60)
    _C_UNPLAYED  = QColor(72, 130, 200)
    _C_PLAYED    = QColor(140, 200, 255)
    _C_PLAYHEAD  = QColor(255, 255, 255)
    _C_INSERT    = QColor(255, 80, 80)
    # colours — vocal stem track
    _C_VOCAL_BG        = QColor(22, 32, 24)
    _C_VOCAL_LABEL_BG  = QColor(32, 44, 34)
    _C_VOCAL_LABEL_FG  = QColor(100, 170, 110)
    _C_VOCAL_CENTER    = QColor(48, 70, 50)
    _C_VOCAL_UNPLAYED  = QColor(80, 185, 100)
    _C_VOCAL_PLAYED    = QColor(145, 235, 165)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)

        # audio waveform state
        self._samples: np.ndarray | None = None
        self._duration_ms: int = 0
        self._position_ms: int = 0
        self._loading: bool = False
        self._pressing: bool = False
        self._seek_x: float = -1.0
        self._px_unplayed: QPixmap | None = None
        self._px_played: QPixmap | None = None
        self._loader: _AudioLoader | None = None

        # vocal stem waveform state
        self._vocal_samples: np.ndarray | None = None
        self._vocal_loading: bool = False
        self._vocal_px_unplayed: QPixmap | None = None
        self._vocal_px_played: QPixmap | None = None
        self._vocal_loader: _AudioLoader | None = None

        # clip state
        self._clips: list[ClipItem] = []
        self._drag_x: float | None = None
        self._drag_track: int = 0
        self._effect_hover_clip: ClipItem | None = None
        self._selected_clip: ClipItem | None = None

        # internal clip-move state
        self._move_clip: ClipItem | None = None
        self._move_offset_ms: int = 0
        self._move_preview_ms: int = 0
        self._move_preview_track: int = 0

        # resize state
        self._resize_clip: ClipItem | None = None
        self._resize_side: str = ""

        # multi-track state
        self._num_tracks: int = 1
        self._muted_tracks: set[int] = set()

        # zoom / scroll state
        self._zoom: float = 1.0       # 1.0 = 全体表示, >1 = 拡大
        self._scroll_ms: int = 0      # 表示開始位置 (ms)

        self._update_min_height()

    # ── Public API ────────────────────────────────────────────────────

    def set_selected_clip(self, clip: "ClipItem | None") -> None:
        self._selected_clip = clip
        self.update()

    # ── Track helpers ─────────────────────────────────────────────────

    def _total_clip_h(self) -> int:
        return self._num_tracks * CLIP_ROW_H

    def _track_y(self, track: int) -> int:
        t = max(0, min(self._num_tracks - 1, track))
        return RULER_H + t * CLIP_ROW_H

    def _drop_track(self, y: float) -> int:
        return max(0, min(self._num_tracks - 1, (int(y) - RULER_H) // CLIP_ROW_H))

    def _update_min_height(self) -> None:
        base = RULER_H + self._total_clip_h() + ADD_TRACK_BTN_H + 72
        if getattr(self, '_vocal_loading', False) or getattr(self, '_vocal_samples', None) is not None:
            base += VOCAL_LABEL_H + VOCAL_WAVE_H + 1
        self.setMinimumHeight(base)

    def _add_track(self) -> None:
        self._num_tracks += 1
        self._update_min_height()
        if self._samples is not None:
            self._build_audio_pixmaps()
        if self._vocal_samples is not None:
            self._build_vocal_pixmaps()
        self.update()

    def _mute_btn_rect(self, track: int) -> QRect:
        ty = self._track_y(track)
        return QRect(34, ty + (CLIP_ROW_H - _BTN_H) // 2, _BTN_W, _BTN_H)

    def _del_btn_rect(self, track: int) -> QRect:
        ty = self._track_y(track)
        return QRect(62, ty + (CLIP_ROW_H - _BTN_H) // 2, _BTN_W, _BTN_H)

    def _toggle_mute(self, track: int) -> None:
        if track in self._muted_tracks:
            self._muted_tracks.discard(track)
            for clip in self._clips:
                if clip.track == track:
                    clip.muted = False
        else:
            self._muted_tracks.add(track)
            for clip in self._clips:
                if clip.track == track:
                    clip.muted = True
        self.update()
        self.clips_changed.emit(list(self._clips))

    def _delete_track(self, track: int) -> None:
        if self._num_tracks <= 1:
            return
        self._clips = [c for c in self._clips if c.track != track]
        for clip in self._clips:
            if clip.track > track:
                clip.track -= 1
        new_muted: set[int] = set()
        for t in self._muted_tracks:
            if t < track:
                new_muted.add(t)
            elif t > track:
                new_muted.add(t - 1)
        self._muted_tracks = new_muted
        self._num_tracks -= 1
        self._update_min_height()
        if self._samples is not None:
            self._build_audio_pixmaps()
        if self._vocal_samples is not None:
            self._build_vocal_pixmaps()
        self.update()
        self.clips_changed.emit(list(self._clips))

    # ── Public API ────────────────────────────────────────────────────

    def load_file(self, path: str) -> None:
        self._samples = None
        self._px_unplayed = self._px_played = None
        self._duration_ms = self._position_ms = 0
        self._loading = True
        self.update()
        if self._loader and self._loader.isRunning():
            self._loader.terminate(); self._loader.wait()
        self._loader = _AudioLoader(path, self)
        self._loader.ready.connect(self._on_loaded)
        self._loader.failed.connect(self._on_failed)
        self._loader.start()

    def set_duration(self, ms: int) -> None:
        self._duration_ms = ms
        if self._samples is not None:
            self._build_audio_pixmaps()
        self.update()

    def set_position(self, ms: int) -> None:
        if self._position_ms != ms:
            self._position_ms = ms
            self.update()

    def clear(self) -> None:
        if self._loader and self._loader.isRunning():
            self._loader.terminate(); self._loader.wait()
        self._samples = None
        self._px_unplayed = self._px_played = None
        self._duration_ms = self._position_ms = 0
        self._loading = False
        self._zoom = 1.0
        self._scroll_ms = 0
        self.update()

    def load_vocal_stem(self, path: str) -> None:
        self._vocal_samples = None
        self._vocal_px_unplayed = self._vocal_px_played = None
        self._vocal_loading = True
        self._update_min_height()
        if self._samples is not None:
            self._build_audio_pixmaps()
        self.update()
        if self._vocal_loader and self._vocal_loader.isRunning():
            self._vocal_loader.terminate(); self._vocal_loader.wait()
        self._vocal_loader = _AudioLoader(path, self)
        self._vocal_loader.ready.connect(self._on_vocal_loaded)
        self._vocal_loader.failed.connect(self._on_vocal_failed)
        self._vocal_loader.start()

    def clear_vocal_stem(self) -> None:
        if self._vocal_loader and self._vocal_loader.isRunning():
            self._vocal_loader.terminate(); self._vocal_loader.wait()
        self._vocal_samples = None
        self._vocal_px_unplayed = self._vocal_px_played = None
        self._vocal_loading = False
        self._update_min_height()
        if self._samples is not None:
            self._build_audio_pixmaps()
        self.update()

    @property
    def clips(self) -> list[ClipItem]:
        return list(self._clips)

    def restore_clips(self, clips: list[ClipItem]) -> None:
        """Restore clips from project data without disk I/O."""
        self._clips = list(clips)
        # Rebuild muted_tracks from clip.muted flags
        self._muted_tracks = {c.track for c in self._clips if c.muted}
        # Ensure enough tracks exist for all clip track indices
        max_track = max((c.track for c in self._clips), default=0)
        if max_track >= self._num_tracks:
            self._num_tracks = max_track + 1
        self._update_min_height()
        if self._samples is not None:
            self._build_audio_pixmaps()
        self.update()
        self.clips_changed.emit(list(self._clips))

    # ── Internal loader callbacks ────────────────────────────────────

    def _on_loaded(self, samples: np.ndarray, dur_ms: int) -> None:
        self._samples = samples
        self._loading = False
        if self._duration_ms == 0:
            self._duration_ms = dur_ms
        self._build_audio_pixmaps()
        self.update()

    def _on_failed(self, _msg: str) -> None:
        self._loading = False
        self.update()

    def _on_vocal_loaded(self, samples: np.ndarray, _dur_ms: int) -> None:
        self._vocal_samples = samples
        self._vocal_loading = False
        self._build_vocal_pixmaps()
        self.update()

    def _on_vocal_failed(self, _msg: str) -> None:
        self._vocal_loading = False
        self.update()

    # ── Waveform areas ────────────────────────────────────────────────

    @property
    def _has_vocal_track(self) -> bool:
        return self._vocal_loading or self._vocal_samples is not None

    def _audio_wave_area(self) -> tuple[int, int]:
        """(y_start, height) of the audio waveform area."""
        offset = RULER_H + self._total_clip_h() + ADD_TRACK_BTN_H
        if not self._has_vocal_track:
            return offset, max(1, self.height() - offset)
        h = max(1, self.height() - offset - VOCAL_LABEL_H - VOCAL_WAVE_H - 1)
        return offset, h

    def _vocal_wave_area(self) -> tuple[int, int]:
        """(y_start, height) of the vocal waveform area."""
        return self.height() - VOCAL_WAVE_H, VOCAL_WAVE_H

    # ── Waveform pixmaps ──────────────────────────────────────────────

    @staticmethod
    def _render_wave_pixmap(
        samples: np.ndarray, w: int, h: int, color: QColor, margin: int = 6,
    ) -> QPixmap:
        samples_abs = np.abs(samples)
        n = len(samples_abs)
        if n >= w:
            chunk = n // w
            peaks = samples_abs[: chunk * w].reshape(w, chunk).max(axis=1).astype(np.float32)
        else:
            peaks = np.interp(
                np.linspace(0, 1, w), np.linspace(0, 1, n), samples_abs
            ).astype(np.float32)
        mv = peaks.max()
        if mv > 0:
            peaks /= mv
        cy, max_amp = h / 2.0, h / 2.0 - margin
        px = QPixmap(w, h)
        px.fill(Qt.GlobalColor.transparent)
        p = QPainter(px)
        p.setPen(QPen(color, 1))
        for x in range(w):
            amp = int(peaks[x] * max_amp)
            if amp > 0:
                p.drawLine(x, int(cy - amp), x, int(cy + amp))
            else:
                p.drawPoint(x, int(cy))
        p.end()
        return px

    def _wave_w(self) -> int:
        return max(1, self.width() - TRACK_LABEL_W)

    def _build_audio_pixmaps(self) -> None:
        if self._samples is None:
            return
        ww = self._wave_w()
        _, wh = self._audio_wave_area()
        if ww <= 0 or wh <= 0:
            return
        vis = self._visible_samples(self._samples)
        self._px_unplayed = self._render_wave_pixmap(vis, ww, wh, self._C_UNPLAYED)
        self._px_played   = self._render_wave_pixmap(vis, ww, wh, self._C_PLAYED)

    def _build_vocal_pixmaps(self) -> None:
        if self._vocal_samples is None:
            return
        ww = self._wave_w()
        _, vh = self._vocal_wave_area()
        if ww <= 0 or vh <= 0:
            return
        vis = self._visible_samples(self._vocal_samples)
        self._vocal_px_unplayed = self._render_wave_pixmap(vis, ww, vh, self._C_VOCAL_UNPLAYED, margin=4)
        self._vocal_px_played   = self._render_wave_pixmap(vis, ww, vh, self._C_VOCAL_PLAYED, margin=4)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._clamp_scroll()
        if self._samples is not None:
            self._build_audio_pixmaps()
        if self._vocal_samples is not None:
            self._build_vocal_pixmaps()

    # ── Coordinate helpers ────────────────────────────────────────────

    def _vis_dur_ms(self) -> float:
        return self._duration_ms / max(1.0, self._zoom)

    def _clamp_scroll(self) -> None:
        if self._zoom <= 1.0 or self._duration_ms <= 0:
            self._scroll_ms = 0
            return
        max_scroll = max(0, int(self._duration_ms - self._vis_dur_ms()))
        self._scroll_ms = max(0, min(max_scroll, self._scroll_ms))

    def _visible_samples(self, samples: np.ndarray) -> np.ndarray:
        if self._duration_ms <= 0 or len(samples) == 0:
            return samples
        total = len(samples)
        start = int(self._scroll_ms / self._duration_ms * total)
        end = int(min(1.0, (self._scroll_ms + self._vis_dur_ms()) / self._duration_ms) * total)
        return samples[start:max(start + 1, end)]

    def _x_from_ms(self, ms: int) -> int:
        avail = self.width() - TRACK_LABEL_W
        if self._duration_ms <= 0 or avail <= 0:
            return TRACK_LABEL_W
        vis_dur = self._vis_dur_ms()
        return TRACK_LABEL_W + int((ms - self._scroll_ms) / vis_dur * avail)

    def _ms_from_x(self, x: float) -> int:
        avail = max(1, self.width() - TRACK_LABEL_W)
        if self._duration_ms <= 0:
            return 0
        frac = (x - TRACK_LABEL_W) / avail
        return max(0, min(self._duration_ms, int(self._scroll_ms + frac * self._vis_dur_ms())))

    # ── Paint ─────────────────────────────────────────────────────────

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        w, h = self.width(), self.height()
        total_clip_h = self._total_clip_h()
        wy, wh = self._audio_wave_area()

        # ── Time ruler ────────────────────────────────────────────────
        old_f = painter.font()
        painter.fillRect(0, 0, TRACK_LABEL_W, RULER_H, QColor(20, 20, 22))
        painter.fillRect(TRACK_LABEL_W, 0, w - TRACK_LABEL_W, RULER_H, QColor(18, 18, 20))
        painter.setPen(QPen(self._C_SEP, 1))
        painter.drawLine(0, RULER_H - 1, w, RULER_H - 1)
        _tick_s = 1.0
        if self._duration_ms > 0:
            vis_dur_s = self._vis_dur_ms() / 1000
            if vis_dur_s <= 5:
                tick_s = 0.5
            elif vis_dur_s <= 30:
                tick_s = 1
            elif vis_dur_s <= 120:
                tick_s = 5
            elif vis_dur_s <= 300:
                tick_s = 10
            else:
                tick_s = 30
            _tick_s = tick_s
            rf = QFont(old_f)
            rf.setPointSize(9)
            painter.setFont(rf)
            vis_start_s = self._scroll_ms / 1000
            vis_end_s = vis_start_s + vis_dur_s
            s = (vis_start_s // tick_s) * tick_s
            while s <= vis_end_s + tick_s:
                tx = self._x_from_ms(int(s * 1000))
                painter.setPen(QPen(QColor(90, 90, 100), 1))
                painter.drawLine(tx, RULER_H - 8, tx, RULER_H - 1)
                ms_val = int(round(s * 1000))
                label = _fmt_time_full(ms_val) if tick_s < 1 else _fmt_time(ms_val)
                painter.setPen(QColor(150, 150, 170))
                painter.drawText(tx + 3, 0, 60, RULER_H - 2,
                                 Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                                 label)
                s += tick_s
            painter.setFont(old_f)

        # ── Track rows ────────────────────────────────────────────────
        old_f = painter.font()
        old_f = painter.font()
        lf = QFont(old_f)
        lf.setPointSize(9)
        sf = QFont(old_f)
        sf.setPointSize(8)
        for ti in range(self._num_tracks):
            ty = self._track_y(ti)
            is_muted = ti in self._muted_tracks
            # label column background
            painter.fillRect(0, ty, TRACK_LABEL_W, CLIP_ROW_H, _C_LABEL_BG)
            # track name
            painter.setFont(lf)
            painter.setPen(_C_LABEL_FG)
            painter.drawText(0, ty, 32, CLIP_ROW_H, Qt.AlignmentFlag.AlignCenter, f"V{ti + 1}")
            painter.setFont(old_f)
            # mute button [M]
            mr = self._mute_btn_rect(ti)
            painter.fillRect(mr, QColor(200, 160, 30) if is_muted else QColor(50, 58, 70))
            painter.setPen(QPen(QColor(80, 90, 105), 1))
            painter.drawRect(mr)
            painter.setFont(sf)
            painter.setPen(QColor(30, 20, 5) if is_muted else QColor(160, 180, 200))
            painter.drawText(mr, Qt.AlignmentFlag.AlignCenter, "M")
            painter.setFont(old_f)
            # delete button [×]
            dr = self._del_btn_rect(ti)
            painter.fillRect(dr, QColor(80, 35, 35))
            painter.setPen(QPen(QColor(105, 50, 50), 1))
            painter.drawRect(dr)
            painter.setFont(sf)
            painter.setPen(QColor(210, 110, 110))
            painter.drawText(dr, Qt.AlignmentFlag.AlignCenter, "×")
            painter.setFont(old_f)
            # clip area background (dimmed when muted)
            painter.fillRect(TRACK_LABEL_W, ty, w - TRACK_LABEL_W, CLIP_ROW_H,
                             QColor(26, 26, 26) if is_muted else self._C_STRIP_BG)
            # bottom separator
            painter.setPen(QPen(self._C_SEP, 1))
            painter.drawLine(0, ty + CLIP_ROW_H - 1, w, ty + CLIP_ROW_H - 1)
        # vertical separator between label column and clip area
        painter.setPen(QPen(self._C_SEP, 1))
        painter.drawLine(TRACK_LABEL_W, RULER_H, TRACK_LABEL_W, RULER_H + total_clip_h)

        # ── "+" add-track button row ──────────────────────────────────
        add_y = RULER_H + total_clip_h
        painter.fillRect(0, add_y, TRACK_LABEL_W, ADD_TRACK_BTN_H, _C_ADD_BG)
        bf = QFont(old_f)
        bf.setPointSize(14)
        bf.setBold(True)
        painter.setFont(bf)
        painter.setPen(_C_ADD_FG)
        painter.drawText(0, add_y, TRACK_LABEL_W, ADD_TRACK_BTN_H,
                         Qt.AlignmentFlag.AlignCenter, "+")
        painter.setFont(old_f)
        painter.fillRect(TRACK_LABEL_W, add_y, w - TRACK_LABEL_W, ADD_TRACK_BTN_H, self._C_BG)
        painter.setPen(QPen(self._C_SEP, 1))
        painter.drawLine(0, add_y + ADD_TRACK_BTN_H, w, add_y + ADD_TRACK_BTN_H)
        painter.drawLine(TRACK_LABEL_W, add_y, TRACK_LABEL_W, add_y + ADD_TRACK_BTN_H)

        # ── Clip blocks ───────────────────────────────────────────────
        painter.setClipRect(QRect(TRACK_LABEL_W, RULER_H, w - TRACK_LABEL_W, total_clip_h))
        draw_order = sorted(
            range(len(self._clips)),
            key=lambda i: self._clips[i] is self._move_clip,
        )
        for idx in draw_order:
            clip = self._clips[idx]
            if clip.clip_type == "text":
                fill_c, border_c = _TEXT_CLIP_COLOR
            elif clip.clip_type == "visualizer":
                fill_c, border_c = _VIZ_CLIP_COLOR
            else:
                fill_c, border_c = _CLIP_PALETTE[idx % len(_CLIP_PALETTE)]
            moving   = clip is self._move_clip
            selected = clip is self._selected_clip

            start_ms = self._move_preview_ms if moving else clip.timeline_ms
            clip_track = self._move_preview_track if moving else clip.track
            ty = self._track_y(clip_track)
            x1 = self._x_from_ms(start_ms)
            x2 = self._x_from_ms(start_ms + clip.duration_ms)
            rect = QRect(x1, ty + 4, max(4, x2 - x1), CLIP_ROW_H - 8)
            if clip.muted:
                base_c = fill_c.darker(200)
                base_c.setAlpha(120)
            elif moving:
                base_c = fill_c.lighter(130)
            elif selected:
                base_c = fill_c.lighter(160)
            else:
                base_c = fill_c
            painter.fillRect(rect, base_c)
            pen_color = QColor(255, 255, 255) if (moving or selected) else border_c
            pen_width = 2 if (moving or selected) else 1
            painter.setPen(QPen(pen_color, pen_width))
            painter.drawRect(rect)
            if rect.width() > 24:
                painter.setPen(QColor(255, 255, 255))
                has_effects = bool(clip.effects)
                text_rect = rect.adjusted(4, 0, -4, -13 if has_effects else 0)
                if clip.clip_type == "text":
                    clip_label = "T  " + (clip.text_content or "テキスト")
                elif clip.clip_type == "visualizer":
                    clip_label = "♪  ビジュアライザ"
                else:
                    clip_label = Path(clip.path).stem
                painter.drawText(
                    text_rect,
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    clip_label,
                )
                if has_effects:
                    dot_r = 4
                    dot_y = rect.bottom() - dot_r - 2
                    dot_x = rect.left() + dot_r + 4
                    for eff_id in clip.effects[:6]:
                        c = _EFFECT_COLORS.get(eff_id, QColor(150, 150, 150))
                        painter.setPen(Qt.PenStyle.NoPen)
                        painter.setBrush(c)
                        painter.drawEllipse(dot_x - dot_r, dot_y - dot_r, dot_r * 2, dot_r * 2)
                        dot_x += dot_r * 2 + 3
                    if len(clip.effects) > 6:
                        painter.setPen(QColor(220, 220, 220))
                        painter.setBrush(Qt.BrushStyle.NoBrush)
                        painter.drawText(dot_x - dot_r, dot_y + dot_r, f"+{len(clip.effects) - 6}")
                    painter.setPen(QColor(255, 255, 255))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
            # effect drop target highlight
            if clip is self._effect_hover_clip:
                painter.setPen(QPen(QColor(255, 255, 255), 2, Qt.PenStyle.DashLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(rect.adjusted(1, 1, -1, -1))
                painter.setPen(QPen(border_c, 1))
            if moving:
                s = self._move_preview_ms // 1000
                painter.setPen(QColor(255, 255, 200))
                painter.drawText(x1, ty + 2 + painter.fontMetrics().ascent(),
                                 f"{s // 60}:{s % 60:02d}")

        painter.setClipping(False)

        # ── Drag insertion indicator ──────────────────────────────────
        if self._drag_x is not None:
            ix = int(self._drag_x)
            ty = self._track_y(self._drag_track)
            painter.setPen(QPen(self._C_INSERT, 2))
            painter.drawLine(ix, ty + 2, ix, ty + CLIP_ROW_H - 2)
            ms = self._ms_from_x(self._drag_x)
            s = ms // 1000
            painter.setPen(self._C_INSERT)
            painter.drawText(ix + 4, ty + CLIP_ROW_H - 6, f"{s // 60}:{s % 60:02d}")

        # ── Audio waveform area ───────────────────────────────────────
        # label column
        painter.fillRect(0, wy, TRACK_LABEL_W, wh, _C_LABEL_BG)
        lf2 = QFont(old_f)
        lf2.setPointSize(8)
        painter.setFont(lf2)
        painter.setPen(_C_LABEL_FG)
        painter.drawText(0, wy, TRACK_LABEL_W, wh, Qt.AlignmentFlag.AlignCenter, "BGM")
        painter.setFont(old_f)
        painter.setPen(QPen(self._C_SEP, 1))
        painter.drawLine(TRACK_LABEL_W, wy, TRACK_LABEL_W, wy + wh)

        # waveform background + centre line
        painter.fillRect(TRACK_LABEL_W, wy, w - TRACK_LABEL_W, wh, self._C_BG)
        painter.setPen(QPen(self._C_CENTER, 1))
        painter.drawLine(TRACK_LABEL_W, wy + wh // 2, w, wy + wh // 2)

        if self._loading:
            painter.setPen(QColor(160, 160, 160))
            painter.drawText(
                QRect(TRACK_LABEL_W, wy, w - TRACK_LABEL_W, wh),
                Qt.AlignmentFlag.AlignCenter, "波形を読み込み中…",
            )
        elif self._px_unplayed and self._duration_ms > 0:
            head_x = self._x_from_ms(self._position_ms)
            painter.drawPixmap(TRACK_LABEL_W, wy, self._px_unplayed)
            if head_x > TRACK_LABEL_W and self._px_played:
                painter.setClipRect(QRect(TRACK_LABEL_W, wy, head_x - TRACK_LABEL_W, wh))
                painter.drawPixmap(TRACK_LABEL_W, wy, self._px_played)
                painter.setClipping(False)

        # ── Vocal stem track ──────────────────────────────────────────
        if self._has_vocal_track:
            vy, vh = self._vocal_wave_area()
            label_y = vy - VOCAL_LABEL_H

            painter.setPen(QPen(self._C_SEP, 1))
            painter.drawLine(0, label_y - 1, w, label_y - 1)
            painter.fillRect(0, label_y, w, VOCAL_LABEL_H, self._C_VOCAL_LABEL_BG)
            lf3 = QFont(old_f)
            lf3.setPointSize(8)
            painter.setFont(lf3)
            painter.setPen(self._C_VOCAL_LABEL_FG)
            painter.drawText(6, label_y, w - 12, VOCAL_LABEL_H,
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             "VOCAL STEM")
            painter.setFont(old_f)

            painter.fillRect(0, vy, TRACK_LABEL_W, vh, _C_LABEL_BG)
            painter.fillRect(TRACK_LABEL_W, vy, w - TRACK_LABEL_W, vh, self._C_VOCAL_BG)
            painter.setPen(QPen(self._C_VOCAL_CENTER, 1))
            painter.drawLine(TRACK_LABEL_W, vy + vh // 2, w, vy + vh // 2)

            if self._vocal_loading:
                painter.setPen(self._C_VOCAL_LABEL_FG)
                painter.drawText(
                    QRect(TRACK_LABEL_W, vy, w - TRACK_LABEL_W, vh),
                    Qt.AlignmentFlag.AlignCenter, "ボーカルステムを読み込み中…",
                )
            elif self._vocal_px_unplayed and self._duration_ms > 0:
                head_x = self._x_from_ms(self._position_ms)
                painter.drawPixmap(TRACK_LABEL_W, vy, self._vocal_px_unplayed)
                if head_x > TRACK_LABEL_W and self._vocal_px_played:
                    painter.setClipRect(QRect(TRACK_LABEL_W, vy, head_x - TRACK_LABEL_W, vh))
                    painter.drawPixmap(TRACK_LABEL_W, vy, self._vocal_px_played)
                    painter.setClipping(False)

        # ── Playhead (full height) ────────────────────────────────────
        if self._duration_ms > 0:
            head_x = self._x_from_ms(self._position_ms)
            painter.setPen(QPen(self._C_PLAYHEAD, 1))
            painter.drawLine(head_x, 0, head_x, h)

        # ── Seek time pill (shown while pressing / scrubbing) ─────────
        if self._pressing and self._seek_x >= TRACK_LABEL_W:
            _ms_seek = self._ms_from_x(self._seek_x)
            lbl = _fmt_time_full(_ms_seek) if _tick_s < 1 else _fmt_time(_ms_seek)
            tf = QFont()
            tf.setPointSize(9)
            tf.setBold(True)
            painter.setFont(tf)
            fm  = painter.fontMetrics()
            tw  = fm.horizontalAdvance(lbl) + 14
            th  = RULER_H - 4
            lx  = int(self._seek_x) - tw // 2
            lx  = max(TRACK_LABEL_W + 2, min(w - tw - 2, lx))
            ly  = 2
            painter.fillRect(lx, ly, tw, th, QColor(0x22, 0x44, 0xaa, 230))
            painter.setPen(QPen(QColor(0x66, 0x99, 0xff, 180), 1))
            painter.drawRect(lx, ly, tw - 1, th - 1)
            painter.setPen(QColor(0xff, 0xff, 0xff))
            painter.drawText(lx, ly, tw, th, Qt.AlignmentFlag.AlignCenter, lbl)

    # ── Mouse ─────────────────────────────────────────────────────────

    def wheelEvent(self, event) -> None:
        if self._duration_ms <= 0:
            event.accept()
            return
        # angleDelta が 0 の場合（Mac トラックパッドの慣性スクロール等）は pixelDelta を使う
        delta = event.angleDelta().y()
        if delta == 0:
            delta = event.pixelDelta().y()
        if delta == 0:
            event.accept()
            return
        px = event.position().x()
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            # ⌘+スクロール(Mac) / Ctrl+スクロール(Win) → 水平ズーム（マウス位置を中心に）
            factor = 1.15 if delta > 0 else (1.0 / 1.15)
            mouse_ms = self._ms_from_x(px)
            new_zoom = max(1.0, min(50.0, self._zoom * factor))
            vis_dur = self._duration_ms / new_zoom
            avail = max(1, self.width() - TRACK_LABEL_W)
            mouse_frac = max(0.0, min(1.0, (px - TRACK_LABEL_W) / avail))
            new_scroll = int(mouse_ms - mouse_frac * vis_dur)
            self._zoom = new_zoom
            self._scroll_ms = new_scroll
            self._clamp_scroll()
        else:
            # スクロール → 水平パン
            vis_dur = int(self._vis_dur_ms())
            step = max(1, vis_dur // 10)
            self._scroll_ms += step if delta < 0 else -step
            self._clamp_scroll()
        if self._samples is not None:
            self._build_audio_pixmaps()
        if self._vocal_samples is not None:
            self._build_vocal_pixmaps()
        self.update()
        event.accept()

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            x, y = event.position().x(), event.position().y()
            if RULER_H <= y < RULER_H + self._total_clip_h() and x >= TRACK_LABEL_W:
                clip = self._clip_at(int(x), int(y))
                if clip is not None:
                    self.clip_double_clicked.emit(clip)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        x, y = event.position().x(), event.position().y()

        # Track label column buttons (M / ×)
        if x < TRACK_LABEL_W and RULER_H <= y < RULER_H + self._total_clip_h():
            ti = (int(y) - RULER_H) // CLIP_ROW_H
            if self._mute_btn_rect(ti).contains(int(x), int(y)):
                self._toggle_mute(ti)
                return
            if self._del_btn_rect(ti).contains(int(x), int(y)):
                self._delete_track(ti)
                return
            return  # click on label area but not a button — ignore

        # "+" add-track button
        add_y = RULER_H + self._total_clip_h()
        if x < TRACK_LABEL_W and add_y <= y < add_y + ADD_TRACK_BTN_H:
            self._add_track()
            return

        if RULER_H <= y < RULER_H + self._total_clip_h() and x >= TRACK_LABEL_W:
            edge = self._edge_at(int(x), int(y))
            if edge is not None:
                self._resize_clip, self._resize_side = edge
                self.setCursor(Qt.CursorShape.SizeHorCursor)
                return
            clip = self._clip_at(int(x), int(y))
            if clip is not None:
                self._move_clip = clip
                self._move_offset_ms = self._ms_from_x(x) - clip.timeline_ms
                self._move_preview_ms = clip.timeline_ms
                self._move_preview_track = clip.track
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                return

        if x >= TRACK_LABEL_W:
            self._pressing = True
            self._seek_x = x
            self.seek_requested.emit(self._ms_from_x(x))

    def mouseMoveEvent(self, event) -> None:
        x, y = event.position().x(), event.position().y()

        if self._resize_clip is not None:
            self._do_resize(x)
            self.update()
            return

        if self._move_clip is not None:
            new_ms = max(0, self._ms_from_x(x) - self._move_offset_ms)
            self._move_preview_ms = new_ms
            self._move_preview_track = self._drop_track(y)
            self.update()
            return

        if self._pressing:
            if x >= TRACK_LABEL_W:
                self._seek_x = x
                self.seek_requested.emit(self._ms_from_x(x))
                self.update()
            return

        # Hover cursor
        if RULER_H <= y < RULER_H + self._total_clip_h() and x >= TRACK_LABEL_W:
            if self._edge_at(int(x), int(y)) is not None:
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            elif self._clip_at(int(x), int(y)) is not None:
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._resize_clip is not None:
            self._resize_clip = None
            self._resize_side = ""
            self.update()
            self.clips_changed.emit(list(self._clips))
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            return
        if self._move_clip is not None:
            self._move_clip.timeline_ms = self._move_preview_ms
            self._move_clip.track = self._move_preview_track
            self._move_clip.muted = self._move_preview_track in self._muted_tracks
            self._apply_overlap_trim(self._move_clip)
            self._move_clip = None
            self.update()
            self.clips_changed.emit(list(self._clips))
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            return
        self._pressing = False
        self._seek_x = -1.0
        self.update()

    # ── Context menu ─────────────────────────────────────────────────

    def _on_context_menu(self, pos) -> None:
        if pos.y() < RULER_H or pos.y() >= RULER_H + self._total_clip_h() or pos.x() < TRACK_LABEL_W:
            return
        clip = self._clip_at(pos.x(), pos.y())
        if clip is None:
            return

        from mv_editor.gui.widgets.effects_panel import EFFECT_LABELS

        menu = QMenu(self)
        if clip.clip_type == "text":
            clip_label = clip.text_content or "テキスト"
        elif clip.clip_type == "visualizer":
            clip_label = "ビジュアライザ"
        else:
            clip_label = Path(clip.path).stem
        remove_act = menu.addAction(f"「{clip_label}」を削除")

        effect_acts: dict = {}
        if clip.effects:
            menu.addSeparator()
            effects_menu = menu.addMenu("エフェクトを削除")
            for eff_id in clip.effects:
                label = EFFECT_LABELS.get(eff_id, eff_id)
                act = effects_menu.addAction(label)
                effect_acts[act] = eff_id
            clear_act = effects_menu.addAction("すべて削除")
            effect_acts[clear_act] = "__clear__"

        chosen = menu.exec(self.mapToGlobal(pos))
        if chosen == remove_act:
            self._clips.remove(clip)
            self.update()
            self.clips_changed.emit(list(self._clips))
        elif chosen in effect_acts:
            val = effect_acts[chosen]
            if val == "__clear__":
                clip.effects.clear()
            else:
                clip.effects.remove(val)
            self.update()
            self.clips_changed.emit(list(self._clips))

    def _apply_overlap_trim(self, placed: ClipItem) -> None:
        """Trim media clips that overlap `placed` on the same track.
        Text and visualizer clips are overlay types: they coexist with any clip
        on any track and never trigger or receive trimming.
        """
        # Overlay types don't trim others and don't get trimmed
        if placed.clip_type in ("text", "visualizer"):
            return
        n_s = placed.timeline_ms
        n_e = placed.timeline_ms + placed.duration_ms
        surviving: list[ClipItem] = []
        for clip in self._clips:
            if clip is placed:
                surviving.append(clip)
                continue
            if clip.track != placed.track:
                surviving.append(clip)
                continue
            if clip.clip_type in ("text", "visualizer"):
                surviving.append(clip)
                continue
            c_s = clip.timeline_ms
            c_e = clip.timeline_ms + clip.duration_ms
            if c_e <= n_s or c_s >= n_e:          # no overlap
                surviving.append(clip)
            elif n_s <= c_s and n_e >= c_e:        # fully covered → remove
                pass
            elif n_s <= c_s:                       # overlap at clip's start
                advance = n_e - c_s
                clip.source_in_ms += advance
                clip.timeline_ms = n_e
                clip.duration_ms = c_e - n_e
                if clip.duration_ms > 0:
                    surviving.append(clip)
            else:                                  # overlap at clip's end (or middle)
                clip.duration_ms = n_s - c_s
                if clip.duration_ms > 0:
                    surviving.append(clip)
        self._clips = surviving

    def _edge_at(self, x: int, y: int = 0) -> tuple[ClipItem, str] | None:
        """Return (clip, 'left'|'right') if x is within EDGE_HIT px of a clip edge on the same track as y."""
        target_track = (y - RULER_H) // CLIP_ROW_H
        for clip in reversed(self._clips):
            if clip.track != target_track:
                continue
            if abs(x - self._x_from_ms(clip.end_ms)) <= EDGE_HIT:
                return clip, "right"
            if abs(x - self._x_from_ms(clip.timeline_ms)) <= EDGE_HIT:
                return clip, "left"
        return None

    def _do_resize(self, x: float) -> None:
        clip = self._resize_clip
        assert clip is not None
        cur_ms = self._ms_from_x(x)
        is_text  = clip.clip_type == "text"
        is_viz   = clip.clip_type == "visualizer"
        is_image = (not is_text and not is_viz) and Path(clip.path).suffix.lower() in _EXT_IMAGE
        is_free  = is_text or is_image or is_viz

        if self._resize_side == "right":
            new_dur = cur_ms - clip.timeline_ms
            if is_free:
                max_dur = max(self._duration_ms - clip.timeline_ms, clip.duration_ms)
            else:
                max_dur = clip.max_duration_ms
            clip.duration_ms = max(100, min(new_dur, max_dur))
        else:  # "left"
            delta    = cur_ms - clip.timeline_ms   # >0 = move right (shorten from start)
            min_delta = -clip.timeline_ms if is_free else -clip.source_in_ms
            max_delta = clip.duration_ms - 100
            delta = max(min_delta, min(max_delta, delta))
            clip.timeline_ms += delta
            clip.duration_ms -= delta
            if not is_free:
                clip.source_in_ms += delta

    def _clip_at(self, x: int, y: int = 0) -> ClipItem | None:
        """Return the topmost clip at pixel (x, y), filtered by track row."""
        target_track = (y - RULER_H) // CLIP_ROW_H
        for clip in reversed(self._clips):
            if clip.track != target_track:
                continue
            if self._x_from_ms(clip.timeline_ms) <= x <= self._x_from_ms(clip.end_ms):
                return clip
        return None

    # ── Drag-and-drop ─────────────────────────────────────────────────

    def dragEnterEvent(self, event) -> None:
        m = event.mimeData()
        if m.hasFormat(MIME_MEDIA) or m.hasFormat(MIME_EFFECT) or m.hasFormat(MIME_GRAPHIC):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        mime = event.mimeData()
        x, y = event.position().x(), event.position().y()
        if mime.hasFormat(MIME_MEDIA) or mime.hasFormat(MIME_GRAPHIC):
            event.acceptProposedAction()
            self._drag_x = x
            self._drag_track = self._drop_track(y)
            self._effect_hover_clip = None
            self.update()
        elif mime.hasFormat(MIME_EFFECT):
            target = self._clip_at(int(x), int(y)) if RULER_H <= y < RULER_H + self._total_clip_h() else None
            if target is not None:
                event.acceptProposedAction()
            else:
                event.ignore()
            if target is not self._effect_hover_clip:
                self._effect_hover_clip = target
                self.update()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._drag_x = None
        self._effect_hover_clip = None
        self.update()

    def dropEvent(self, event) -> None:
        mime = event.mimeData()
        x, y = event.position().x(), event.position().y()

        if mime.hasFormat(MIME_EFFECT):
            target = self._clip_at(int(x), int(y)) if RULER_H <= y < RULER_H + self._total_clip_h() else None
            if target is None:
                event.ignore()
                self._effect_hover_clip = None
                self.update()
                return
            effect_id = mime.data(MIME_EFFECT).data().decode("utf-8")
            if effect_id not in target.effects:
                target.effects.append(effect_id)
            self._effect_hover_clip = None
            self.update()
            event.acceptProposedAction()
            self.clips_changed.emit(list(self._clips))
            return

        if mime.hasFormat(MIME_GRAPHIC):
            import uuid
            gtype = mime.data(MIME_GRAPHIC).data().decode("utf-8")
            if gtype == "text":
                drop_ms = self._ms_from_x(x)
                drop_track = self._drop_track(y)
                clip = ClipItem(
                    path=f"__text__{uuid.uuid4().hex[:8]}",
                    clip_type="text",
                    timeline_ms=drop_ms,
                    duration_ms=5_000,
                    text_content="テキスト",
                    track=drop_track,
                    muted=drop_track in self._muted_tracks,
                )
                self._clips.append(clip)
                self._apply_overlap_trim(clip)
            elif gtype == "visualizer":
                from mv_editor.video.effects import EFFECT_DEFAULTS
                drop_ms = self._ms_from_x(x)
                drop_track = self._drop_track(y)
                clip = ClipItem(
                    path=f"__visualizer__{uuid.uuid4().hex[:8]}",
                    clip_type="visualizer",
                    timeline_ms=drop_ms,
                    duration_ms=5_000,
                    track=drop_track,
                    muted=drop_track in self._muted_tracks,
                    effect_params={"visualizer": dict(EFFECT_DEFAULTS.get("visualizer", {}))},
                )
                self._clips.append(clip)
                self._apply_overlap_trim(clip)
            self._drag_x = None
            self.update()
            event.acceptProposedAction()
            self.clips_changed.emit(list(self._clips))
            return

        if not mime.hasFormat(MIME_MEDIA):
            event.ignore()
            return
        path = mime.data(MIME_MEDIA).data().decode("utf-8")
        drop_ms    = self._ms_from_x(x)
        drop_track = self._drop_track(y)
        is_image   = Path(path).suffix.lower() in _EXT_IMAGE
        if is_image:
            # Images have no intrinsic duration; default to 5 s, unconstrained.
            src_dur      = 0
            display_dur  = 5_000
        else:
            src_dur      = get_media_duration_ms(path)
            display_dur  = src_dur
        clip = ClipItem(
            path=path,
            timeline_ms=drop_ms,
            duration_ms=display_dur,
            source_in_ms=0,
            source_duration_ms=src_dur,
            track=drop_track,
            muted=drop_track in self._muted_tracks,
        )
        self._clips.append(clip)
        self._apply_overlap_trim(clip)
        self._drag_x = None
        self.update()
        event.acceptProposedAction()
        self.clips_changed.emit(list(self._clips))
