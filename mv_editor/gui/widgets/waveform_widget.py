from __future__ import annotations

import subprocess

import numpy as np
from PySide6.QtCore import Qt, QRect, Signal, QThread
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget


class _AudioLoader(QThread):
    """Decode audio to mono float32 at 4 kHz via ffmpeg in a background thread."""

    ready = Signal(object, int)   # np.ndarray samples, duration_ms
    failed = Signal(str)

    def __init__(self, path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._path = path

    def run(self) -> None:
        try:
            proc = subprocess.run(
                [
                    "ffmpeg", "-i", self._path,
                    "-f", "f32le", "-ac", "1", "-ar", "4000",
                    "-loglevel", "quiet", "-",
                ],
                capture_output=True,
            )
            samples = np.frombuffer(proc.stdout, dtype=np.float32).copy()
            duration_ms = int(len(samples) / 4000 * 1000)
            self.ready.emit(samples, duration_ms)
        except Exception as exc:
            self.failed.emit(str(exc))


class WaveformWidget(QWidget):
    """Audio waveform display with a moving playhead. Click or drag to seek."""

    seek_requested = Signal(int)   # position in ms

    _COLOR_BG = QColor(28, 28, 28)
    _COLOR_CENTER = QColor(60, 60, 60)
    _COLOR_UNPLAYED = QColor(72, 130, 200)
    _COLOR_PLAYED = QColor(140, 200, 255)
    _COLOR_PLAYHEAD = QColor(255, 255, 255)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(80)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._samples: np.ndarray | None = None
        self._duration_ms: int = 0
        self._position_ms: int = 0
        self._loading: bool = False
        self._pressing: bool = False

        self._pixmap_unplayed: QPixmap | None = None
        self._pixmap_played: QPixmap | None = None

        self._loader: _AudioLoader | None = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def load_file(self, path: str) -> None:
        self._samples = None
        self._pixmap_unplayed = None
        self._pixmap_played = None
        self._duration_ms = 0
        self._position_ms = 0
        self._loading = True
        self.update()

        if self._loader and self._loader.isRunning():
            self._loader.terminate()
            self._loader.wait()

        self._loader = _AudioLoader(path, self)
        self._loader.ready.connect(self._on_loaded)
        self._loader.failed.connect(self._on_failed)
        self._loader.start()

    def set_duration(self, duration_ms: int) -> None:
        """Called when QMediaPlayer reports the track duration."""
        self._duration_ms = duration_ms
        if self._samples is not None:
            self._build_pixmaps()
        self.update()

    def set_position(self, ms: int) -> None:
        if self._position_ms != ms:
            self._position_ms = ms
            self.update()

    def clear(self) -> None:
        if self._loader and self._loader.isRunning():
            self._loader.terminate()
            self._loader.wait()
        self._samples = None
        self._pixmap_unplayed = None
        self._pixmap_played = None
        self._duration_ms = 0
        self._position_ms = 0
        self._loading = False
        self.update()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _on_loaded(self, samples: np.ndarray, duration_ms: int) -> None:
        self._samples = samples
        self._loading = False
        if self._duration_ms == 0:
            self._duration_ms = duration_ms
        self._build_pixmaps()
        self.update()

    def _on_failed(self, msg: str) -> None:
        self._loading = False
        self.update()

    def _compute_peaks(self, width: int) -> np.ndarray:
        samples = np.abs(self._samples)
        n = len(samples)
        if n == 0:
            return np.zeros(width, dtype=np.float32)

        if n >= width:
            chunk = n // width
            end = chunk * width
            peaks = samples[:end].reshape(width, chunk).max(axis=1).astype(np.float32)
        else:
            # upsample via linear interpolation
            x_old = np.linspace(0.0, 1.0, n)
            x_new = np.linspace(0.0, 1.0, width)
            peaks = np.interp(x_new, x_old, samples).astype(np.float32)

        max_val = peaks.max()
        if max_val > 0:
            peaks /= max_val
        return peaks

    def _build_pixmaps(self) -> None:
        if self._samples is None:
            return
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return

        peaks = self._compute_peaks(w)
        cy = h / 2.0
        max_amp = cy - 6  # 6 px top/bottom margin

        def _render(color: QColor) -> QPixmap:
            px = QPixmap(w, h)
            px.fill(Qt.GlobalColor.transparent)
            p = QPainter(px)
            pen = QPen(color, 1)
            p.setPen(pen)
            for x in range(w):
                amp = int(peaks[x] * max_amp)
                if amp > 0:
                    p.drawLine(x, int(cy - amp), x, int(cy + amp))
                else:
                    p.drawPoint(x, int(cy))
            p.end()
            return px

        self._pixmap_unplayed = _render(self._COLOR_UNPLAYED)
        self._pixmap_played = _render(self._COLOR_PLAYED)

    # ------------------------------------------------------------------
    # Qt overrides
    # ------------------------------------------------------------------

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        if self._samples is not None:
            self._build_pixmaps()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        w, h = self.width(), self.height()

        painter.fillRect(0, 0, w, h, self._COLOR_BG)
        painter.setPen(QPen(self._COLOR_CENTER, 1))
        painter.drawLine(0, h // 2, w, h // 2)

        if self._loading:
            painter.setPen(QColor(160, 160, 160))
            painter.drawText(
                self.rect(), Qt.AlignmentFlag.AlignCenter, "波形を読み込み中…"
            )
            return

        if self._pixmap_unplayed is None or self._duration_ms == 0:
            return

        playhead_x = int(self._position_ms / self._duration_ms * w)

        # unplayed waveform
        painter.drawPixmap(0, 0, self._pixmap_unplayed)

        # played overlay (clip to left of playhead)
        if playhead_x > 0 and self._pixmap_played:
            painter.setClipRect(QRect(0, 0, playhead_x, h))
            painter.drawPixmap(0, 0, self._pixmap_played)
            painter.setClipping(False)

        # playhead
        painter.setPen(QPen(self._COLOR_PLAYHEAD, 1))
        painter.drawLine(playhead_x, 0, playhead_x, h)

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressing = True
            self.seek_requested.emit(self._ms_from_x(event.position().x()))

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._pressing:
            self.seek_requested.emit(self._ms_from_x(event.position().x()))

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressing = False

    def _ms_from_x(self, x: float) -> int:
        if self._duration_ms == 0 or self.width() == 0:
            return 0
        ratio = max(0.0, min(1.0, x / self.width()))
        return int(ratio * self._duration_ms)
