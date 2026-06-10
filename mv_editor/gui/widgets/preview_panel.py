from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QUrl, Signal, Slot
import math

from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRegion, QTransform
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoFrame, QVideoSink
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTabBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mv_editor.model.clip import ClipItem

_EXT_IMAGE = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"}


def _fmt_time(ms: int) -> str:
    ms = max(0, ms)
    m, s_ms = divmod(ms, 60_000)
    s, msec = divmod(s_ms, 1_000)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}.{msec:03d}"
    return f"{m:02d}:{s:02d}.{msec:03d}"


class _CanvasWidget(QWidget):
    """Preview canvas with drag-to-reposition and transform (scale / rotation) support.

    pos_x / pos_y are output-pixel coordinates with (0, 0) at the canvas centre.
    Right is positive X, up is positive Y (Y-up convention, opposite of screen coords).
    scale_x / scale_y are multipliers applied on top of the canvas-fit pixmap size.
    rotation is in degrees, applied around the media centre.
    """

    position_changed = Signal(float, float)   # pos_x, pos_y after drag

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(256, 144)
        self.setMouseTracking(True)
        self._pixmap: QPixmap | None = None
        self._pos_x: float = 0.0
        self._pos_y: float = 0.0
        self._scale_x: float = 1.0
        self._scale_y: float = 1.0
        self._rotation: float = 0.0
        self._opacity: float = 1.0
        self._dragging: bool = False
        self._drag_start: QPoint = QPoint()
        self._drag_start_pos: tuple[float, float] = (0.0, 0.0)
        self._media_aabb: QRectF = QRectF()   # axis-aligned bounding box (widget space)
        # background layers rendered below the main pixmap: list of
        # (QPixmap, pos_x, pos_y, scale_x, scale_y, rotation, opacity)
        self._bg_layers: list = []
        # foreground layers rendered ABOVE the main pixmap (for Z-order correction)
        self._fg_layers: list = []
        # output frame size for the red border guide
        self._output_w: int = 1920
        self._output_h: int = 1080
        # grid overlay
        self._show_grid: bool = False
        # safe margin overlay
        self._show_safe_margin: bool = False

    # ── Public API ────────────────────────────────────────────────────

    def set_pixmap(self, px: QPixmap | None) -> None:
        self._pixmap = px
        self.update()

    def set_bg_layers(self, layers: list) -> None:
        """Set background layers rendered below the main pixmap.

        Each item: (QPixmap, pos_x, pos_y, scale_x, scale_y, rotation, opacity).
        """
        self._bg_layers = list(layers)
        self.update()

    def set_fg_layers(self, layers: list) -> None:
        """Set foreground layers rendered above the main pixmap (maintains Z-order).

        Each item: (QPixmap, pos_x, pos_y, scale_x, scale_y, rotation, opacity).
        """
        self._fg_layers = list(layers)
        self.update()

    def set_output_size(self, width: int, height: int) -> None:
        self._output_w = width
        self._output_h = height
        self.update()

    def set_position(self, pos_x: float, pos_y: float) -> None:
        self._pos_x = pos_x
        self._pos_y = pos_y
        self.update()

    def set_transform(self, scale_x: float, scale_y: float, rotation: float) -> None:
        self._scale_x = scale_x
        self._scale_y = scale_y
        self._rotation = rotation
        self.update()

    def set_opacity(self, opacity: float) -> None:
        self._opacity = max(0.0, min(1.0, opacity))
        self.update()

    def media_size(self) -> tuple[float, float]:
        if self._pixmap is None or self._pixmap.isNull():
            return (0.0, 0.0)
        return (float(self._pixmap.width()), float(self._pixmap.height()))

    def clear(self) -> None:
        self._pixmap = None
        self._bg_layers = []
        self._fg_layers = []
        self._media_aabb = QRectF()
        self._pos_x = 0.0
        self._pos_y = 0.0
        self._scale_x = 1.0
        self._scale_y = 1.0
        self._rotation = 0.0
        self._opacity = 1.0
        self.update()

    def _output_rect(self) -> tuple[float, float, float, float]:
        """Return (fx, fy, fw, fh) — the letterboxed output area in widget pixels."""
        cw, ch = float(self.width()), float(self.height())
        if self._output_w <= 0 or self._output_h <= 0 or cw <= 0 or ch <= 0:
            return 0.0, 0.0, cw, ch
        out_ar = self._output_w / self._output_h
        can_ar = cw / ch
        if out_ar > can_ar:
            fw, fh = cw, cw / out_ar
        else:
            fw, fh = ch * out_ar, ch
        return (cw - fw) / 2.0, (ch - fh) / 2.0, fw, fh

    def set_show_grid(self, visible: bool) -> None:
        self._show_grid = visible
        self.update()

    def set_show_safe_margin(self, visible: bool) -> None:
        self._show_safe_margin = visible
        self.update()

    def output_area_size(self) -> QSize:
        """Return the pixel dimensions of the output area (red border) in widget coordinates."""
        _, _, fw, fh = self._output_rect()
        return QSize(max(1, int(fw)), max(1, int(fh)))

    def current_bg_layers(self) -> list:
        return list(self._bg_layers)

    # ── Rendering ─────────────────────────────────────────────────────

    def _build_transform_at(
        self, pw: float, ph: float,
        pos_x: float, pos_y: float,
        scale_x: float, scale_y: float,
        rotation: float,
    ) -> QTransform:
        fx, fy, fw, fh = self._output_rect()
        s = fw / self._output_w if self._output_w > 0 else 1.0
        cx = fx + fw / 2.0 + pos_x * s
        cy = fy + fh / 2.0 - pos_y * s   # Y-up: positive = up
        t = QTransform()
        t.translate(cx, cy)
        t.rotate(rotation)
        t.scale(scale_x, scale_y)
        t.translate(-pw / 2.0, -ph / 2.0)
        return t

    def _build_transform(self, pw: float, ph: float) -> QTransform:
        return self._build_transform_at(
            pw, ph,
            self._pos_x, self._pos_y,
            self._scale_x, self._scale_y,
            self._rotation,
        )

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        # Outside output area: dark gray to visually separate from canvas
        painter.fillRect(self.rect(), QColor(30, 30, 30))

        fx, fy, fw, fh = self._output_rect()
        # Inside output area: black canvas background
        painter.fillRect(int(fx), int(fy), int(fw), int(fh), QColor(0, 0, 0))

        # Clip all clip rendering strictly to the output area (red border)
        painter.setClipRect(QRect(int(fx), int(fy), int(fw), int(fh)))

        # Draw background layers (lower-track clips rendered below the main layer)
        for bg_px, bx, by, bsx, bsy, brot, bop in self._bg_layers:
            if bg_px is None or bg_px.isNull():
                continue
            bpw, bph = float(bg_px.width()), float(bg_px.height())
            bt = self._build_transform_at(bpw, bph, bx, by, bsx, bsy, brot)
            painter.save()
            painter.setTransform(bt)
            painter.setOpacity(bop)
            painter.drawPixmap(0, 0, bg_px)
            painter.restore()

        if self._pixmap is not None and not self._pixmap.isNull():
            pw = float(self._pixmap.width())
            ph = float(self._pixmap.height())
            t = self._build_transform(pw, ph)
            self._media_aabb = t.mapRect(QRectF(0, 0, pw, ph))

            painter.save()
            painter.setTransform(t)
            painter.setOpacity(self._opacity)
            painter.drawPixmap(0, 0, self._pixmap)
            if self._dragging:
                pen_w = 2.0 / max(abs(self._scale_x), 0.01)
                painter.setPen(QPen(QColor(100, 180, 255), pen_w, Qt.PenStyle.DashLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(0, 0, int(pw), int(ph))
            painter.restore()

        # Draw foreground layers (above the interactive pixmap, to maintain Z-order)
        for fg_px, fx2, fy2, fsx, fsy, frot, fop in self._fg_layers:
            if fg_px is None or fg_px.isNull():
                continue
            fpw, fph = float(fg_px.width()), float(fg_px.height())
            ft = self._build_transform_at(fpw, fph, fx2, fy2, fsx, fsy, frot)
            painter.save()
            painter.setTransform(ft)
            painter.setOpacity(fop)
            painter.drawPixmap(0, 0, fg_px)
            painter.restore()

        # Grid overlay (drawn inside output-area clip rect)
        if self._show_grid:
            self._draw_grid(painter, fx, fy, fw, fh)

        # Safe margin overlay (drawn inside output-area clip rect)
        if self._show_safe_margin:
            self._draw_safe_margin(painter, fx, fy, fw, fh)

        # UI overlays drawn outside the clip rect
        painter.setClipping(False)

        if self._pixmap is not None and not self._pixmap.isNull() and self._dragging:
            text = f"X: {int(self._pos_x):+d}px  Y: {int(self._pos_y):+d}px"
            fm = painter.fontMetrics()
            tw, th = fm.horizontalAdvance(text), fm.height()
            pad = 4
            tx = self.width() - tw - pad * 2 - 4
            ty = 4
            painter.fillRect(tx, ty, tw + pad * 2, th + pad * 2, QColor(0, 0, 0, 160))
            painter.setPen(QColor(200, 220, 255))
            painter.drawText(tx + pad, ty + pad + fm.ascent(), text)

        # Output frame border (always drawn last)
        self._draw_output_border(painter)

    def _draw_grid(self, painter: QPainter, fx: float, fy: float, fw: float, fh: float) -> None:
        divisions = 20
        for i in range(1, divisions):
            is_center = (i == divisions // 2)
            alpha = 120 if is_center else 45
            painter.setPen(QPen(QColor(255, 255, 255, alpha), 1))
            x = int(fx + fw * i / divisions)
            painter.drawLine(x, int(fy), x, int(fy + fh))
            y = int(fy + fh * i / divisions)
            painter.drawLine(int(fx), y, int(fx + fw), y)

    def _draw_safe_margin(self, painter: QPainter, fx: float, fy: float, fw: float, fh: float) -> None:
        # action safe 90%, title safe 80%
        for ratio, alpha in ((0.90, 90), (0.80, 140)):
            mw = fw * (1.0 - ratio) / 2.0
            mh = fh * (1.0 - ratio) / 2.0
            rx = int(fx + mw)
            ry = int(fy + mh)
            rw = int(fw - mw * 2)
            rh = int(fh - mh * 2)
            painter.setPen(QPen(QColor(255, 255, 255, alpha), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rx, ry, rw, rh)

        # center tick marks at each edge (10px inward)
        tick = 10
        cx = int(fx + fw / 2)
        cy = int(fy + fh / 2)
        painter.setPen(QPen(QColor(255, 255, 255, 160), 1))
        painter.drawLine(cx, int(fy),      cx, int(fy) + tick)       # top
        painter.drawLine(cx, int(fy + fh), cx, int(fy + fh) - tick)  # bottom
        painter.drawLine(int(fx),      cy, int(fx) + tick,      cy)  # left
        painter.drawLine(int(fx + fw), cy, int(fx + fw) - tick, cy)  # right

    def _draw_output_border(self, painter: QPainter) -> None:
        """Draw a red rectangle showing the output video aspect ratio."""
        fx, fy, fw, fh = self._output_rect()
        if fw <= 0 or fh <= 0:
            return
        painter.save()
        painter.setTransform(QTransform())
        painter.setOpacity(1.0)
        painter.setPen(QPen(QColor(210, 40, 40), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(int(fx), int(fy), int(fw), int(fh))
        painter.restore()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.update()

    # ── Mouse ─────────────────────────────────────────────────────────

    def _in_media(self, pos: QPoint) -> bool:
        if self._pixmap is None:
            return False
        return self._media_aabb.contains(float(pos.x()), float(pos.y()))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._in_media(event.pos()):
            self._dragging = True
            self._drag_start = event.pos()
            self._drag_start_pos = (self._pos_x, self._pos_y)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.update()

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            _, _, fw, _ = self._output_rect()
            if fw > 0:
                s = self._output_w / fw  # output pixels per red-border pixel (uniform)
                dx =  (event.pos().x() - self._drag_start.x()) * s
                dy = -(event.pos().y() - self._drag_start.y()) * s  # Y-up
                self._pos_x = self._drag_start_pos[0] + dx
                self._pos_y = self._drag_start_pos[1] + dy
                self.update()
        elif self._in_media(event.pos()):
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self.setCursor(
                Qt.CursorShape.OpenHandCursor if self._in_media(event.pos())
                else Qt.CursorShape.ArrowCursor
            )
            self.update()
            self.position_changed.emit(self._pos_x, self._pos_y)


class _AssetPreviewWidget(QWidget):
    """Standalone viewer for a single asset used in asset tabs."""

    playback_state_changed = Signal(QMediaPlayer.PlaybackState)

    def __init__(self, path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._path = path
        self._player: QMediaPlayer | None = None
        self._sink: QVideoSink | None = None
        self._orig_pixmap: QPixmap | None = None
        self._thumb_loaded = False
        self._user_playing = False

        self._display = QLabel()
        self._display.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._display.setStyleSheet("background-color: black;")
        self._display.setMinimumSize(160, 90)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._display)

        ext = Path(path).suffix.lower()
        if ext in _EXT_IMAGE:
            px = QPixmap(path)
            if not px.isNull():
                self._orig_pixmap = px
                self._scale_image()
        else:
            self._player = QMediaPlayer(self)
            audio_out = QAudioOutput(self)
            self._player.setAudioOutput(audio_out)
            audio_out.setMuted(True)
            self._sink = QVideoSink(self)
            self._player.setVideoOutput(self._sink)
            self._sink.videoFrameChanged.connect(self._on_frame)
            self._player.mediaStatusChanged.connect(self._on_status)
            self._player.playbackStateChanged.connect(self.playback_state_changed)
            self._player.setSource(QUrl.fromLocalFile(path))

    def is_video(self) -> bool:
        return self._player is not None

    def is_playing(self) -> bool:
        if self._player is None:
            return False
        return self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState

    def play(self) -> None:
        if self._player:
            self._user_playing = True
            self._player.play()

    def pause(self) -> None:
        if self._player:
            self._user_playing = False
            self._player.pause()

    def stop(self) -> None:
        if self._player:
            self._user_playing = False
            self._player.stop()
            self._player.setPosition(0)

    @Slot(QVideoFrame)
    def _on_frame(self, frame: QVideoFrame) -> None:
        img = frame.toImage()
        if img.isNull():
            return
        self._orig_pixmap = QPixmap.fromImage(img)
        self._scale_image()
        if not self._thumb_loaded:
            self._thumb_loaded = True
            if not self._user_playing and self._player:
                self._player.pause()

    @Slot(QMediaPlayer.MediaStatus)
    def _on_status(self, status: QMediaPlayer.MediaStatus) -> None:
        if status in (
            QMediaPlayer.MediaStatus.LoadedMedia,
            QMediaPlayer.MediaStatus.BufferedMedia,
        ):
            if self._player and not self._thumb_loaded and not self._user_playing:
                self._player.play()

    def _scale_image(self) -> None:
        if self._orig_pixmap is None:
            return
        self._display.setPixmap(
            self._orig_pixmap.scaled(
                self._display.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._scale_image()

    def cleanup(self) -> None:
        if self._player:
            self._player.stop()
            self._player.setSource(QUrl())


class PreviewPanel(QGroupBox):
    """Preview pane — tab 0: timeline edit preview; additional tabs: per-asset."""

    asset_playback_state_changed = Signal(QMediaPlayer.PlaybackState)
    tab_changed          = Signal(int)
    clip_position_dragged = Signal()
    play_pause_requested = Signal()
    stop_requested       = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("プレビュー", parent)

        self._player = QMediaPlayer(self)
        self._audio_out = QAudioOutput(self)
        self._player.setAudioOutput(self._audio_out)
        self._audio_out.setMuted(True)
        self._sink = QVideoSink(self)
        self._player.setVideoOutput(self._sink)

        self._canvas = _CanvasWidget()
        self._canvas.position_changed.connect(self._on_canvas_position_changed)

        self._info_label = QLabel("クリップなし")
        self._info_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._info_label.setStyleSheet("color: #888; font-size: 11px;")

        _btn_style = """
            QPushButton {
                font-size: 17px; border-radius: 22px;
                background: rgba(255,255,255,0.13); color: #ddd; border: none;
            }
            QPushButton:hover   { background: rgba(255,255,255,0.24); color: #fff; }
            QPushButton:pressed { background: rgba(255,255,255,0.07); }
            QPushButton:disabled{ color: #444; background: rgba(255,255,255,0.04); }
        """
        _grid_btn_style = """
            QPushButton {
                font-size: 14px; border-radius: 16px;
                background: rgba(255,255,255,0.08); color: #888; border: none;
            }
            QPushButton:hover   { background: rgba(255,255,255,0.20); color: #fff; }
            QPushButton:pressed { background: rgba(255,255,255,0.05); }
            QPushButton:checked { background: rgba(100,160,255,0.25); color: #88aaff; }
        """
        self._play_btn = QPushButton("▶")
        self._play_btn.setFixedSize(44, 44)
        self._play_btn.setEnabled(False)
        self._play_btn.setStyleSheet(_btn_style)
        self._play_btn.clicked.connect(self.play_pause_requested)

        self._stop_btn = QPushButton("⏹")
        self._stop_btn.setFixedSize(44, 44)
        self._stop_btn.setEnabled(False)
        self._stop_btn.setStyleSheet(_btn_style)
        self._stop_btn.clicked.connect(self.stop_requested)

        self._time_label = QLabel("--:--.--- / --:--.---")
        self._time_label.setStyleSheet(
            "color: #888; font-size: 11px;"
            "font-family: 'Menlo', 'Courier New', 'Courier', monospace;"
        )

        self._grid_btn = QPushButton("⊞")
        self._grid_btn.setFixedSize(32, 32)
        self._grid_btn.setCheckable(True)
        self._grid_btn.setStyleSheet(_grid_btn_style)
        self._grid_btn.toggled.connect(self._canvas.set_show_grid)

        self._safe_btn = QPushButton("⊡")
        self._safe_btn.setFixedSize(32, 32)
        self._safe_btn.setCheckable(True)
        self._safe_btn.setStyleSheet(_grid_btn_style)
        self._safe_btn.setToolTip("セーフマージン (アクション90% / タイトル80%)")
        self._safe_btn.toggled.connect(self._canvas.set_show_safe_margin)

        ctrl_row = QHBoxLayout()
        ctrl_row.setContentsMargins(0, 2, 0, 0)
        ctrl_row.addStretch()
        ctrl_row.addWidget(self._play_btn)
        ctrl_row.addSpacing(10)
        ctrl_row.addWidget(self._stop_btn)
        ctrl_row.addSpacing(16)
        ctrl_row.addWidget(self._time_label)
        ctrl_row.addStretch()
        ctrl_row.addWidget(self._grid_btn)
        ctrl_row.addSpacing(4)
        ctrl_row.addWidget(self._safe_btn)

        edit_widget = QWidget()
        edit_layout = QVBoxLayout(edit_widget)
        edit_layout.setContentsMargins(0, 4, 0, 0)
        edit_layout.setSpacing(4)
        edit_layout.addWidget(self._canvas, stretch=1)
        edit_layout.addLayout(ctrl_row)
        edit_layout.addWidget(self._info_label)

        self._tabs = QTabWidget()
        self._tabs.setTabsClosable(True)
        self._tabs.addTab(edit_widget, "プレビュー")
        self._tabs.tabBar().setTabButton(0, QTabBar.ButtonPosition.RightSide, None)
        self._tabs.tabBar().setTabButton(0, QTabBar.ButtonPosition.LeftSide, None)
        self._tabs.tabCloseRequested.connect(self._on_tab_close)
        self._tabs.currentChanged.connect(self.tab_changed)

        self._asset_tab_widgets: dict[str, _AssetPreviewWidget] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 16, 8, 8)
        root.addWidget(self._tabs)

        # State — active (top-track) clip
        self._clips: list[ClipItem] = []
        self._active_path: str | None = None
        self._active_clip: ClipItem | None = None
        self._orig_pixmap: QPixmap | None = None
        self._pending_pos: int = 0
        self._pending_play: bool = False
        self._video_loading: bool = False
        self._active_effects: list[str] = []
        self._clip_progress: float = 0.0
        # State — base (lowest-track) clip used for background layer
        self._player_is_base: bool = False   # True = player serves background layer
        self._base_clip: ClipItem | None = None
        self._base_path: str | None = None
        self._base_raw_px: QPixmap | None = None
        self._base_effects: list[str] = []
        self._base_progress: float = 0.0

        self._sink.videoFrameChanged.connect(self._on_video_frame)
        self._player.mediaStatusChanged.connect(self._on_media_status)
        self._player.errorOccurred.connect(self._on_error)

        self._last_audio_pos_ms: int = 0
        self._last_is_playing: bool = False
        self._last_raw_frame_px: QPixmap | None = None
        self._audio_analysis = None  # AudioAnalysisData | None
        self._drag_target_clip: ClipItem | None = None  # clip selected by timeline double-click
        self._audio_duration_ms: int = 0

    # ── Public API ────────────────────────────────────────────────────

    def set_selected_clip(self, clip: ClipItem | None) -> None:
        """Set the drag target to the clip double-clicked in the timeline."""
        self._drag_target_clip = clip
        if clip is None:
            return
        if clip is self._active_clip:
            # Active clip selected: rebuild bg_layers (restores previously-excluded lower clips),
            # then force-restore active clip's pixmap (may have been overridden by prior drag target)
            self.update_position(self._last_audio_pos_ms, self._last_is_playing)
            self._canvas.set_fg_layers([])
            prog = max(0.0, min(1.0, (
                self._last_audio_pos_ms - clip.timeline_ms
            ) / max(1, clip.duration_ms)))
            if clip.clip_type == "text":
                self._render_text_clip(clip, prog)
            elif clip.clip_type == "visualizer":
                self._render_visualizer_clip(clip, prog)
            elif self._last_raw_frame_px is not None:
                self._apply_video_with_effects()
            else:
                self._apply_image_with_effects()
            pos_x, pos_y, sx, sy, rot, op = self._get_effective_props(clip, prog)
            self._canvas.set_position(pos_x, pos_y)
            self._canvas.set_transform(sx, sy, rot)
            self._canvas.set_opacity(op)
        else:
            # Lower-layer clip selected: re-render bg layers, then override canvas with target
            self.update_position(self._last_audio_pos_ms, self._last_is_playing)
            self._apply_drag_target_to_canvas()

    def _apply_canvas_transform(self, clip: ClipItem, clip_progress: float) -> None:
        """Set canvas position/transform to drag target when active, otherwise to the given clip."""
        tgt = self._drag_target_clip
        if tgt is not None and tgt.timeline_ms <= self._last_audio_pos_ms < tgt.end_ms:
            prog = max(0.0, min(1.0, (
                self._last_audio_pos_ms - tgt.timeline_ms
            ) / max(1, tgt.duration_ms)))
            pos_x, pos_y, sx, sy, rot, op = self._get_effective_props(tgt, prog)
            if tgt is not clip:
                tgt_px = self._make_lower_clip_pixmap(tgt, prog)
                if tgt_px is not None and not tgt_px.isNull():
                    self._canvas.set_pixmap(tgt_px)
                self._rebuild_fg_layers_above(tgt)
        else:
            pos_x, pos_y, sx, sy, rot, op = self._get_effective_props(clip, clip_progress)
        self._canvas.set_position(pos_x, pos_y)
        self._canvas.set_transform(sx, sy, rot)
        self._canvas.set_opacity(op)

    def _get_effective_props(self, clip: ClipItem, progress: float):
        """Return (pos_x, pos_y, scale_x, scale_y, rotation, opacity) with clip_keyframes applied."""
        if not clip.clip_keyframes:
            return clip.pos_x, clip.pos_y, clip.scale_x, clip.scale_y, clip.rotation, clip.opacity
        from mv_editor.video.effects import interpolate_keyframes
        kf = clip.clip_keyframes
        def _kf(key, default):
            lst = kf.get(key, [])
            return interpolate_keyframes(lst, progress) if lst else default
        return (
            _kf("pos_x",    clip.pos_x),
            _kf("pos_y",    clip.pos_y),
            _kf("scale_x",  clip.scale_x),
            _kf("scale_y",  clip.scale_y),
            _kf("rotation", clip.rotation),
            _kf("opacity",  clip.opacity),
        )

    def _get_effective_font_size(self, clip: ClipItem, progress: float) -> float:
        kf = clip.clip_keyframes.get("font_size", [])
        if kf:
            from mv_editor.video.effects import interpolate_keyframes
            return interpolate_keyframes(kf, progress)
        return clip.font_size

    def _get_pixmap_for_clip_in_layer(self, clip: ClipItem, prog: float) -> QPixmap | None:
        """Return a rendered pixmap for any clip type (including video via cached frame)."""
        px = self._make_lower_clip_pixmap(clip, prog)
        if px is None and clip is self._active_clip and self._last_raw_frame_px is not None:
            px = self._last_raw_frame_px
            if self._active_effects:
                from mv_editor.video.effects import apply_effects
                px = apply_effects(px, self._active_effects, self._clip_progress,
                                   clip.effect_params, clip.effect_keyframes,
                                   clip_duration_ms=clip.duration_ms,
                                   clip_timeline_ms=clip.timeline_ms,
                                   audio_data=self._audio_analysis)
        return px

    def _rebuild_fg_layers_above(self, tgt: "ClipItem") -> None:
        """Build fg_layers for all active clips with a higher track/z-order than tgt."""
        audio_pos = self._last_audio_pos_ms
        tgt_key = (tgt.track, self._CLIP_Z_ORDER.get(tgt.clip_type, 0))
        above = sorted(
            [c for c in self._clips
             if not c.muted
             and c.timeline_ms <= audio_pos < c.end_ms
             and (c.track, self._CLIP_Z_ORDER.get(c.clip_type, 0)) > tgt_key],
            key=lambda c: (c.track, self._CLIP_Z_ORDER.get(c.clip_type, 0)),
        )
        fg = []
        for c in above:
            cprog = max(0.0, min(1.0, (audio_pos - c.timeline_ms) / max(1, c.duration_ms)))
            cpx = self._get_pixmap_for_clip_in_layer(c, cprog)
            if cpx is not None and not cpx.isNull():
                cx, cy, csx, csy, crot, cop = self._get_effective_props(c, cprog)
                fg.append((cpx, cx, cy, csx, csy, crot, cop))
        self._canvas.set_fg_layers(fg)

    def _apply_drag_target_to_canvas(self) -> None:
        """Override canvas pixmap and position with the drag-target clip when it's a lower clip."""
        tgt = self._drag_target_clip
        if tgt is None or tgt is self._active_clip:
            self._canvas.set_fg_layers([])
            return
        if not (tgt.timeline_ms <= self._last_audio_pos_ms < tgt.end_ms):
            self._canvas.set_fg_layers([])
            return
        prog = max(0.0, min(1.0, (
            self._last_audio_pos_ms - tgt.timeline_ms
        ) / max(1, tgt.duration_ms)))
        tgt_px = self._make_lower_clip_pixmap(tgt, prog)
        if tgt_px is not None and not tgt_px.isNull():
            self._canvas.set_pixmap(tgt_px)
        pos_x, pos_y, sx, sy, rot, op = self._get_effective_props(tgt, prog)
        self._canvas.set_position(pos_x, pos_y)
        self._canvas.set_transform(sx, sy, rot)
        self._canvas.set_opacity(op)
        self._rebuild_fg_layers_above(tgt)

    def _preview_scale(self) -> float:
        """Scale factor: output pixels → preview widget pixels."""
        _, _, fw, _ = self._canvas._output_rect()
        ow = float(self._canvas._output_w)
        return fw / ow if ow > 0 and fw > 1 else 1.0

    def _render_text_clip(self, clip: ClipItem, clip_progress: float) -> None:
        """Build text pixmap, apply effects if any, then set on canvas."""
        fs = self._get_effective_font_size(clip, clip_progress)
        px = self._make_text_pixmap(clip, fs)
        if clip.effects:
            from mv_editor.video.effects import apply_effects
            px = apply_effects(px, clip.effects, clip_progress,
                               clip.effect_params, clip.effect_keyframes,
                               clip_duration_ms=clip.duration_ms,
                               clip_timeline_ms=clip.timeline_ms,
                               audio_data=self._audio_analysis)
        self._canvas.set_pixmap(px)

    def _make_lower_clip_pixmap(self, clip: ClipItem, progress: float) -> QPixmap | None:
        """Return a pixmap for a non-top (background/middle) clip (text/viz/image only)."""
        if clip.clip_type == "text":
            fs = self._get_effective_font_size(clip, progress)
            px = self._make_text_pixmap(clip, fs)
            if clip.effects:
                from mv_editor.video.effects import apply_effects
                px = apply_effects(px, clip.effects, progress,
                                   clip.effect_params, clip.effect_keyframes,
                                   clip_duration_ms=clip.duration_ms,
                                   clip_timeline_ms=clip.timeline_ms,
                                   audio_data=self._audio_analysis)
            return px
        if clip.clip_type == "visualizer":
            px = self._make_visualizer_pixmap(clip, progress)
            if clip.effects:
                from mv_editor.video.effects import apply_effects
                px = apply_effects(px, clip.effects, progress,
                                   clip.effect_params, clip.effect_keyframes,
                                   clip_duration_ms=clip.duration_ms,
                                   clip_timeline_ms=clip.timeline_ms,
                                   audio_data=self._audio_analysis)
            return self._apply_all_borders(px, clip)
        if Path(clip.path).suffix.lower() in _EXT_IMAGE:
            px = QPixmap(clip.path)
            if not px.isNull():
                px = px.scaled(self._canvas.output_area_size(),
                               Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
                if clip.effects:
                    from mv_editor.video.effects import apply_effects
                    px = apply_effects(px, clip.effects, progress,
                                       clip.effect_params, clip.effect_keyframes,
                                       clip_duration_ms=clip.duration_ms,
                                       clip_timeline_ms=clip.timeline_ms,
                                       audio_data=self._audio_analysis)
                px = self._apply_all_borders(px, clip)
            return px
        return None  # video clips need the player; skip here

    def _make_visualizer_pixmap(self, clip: ClipItem, clip_progress: float) -> QPixmap:
        from mv_editor.video.effects import render_visualizer_clip
        sz = self._canvas.output_area_size()
        w, h = sz.width(), sz.height()
        if w <= 0 or h <= 0:
            return QPixmap()
        viz_params = clip.effect_params.get("visualizer", {})
        return render_visualizer_clip(
            w, h, clip_progress,
            viz_params,
            clip_duration_ms=clip.duration_ms,
            clip_timeline_ms=clip.timeline_ms,
            audio_data=self._audio_analysis,
        )

    def _render_visualizer_clip(self, clip: ClipItem, clip_progress: float) -> None:
        px = self._make_visualizer_pixmap(clip, clip_progress)
        if clip.effects:
            from mv_editor.video.effects import apply_effects
            px = apply_effects(px, clip.effects, clip_progress,
                               clip.effect_params, clip.effect_keyframes,
                               clip_duration_ms=clip.duration_ms,
                               clip_timeline_ms=clip.timeline_ms,
                               audio_data=self._audio_analysis)
        px = self._apply_all_borders(px, clip)
        self._canvas.set_pixmap(px)

    def _make_border_gradient(self, clip: ClipItem, W: int, H: int, prefix: str = 'border') -> QLinearGradient:
        bc1 = getattr(clip, f'{prefix}_color', (255, 255, 255, 255))
        bc2 = getattr(clip, f'{prefix}_color2', (255, 255, 255, 255))
        bc3 = getattr(clip, f'{prefix}_color3', (255, 255, 255, 255))
        cnt = int(getattr(clip, f'{prefix}_color_count', 2))
        p1  = float(getattr(clip, f'{prefix}_color1_pos', 0.0))
        p2  = float(getattr(clip, f'{prefix}_color2_pos', 1.0))
        p3  = float(getattr(clip, f'{prefix}_color3_pos', 1.0))
        angle = float(getattr(clip, f'{prefix}_diagonal_angle', 45.0))
        grad  = getattr(clip, f'{prefix}_gradient', 'none')
        if grad == 'horizontal':
            g = QLinearGradient(0, 0, W, 0)
        elif grad == 'vertical':
            g = QLinearGradient(0, 0, 0, H)
        else:
            theta = math.radians(angle)
            cx, cy = W / 2.0, H / 2.0
            length = abs(W * math.cos(theta)) + abs(H * math.sin(theta))
            g = QLinearGradient(
                cx - math.cos(theta) * length / 2, cy - math.sin(theta) * length / 2,
                cx + math.cos(theta) * length / 2, cy + math.sin(theta) * length / 2,
            )
        g.setColorAt(p1, QColor(*bc1))
        g.setColorAt(p2, QColor(*bc2))
        if cnt >= 3:
            g.setColorAt(p3, QColor(*bc3))
        return g

    def _apply_clip_border(self, px: QPixmap, clip: ClipItem, prefix: str = 'border') -> QPixmap:
        """Expand pixmap canvas and draw a rectangular border ring for image/video clips."""
        if not getattr(clip, f'{prefix}_enabled', False):
            return px
        s  = self._preview_scale()
        bw = max(1, int(float(getattr(clip, f'{prefix}_width', 4.0)) * s))
        W  = px.width()  + 2 * bw
        H  = px.height() + 2 * bw
        result = QPixmap(W, H)
        result.fill(QColor(0, 0, 0, 0))
        p = QPainter(result)
        # Draw border fill in the outer ring only
        ring = QRegion(0, 0, W, H).subtracted(QRegion(bw, bw, px.width(), px.height()))
        p.setClipRegion(ring)
        grad = getattr(clip, f'{prefix}_gradient', 'none')
        if grad == 'none':
            p.fillRect(0, 0, W, H, QColor(*getattr(clip, f'{prefix}_color', (255, 255, 255, 255))))
        else:
            p.fillRect(0, 0, W, H, QBrush(self._make_border_gradient(clip, W, H, prefix)))
        p.setClipping(False)
        # Draw original content on top
        p.drawPixmap(bw, bw, px)
        p.end()
        return result

    def _apply_all_borders(self, px: QPixmap, clip: ClipItem) -> QPixmap:
        """Apply both border layers: border1 (inner) then border2 (outer)."""
        px = self._apply_clip_border(px, clip, 'border')
        px = self._apply_clip_border(px, clip, 'border2')
        return px

    def _make_text_pixmap(self, clip: ClipItem, font_size: float) -> QPixmap:
        s = self._preview_scale()
        text = clip.text_content.strip() or "テキスト"
        font = QFont(clip.font_family)
        font.setPixelSize(max(4, int(font_size * s)))
        font.setBold(clip.text_bold)
        font.setItalic(clip.text_italic)
        font.setUnderline(clip.text_underline)
        tc  = clip.text_color
        bgc = clip.text_bg_color
        fm = QFontMetrics(font)
        br = fm.boundingRect(text)
        w = max(4, br.width() + 12)
        h = max(4, fm.height() + 8)

        # Border padding: expand canvas to fit both border strokes
        border1_enabled = getattr(clip, 'border_enabled', False)
        bw1 = max(1, int(float(getattr(clip, 'border_width', 4.0)) * s)) if border1_enabled else 0
        border2_enabled = getattr(clip, 'border2_enabled', False)
        bw2 = max(1, int(float(getattr(clip, 'border2_width', 4.0)) * s)) if border2_enabled else 0
        pad = bw1 + bw2
        W = w + 2 * pad
        H = h + 2 * pad
        inner = QRect(pad, pad, w, h)

        _FMT = QImage.Format.Format_ARGB32_Premultiplied
        img = QImage(W, H, _FMT)
        img.fill(QColor(0, 0, 0, 0))
        p = QPainter(img)

        def _make_grad(direction, c1, c2, c3, count, p1, p2, p3, angle=45.0):
            if direction == "diagonal":
                theta = math.radians(angle)
                cx, cy = w / 2, h / 2
                cos_t, sin_t = math.cos(theta), math.sin(theta)
                length = abs(w * cos_t) + abs(h * sin_t)
                x1, y1 = cx - cos_t * length / 2, cy - sin_t * length / 2
                x2, y2 = cx + cos_t * length / 2, cy + sin_t * length / 2
                g = QLinearGradient(pad + x1, pad + y1, pad + x2, pad + y2)
            elif direction == "horizontal":
                g = QLinearGradient(pad, 0, pad + w, 0)
            else:  # vertical
                g = QLinearGradient(0, pad, 0, pad + h)
            g.setColorAt(p1, QColor(*c1))
            g.setColorAt(p2, QColor(*c2))
            if count >= 3:
                g.setColorAt(p3, QColor(*c3))
            return g

        # Background
        bg_grad = getattr(clip, "text_bg_gradient", "none")
        if bg_grad != "none":
            lg = _make_grad(
                bg_grad, bgc,
                getattr(clip, "text_bg_color2", (0, 0, 0, 255)),
                getattr(clip, "text_bg_color3", (0, 0, 0, 255)),
                int(getattr(clip, "text_bg_color_count", 2)),
                float(getattr(clip, "text_bg_color1_pos", 0.0)),
                float(getattr(clip, "text_bg_color2_pos", 1.0)),
                float(getattr(clip, "text_bg_color3_pos", 1.0)),
                angle=float(getattr(clip, "text_bg_diagonal_angle", 45.0)),
            )
            p.fillRect(inner, QBrush(lg))
        elif bgc[3] > 0:
            p.fillRect(inner, QColor(bgc[0], bgc[1], bgc[2], bgc[3]))

        p.setFont(font)

        # Border strokes (drawn before fill; outer first, then inner, then text covers center)
        if (border1_enabled and bw1 > 0) or (border2_enabled and bw2 > 0):
            path = QPainterPath()
            adv = fm.horizontalAdvance(text)
            tx  = (W - adv) / 2.0
            ty  = pad + (h - fm.height()) / 2.0 + fm.ascent()
            path.addText(tx, ty, font, text)
            # Draw border2 (outer) first — stroke width = (bw1+bw2)*2 so outer bw2 px are visible
            if border2_enabled and bw2 > 0:
                bc2   = getattr(clip, 'border2_color', (255, 255, 255, 255))
                bgrad2 = getattr(clip, 'border2_gradient', 'none')
                brush2 = QBrush(QColor(*bc2)) if bgrad2 == 'none' else QBrush(self._make_border_gradient(clip, W, H, 'border2'))
                pen2 = QPen(brush2, float(bw1 + bw2) * 2.0)
                pen2.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                pen2.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.strokePath(path, pen2)
            # Draw border1 (inner) next — stroke width = bw1*2 so inner bw1 px (adjacent to text) are visible
            if border1_enabled and bw1 > 0:
                bc1   = getattr(clip, 'border_color', (255, 255, 255, 255))
                bgrad1 = getattr(clip, 'border_gradient', 'none')
                brush1 = QBrush(QColor(*bc1)) if bgrad1 == 'none' else QBrush(self._make_border_gradient(clip, W, H, 'border'))
                pen1 = QPen(brush1, float(bw1) * 2.0)
                pen1.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                pen1.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.strokePath(path, pen1)

        # Text color
        tc_grad = getattr(clip, "text_gradient", "none")
        if tc_grad == "none":
            p.setPen(QColor(tc[0], tc[1], tc[2], tc[3]))
            p.drawText(inner, Qt.AlignmentFlag.AlignCenter, text)
        else:
            tmp = QImage(W, H, _FMT)
            tmp.fill(QColor(0, 0, 0, 0))
            ptmp = QPainter(tmp)
            ptmp.setFont(font)
            ptmp.setPen(QColor(255, 255, 255, 255))
            ptmp.drawText(inner, Qt.AlignmentFlag.AlignCenter, text)
            ptmp.end()

            grad_img = QImage(W, H, _FMT)
            grad_img.fill(QColor(0, 0, 0, 0))
            pg = QPainter(grad_img)
            lg = _make_grad(
                tc_grad, tc,
                getattr(clip, "text_color2", (255, 255, 255, 255)),
                getattr(clip, "text_color3", (255, 255, 255, 255)),
                int(getattr(clip, "text_color_count", 2)),
                float(getattr(clip, "text_color1_pos", 0.0)),
                float(getattr(clip, "text_color2_pos", 1.0)),
                float(getattr(clip, "text_color3_pos", 1.0)),
                angle=float(getattr(clip, "text_diagonal_angle", 45.0)),
            )
            pg.fillRect(grad_img.rect(), QBrush(lg))
            pg.end()

            pm = QPainter(grad_img)
            pm.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            pm.drawImage(0, 0, tmp)
            pm.end()

            p.drawImage(0, 0, grad_img)

        p.end()
        return QPixmap.fromImage(img)

    def _re_render_at_current_size(self) -> None:
        """Re-render active and base clips when preview size or output size changes."""
        if self._active_clip and self._active_clip.clip_type == "visualizer":
            self._render_visualizer_clip(self._active_clip, self._clip_progress)
        elif self._active_clip and self._active_clip.clip_type == "text":
            self._render_text_clip(self._active_clip, self._clip_progress)
        else:
            self._apply_image_with_effects()
        if not self._player_is_base:
            base = self._base_clip
            if base and base.clip_type == "visualizer":
                px = self._make_visualizer_pixmap(base, self._base_progress)
                if not px.isNull():
                    pos_x, pos_y, sx, sy, rot, op = self._get_effective_props(base, self._base_progress)
                    self._canvas.set_bg_layers([(px, pos_x, pos_y, sx, sy, rot, op)])
            elif base and base.clip_type == "text":
                fs = self._get_effective_font_size(base, self._base_progress)
                px = self._make_text_pixmap(base, fs)
                if base.effects:
                    from mv_editor.video.effects import apply_effects
                    px = apply_effects(px, base.effects, self._base_progress,
                                       base.effect_params, base.effect_keyframes,
                                       clip_duration_ms=base.duration_ms,
                                       clip_timeline_ms=base.timeline_ms,
                                       audio_data=self._audio_analysis)
                pos_x, pos_y, sx, sy, rot, op = self._get_effective_props(base, self._base_progress)
                self._canvas.set_bg_layers([(px, pos_x, pos_y, sx, sy, rot, op)])
            else:
                self._apply_base_image_with_effects()
        self._apply_drag_target_to_canvas()

    def set_output_size(self, width: int, height: int) -> None:
        self._canvas.set_output_size(width, height)
        self._re_render_at_current_size()

    def set_audio_duration(self, ms: int) -> None:
        self._audio_duration_ms = ms
        self._time_label.setText(
            f"{_fmt_time(self._last_audio_pos_ms)} / {_fmt_time(ms)}"
        )

    def set_playing(self, playing: bool) -> None:
        self._play_btn.setText("⏸" if playing else "▶")

    def set_play_enabled(self, enabled: bool) -> None:
        self._play_btn.setEnabled(enabled)

    def set_stop_enabled(self, enabled: bool) -> None:
        self._stop_btn.setEnabled(enabled)

    def set_audio_analysis(self, data) -> None:
        self._audio_analysis = data

    def set_clips(self, clips: list[ClipItem]) -> None:
        self._clips = list(clips)
        # Clear drag target if its clip was removed
        if self._drag_target_clip is not None and not any(
            c is self._drag_target_clip for c in self._clips
        ):
            self._drag_target_clip = None
        self.update_position(self._last_audio_pos_ms, self._last_is_playing)

    # Z-order within same track: media < visualizer < text
    _CLIP_Z_ORDER: dict[str, int] = {"media": 0, "visualizer": 1, "text": 2}

    def update_position(self, audio_pos_ms: int, is_playing: bool) -> None:
        self._last_audio_pos_ms = audio_pos_ms
        self._last_is_playing = is_playing
        if self._audio_duration_ms > 0:
            self._time_label.setText(
                f"{_fmt_time(audio_pos_ms)} / {_fmt_time(self._audio_duration_ms)}"
            )

        # All active non-muted clips sorted lowest→highest visual layer
        # Within the same track, type z-order ensures text > visualizer > media
        active_clips = sorted(
            [c for c in self._clips if c.timeline_ms <= audio_pos_ms < c.end_ms and not c.muted],
            key=lambda c: (c.track, self._CLIP_Z_ORDER.get(c.clip_type, 0)),
        )

        if not active_clips:
            if self._active_path is not None or self._base_path is not None:
                self._active_path = None
                self._active_clip = None
                self._base_path = None
                self._base_clip = None
                self._base_raw_px = None
                self._orig_pixmap = None
                self._last_raw_frame_px = None
                self._video_loading = False
                self._active_effects = []
                self._clip_progress = 0.0
                self._player.stop()
                self._player.setSource(QUrl())
                self._player_is_base = False
                self._canvas.clear()
                self._info_label.setText("クリップなし")
            return

        # top = interactable (highest track), base = background (lowest track)
        top   = active_clips[-1]
        base  = active_clips[0]

        # ── Background layers (when 2+ clips active) ─────────────────
        if len(active_clips) >= 2:
            self._update_base_layer(base, audio_pos_ms, is_playing)
            # If base is the drag target, remove it from bg_layers (shown as canvas pixmap)
            if base is self._drag_target_clip:
                self._canvas.set_bg_layers([])
            # Render middle clips (between base and top) for text/viz/image
            if len(active_clips) > 2:
                middle = active_clips[1:-1]
                extra = []
                for mc in middle:
                    if mc is self._drag_target_clip:
                        continue  # shown as canvas pixmap via _apply_drag_target_to_canvas
                    prog = (audio_pos_ms - mc.timeline_ms) / max(1, mc.duration_ms)
                    px = self._make_lower_clip_pixmap(mc, prog)
                    if px is not None and not px.isNull():
                        mx, my, msx, msy, mrot, mop = self._get_effective_props(mc, prog)
                        extra.append((px, mx, my, msx, msy, mrot, mop))
                if extra:
                    combined = self._canvas.current_bg_layers() + extra
                    self._canvas.set_bg_layers(combined)
        else:
            # Single clip: release player from base role if needed
            if self._player_is_base:
                self._player.stop()
                self._player.setSource(QUrl())
                self._video_loading = False
                self._player_is_base = False
            self._base_clip = None
            self._base_path = None
            self._canvas.set_bg_layers([])

        # ── Active (top) clip ─────────────────────────────────────────
        active = top
        clip_progress = (audio_pos_ms - active.timeline_ms) / max(1, active.duration_ms)
        video_pos = active.source_in_ms + (audio_pos_ms - active.timeline_ms)
        is_text  = active.clip_type == "text"
        is_viz   = active.clip_type == "visualizer"
        is_image = (not is_text and not is_viz) and Path(active.path).suffix.lower() in _EXT_IMAGE

        if active.path != self._active_path:
            self._active_path = active.path
            self._active_clip = active
            self._active_effects = list(active.effects)
            self._clip_progress = clip_progress
            self._apply_canvas_transform(active, clip_progress)

            if is_text:
                # Stop player only when it's not managing the base layer
                if not self._player_is_base:
                    self._player.stop()
                    self._player.setSource(QUrl())
                    self._video_loading = False
                self._orig_pixmap = None
                self._render_text_clip(active, clip_progress)
                self._info_label.setText(active.text_content or "テキスト")
            elif is_viz:
                if not self._player_is_base:
                    self._player.stop()
                    self._player.setSource(QUrl())
                    self._video_loading = False
                self._orig_pixmap = None
                self._render_visualizer_clip(active, clip_progress)
                self._info_label.setText("ビジュアライザ")
            elif is_image:
                self._info_label.setText(Path(active.path).name)
                self._video_loading = False
                if not self._player_is_base:
                    self._player.stop()
                    self._player.setSource(QUrl())
                self._load_image(active.path)
            else:
                self._info_label.setText(Path(active.path).name)
                self._orig_pixmap = None
                self._last_raw_frame_px = None
                if not self._player_is_base:
                    self._pending_pos = video_pos
                    self._pending_play = is_playing
                    self._video_loading = True
                    self._player.setPlaybackRate(active.speed)
                    self._player.setSource(QUrl.fromLocalFile(active.path))
        else:
            prev_effects = self._active_effects
            self._active_clip = active
            self._active_effects = list(active.effects)
            self._clip_progress = clip_progress

            if is_text:
                self._render_text_clip(active, clip_progress)
                self._apply_canvas_transform(active, clip_progress)
                return

            if is_viz:
                self._render_visualizer_clip(active, clip_progress)
                self._apply_canvas_transform(active, clip_progress)
                return

            if active.clip_keyframes:
                self._apply_canvas_transform(active, clip_progress)

            if is_image:
                from mv_editor.video.effects import is_dynamic
                effects_changed = prev_effects != self._active_effects
                if (effects_changed or is_dynamic(self._active_effects)) and self._orig_pixmap is not None:
                    self._apply_image_with_effects()
                return

            # video — only manage playback when player is not on base
            if self._player_is_base:
                return
            effects_changed = prev_effects != self._active_effects
            if effects_changed:
                self._active_effects = list(active.effects)
                self._apply_video_with_effects()

            self._pending_pos = video_pos
            self._pending_play = is_playing
            if self._video_loading:
                return
            if abs(video_pos - self._player.position()) > 500:
                self._player.setPosition(video_pos)
            state = self._player.playbackState()
            if is_playing and state != QMediaPlayer.PlaybackState.PlayingState:
                self._player.play()
            elif not is_playing and state == QMediaPlayer.PlaybackState.PlayingState:
                self._player.pause()

    def _update_base_layer(self, base: ClipItem, audio_pos_ms: int, is_playing: bool) -> None:
        """Manage the background layer for the lowest-track active clip."""
        base_progress = (audio_pos_ms - base.timeline_ms) / max(1, base.duration_ms)
        base_video_pos = base.source_in_ms + (audio_pos_ms - base.timeline_ms)
        is_text  = base.clip_type == "text"
        is_viz   = base.clip_type == "visualizer"
        is_image = (not is_text and not is_viz) and Path(base.path).suffix.lower() in _EXT_IMAGE
        is_video = not is_text and not is_image and not is_viz

        if base.path != self._base_path:
            # New base clip — stop player if it was on previous base
            if self._player_is_base:
                self._player.stop()
                self._player.setSource(QUrl())
                self._video_loading = False
            self._base_path = base.path
            self._base_clip = base
            self._base_effects = list(base.effects)
            self._base_progress = base_progress

            if is_text:
                self._player_is_base = False
                fs = self._get_effective_font_size(base, base_progress)
                px = self._make_text_pixmap(base, fs)
                if base.effects:
                    from mv_editor.video.effects import apply_effects
                    px = apply_effects(px, base.effects, base_progress,
                                       base.effect_params, base.effect_keyframes,
                                       clip_duration_ms=base.duration_ms,
                                       clip_timeline_ms=base.timeline_ms,
                                       audio_data=self._audio_analysis)
                pos_x, pos_y, sx, sy, rot, op = self._get_effective_props(base, base_progress)
                self._canvas.set_bg_layers([(px, pos_x, pos_y, sx, sy, rot, op)])
            elif is_viz:
                self._player_is_base = False
                px = self._make_visualizer_pixmap(base, base_progress)
                if base.effects:
                    from mv_editor.video.effects import apply_effects
                    px = apply_effects(px, base.effects, base_progress,
                                       base.effect_params, base.effect_keyframes,
                                       clip_duration_ms=base.duration_ms,
                                       clip_timeline_ms=base.timeline_ms,
                                       audio_data=self._audio_analysis)
                pos_x, pos_y, sx, sy, rot, op = self._get_effective_props(base, base_progress)
                self._canvas.set_bg_layers([(px, pos_x, pos_y, sx, sy, rot, op)])
            elif is_image:
                self._player_is_base = False
                self._base_raw_px = None
                px = QPixmap(base.path)
                if not px.isNull():
                    px = px.scaled(self._canvas.output_area_size(),
                                   Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
                    if base.effects:
                        from mv_editor.video.effects import apply_effects
                        px = apply_effects(px, base.effects, base_progress,
                                           base.effect_params, base.effect_keyframes,
                                           clip_duration_ms=base.duration_ms,
                                           clip_timeline_ms=base.timeline_ms,
                                           audio_data=self._audio_analysis)
                    pos_x, pos_y, sx, sy, rot, op = self._get_effective_props(base, base_progress)
                    self._canvas.set_bg_layers([(px, pos_x, pos_y, sx, sy, rot, op)])
            else:
                self._player_is_base = True
                self._base_raw_px = None
                self._pending_pos = base_video_pos
                self._pending_play = is_playing
                self._video_loading = True
                self._player.setPlaybackRate(base.speed)
                self._player.setSource(QUrl.fromLocalFile(base.path))
        else:
            # Same base clip — update progress/effects/playback
            prev_base_effects = self._base_effects
            self._base_clip = base
            self._base_effects = list(base.effects)
            self._base_progress = base_progress

            if is_text:
                fs = self._get_effective_font_size(base, base_progress)
                px = self._make_text_pixmap(base, fs)
                if base.effects:
                    from mv_editor.video.effects import apply_effects
                    px = apply_effects(px, base.effects, base_progress,
                                       base.effect_params, base.effect_keyframes,
                                       clip_duration_ms=base.duration_ms,
                                       clip_timeline_ms=base.timeline_ms,
                                       audio_data=self._audio_analysis)
                pos_x, pos_y, sx, sy, rot, op = self._get_effective_props(base, base_progress)
                self._canvas.set_bg_layers([(px, pos_x, pos_y, sx, sy, rot, op)])
            elif is_viz:
                px = self._make_visualizer_pixmap(base, base_progress)
                if base.effects:
                    from mv_editor.video.effects import apply_effects
                    px = apply_effects(px, base.effects, base_progress,
                                       base.effect_params, base.effect_keyframes,
                                       clip_duration_ms=base.duration_ms,
                                       clip_timeline_ms=base.timeline_ms,
                                       audio_data=self._audio_analysis)
                pos_x, pos_y, sx, sy, rot, op = self._get_effective_props(base, base_progress)
                self._canvas.set_bg_layers([(px, pos_x, pos_y, sx, sy, rot, op)])
            elif is_image:
                from mv_editor.video.effects import is_dynamic
                effects_changed = prev_base_effects != self._base_effects
                if effects_changed or is_dynamic(self._base_effects):
                    self._apply_base_image_with_effects()
                else:
                    # Always refresh props: scale/pos/rotation/opacity may have changed without keyframes
                    existing = self._canvas.current_bg_layers()
                    if existing:
                        base_px = existing[0][0]
                        pos_x, pos_y, sx, sy, rot, op = self._get_effective_props(base, base_progress)
                        self._canvas.set_bg_layers([(base_px, pos_x, pos_y, sx, sy, rot, op)])
                    else:
                        self._apply_base_image_with_effects()
            else:
                if not self._player_is_base:
                    return
                self._pending_pos = base_video_pos
                self._pending_play = is_playing
                if self._video_loading:
                    return
                if abs(base_video_pos - self._player.position()) > 500:
                    self._player.setPosition(base_video_pos)
                state = self._player.playbackState()
                if is_playing and state != QMediaPlayer.PlaybackState.PlayingState:
                    self._player.play()
                elif not is_playing and state == QMediaPlayer.PlaybackState.PlayingState:
                    self._player.pause()

    def _apply_base_image_with_effects(self) -> None:
        if self._base_path is None or self._base_clip is None:
            return
        px = QPixmap(self._base_path)
        if px.isNull():
            return
        px = px.scaled(self._canvas.output_area_size(),
                       Qt.AspectRatioMode.KeepAspectRatio,
                       Qt.TransformationMode.SmoothTransformation)
        if self._base_effects:
            from mv_editor.video.effects import apply_effects
            px = apply_effects(px, self._base_effects, self._base_progress,
                               self._base_clip.effect_params, self._base_clip.effect_keyframes,
                               clip_duration_ms=self._base_clip.duration_ms,
                               clip_timeline_ms=self._base_clip.timeline_ms,
                               audio_data=self._audio_analysis)
        pos_x, pos_y, sx, sy, rot, op = self._get_effective_props(self._base_clip, self._base_progress)
        self._canvas.set_bg_layers([(px, pos_x, pos_y, sx, sy, rot, op)])

    def refresh_active_clip(self) -> None:
        """Re-apply all clip properties to the canvas (called after properties panel edit)."""
        # If editing a non-top clip (e.g. Track 1 while Track 2 is active), full re-render
        if self._drag_target_clip is not None and self._drag_target_clip is not self._active_clip:
            # Force-re-render base layer so static effect params (e.g. pixelate block_size)
            # are picked up even when the effect list hasn't changed.
            if self._base_clip is self._drag_target_clip:
                self._apply_base_image_with_effects()
            self.update_position(self._last_audio_pos_ms, self._last_is_playing)
            return

        if self._active_clip is None:
            return
        c = self._active_clip
        self._active_effects = list(c.effects)
        self._apply_canvas_transform(c, self._clip_progress)
        if c.clip_type == "text":
            self._render_text_clip(c, self._clip_progress)
        elif c.clip_type == "visualizer":
            self._render_visualizer_clip(c, self._clip_progress)
        else:
            is_image = self._active_path and Path(self._active_path).suffix.lower() in _EXT_IMAGE
            if is_image and self._orig_pixmap is not None:
                self._apply_image_with_effects()
            else:
                self._apply_video_with_effects()
                self._player.setPlaybackRate(c.speed)
        # If lower-layer clips exist, refresh the full composite
        if self._base_clip is not None:
            self.update_position(self._last_audio_pos_ms, self._last_is_playing)

    @Slot(str)
    def apply_alignment(self, mode: str) -> None:
        """Compute and apply an alignment preset to the active clip."""
        c = self._drag_target_clip if self._drag_target_clip is not None else self._active_clip
        if c is None:
            return
        pw, ph = self._canvas.media_size()
        if pw <= 0 or ph <= 0:
            return

        _, _, fw, fh = self._canvas._output_rect()
        ow = float(self._canvas._output_w)
        oh = float(self._canvas._output_h)
        if fw <= 0 or fh <= 0:
            return
        # Convert from output-area pixels to output pixels (uniform scale)
        scale_to_out = ow / fw
        hw_out = pw * c.scale_x * scale_to_out / 2.0
        hh_out = ph * c.scale_y * scale_to_out / 2.0

        if mode == "fill" and c.clip_type != "text":
            c.pos_x = 0.0; c.pos_y = 0.0
            c.scale_x = fw / pw; c.scale_y = fh / ph
        elif mode == "center":
            c.pos_x = 0.0; c.pos_y = 0.0
        elif mode == "left":
            c.pos_x = -ow / 2.0 + hw_out
        elif mode == "hcenter":
            c.pos_x = 0.0
        elif mode == "right":
            c.pos_x = ow / 2.0 - hw_out
        elif mode == "top":
            c.pos_y = oh / 2.0 - hh_out
        elif mode == "vcenter":
            c.pos_y = 0.0
        elif mode == "bottom":
            c.pos_y = -(oh / 2.0 - hh_out)

        if c is self._active_clip:
            self._canvas.set_position(c.pos_x, c.pos_y)
            self._canvas.set_transform(c.scale_x, c.scale_y, c.rotation)
            self._canvas.set_opacity(c.opacity)
            if c.clip_type != "text":
                is_image = self._active_path and Path(self._active_path).suffix.lower() in _EXT_IMAGE
                if is_image and self._orig_pixmap is not None:
                    self._apply_image_with_effects()
        else:
            # Lower-layer clip: re-render all layers at correct positions
            self.update_position(self._last_audio_pos_ms, self._last_is_playing)
        self.clip_position_dragged.emit()   # → PropertiesPanel.refresh()

    def open_asset_tab(self, path: str) -> None:
        if path in self._asset_tab_widgets:
            idx = self._tabs.indexOf(self._asset_tab_widgets[path])
            self._tabs.setCurrentIndex(idx)
            return
        widget = _AssetPreviewWidget(path)
        widget.playback_state_changed.connect(self._on_asset_state_changed)
        idx = self._tabs.addTab(widget, Path(path).name)
        self._asset_tab_widgets[path] = widget
        self._tabs.setCurrentIndex(idx)

    # ── Asset playback API ────────────────────────────────────────────

    def active_tab_is_asset(self) -> bool:
        return self._tabs.currentIndex() > 0

    def active_asset_is_video(self) -> bool:
        w = self._active_asset_widget()
        return w is not None and w.is_video()

    def active_asset_is_playing(self) -> bool:
        w = self._active_asset_widget()
        return w is not None and w.is_playing()

    def asset_play_pause(self) -> None:
        w = self._active_asset_widget()
        if w is None:
            return
        if w.is_playing():
            w.pause()
        else:
            w.play()

    def asset_stop(self) -> None:
        w = self._active_asset_widget()
        if w:
            w.stop()

    # ── Tab management ────────────────────────────────────────────────

    def _active_asset_widget(self) -> _AssetPreviewWidget | None:
        idx = self._tabs.currentIndex()
        if idx == 0:
            return None
        w = self._tabs.widget(idx)
        return w if isinstance(w, _AssetPreviewWidget) else None

    @Slot(int)
    def _on_tab_close(self, index: int) -> None:
        if index == 0:
            return
        widget = self._tabs.widget(index)
        if isinstance(widget, _AssetPreviewWidget):
            path_to_remove = next(
                (p for p, w in self._asset_tab_widgets.items() if w is widget), None
            )
            if path_to_remove:
                del self._asset_tab_widgets[path_to_remove]
            widget.cleanup()
        self._tabs.removeTab(index)

    @Slot(QMediaPlayer.PlaybackState)
    def _on_asset_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        if self.sender() is self._active_asset_widget():
            self.asset_playback_state_changed.emit(state)

    # ── Canvas events ─────────────────────────────────────────────────

    @Slot(float, float)
    def _on_canvas_position_changed(self, pos_x: float, pos_y: float) -> None:
        target = self._drag_target_clip if self._drag_target_clip is not None else self._active_clip
        if target is not None:
            target.pos_x = pos_x
            target.pos_y = pos_y
            self.clip_position_dragged.emit()

    # ── Video frame rendering ─────────────────────────────────────────

    @Slot(QVideoFrame)
    def _on_video_frame(self, frame: QVideoFrame) -> None:
        img = frame.toImage()
        if img.isNull():
            return
        px = QPixmap.fromImage(img).scaled(
            self._canvas.output_area_size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
        if self._player_is_base:
            # Frame is for the background layer
            self._base_raw_px = px
            if self._base_effects:
                from mv_editor.video.effects import apply_effects
                ep  = self._base_clip.effect_params  if self._base_clip else {}
                ek  = self._base_clip.effect_keyframes if self._base_clip else {}
                dur = self._base_clip.duration_ms    if self._base_clip else 0
                tl  = self._base_clip.timeline_ms    if self._base_clip else 0
                px = apply_effects(px, self._base_effects, self._base_progress, ep, ek,
                                   clip_duration_ms=dur, clip_timeline_ms=tl,
                                   audio_data=self._audio_analysis)
            if self._base_clip and self._base_clip is not self._drag_target_clip:
                px = self._apply_all_borders(px, self._base_clip)
                pos_x, pos_y, sx, sy, rot, op = self._get_effective_props(
                    self._base_clip, self._base_progress)
                self._canvas.set_bg_layers([(px, pos_x, pos_y, sx, sy, rot, op)])
        else:
            # Frame is for the main (active) layer
            self._last_raw_frame_px = px
            if self._active_effects:
                from mv_editor.video.effects import apply_effects
                ep  = self._active_clip.effect_params  if self._active_clip else {}
                ek  = self._active_clip.effect_keyframes if self._active_clip else {}
                dur = self._active_clip.duration_ms    if self._active_clip else 0
                tl  = self._active_clip.timeline_ms    if self._active_clip else 0
                px = apply_effects(px, self._active_effects, self._clip_progress, ep, ek,
                                   clip_duration_ms=dur, clip_timeline_ms=tl,
                                   audio_data=self._audio_analysis)
            if self._active_clip:
                px = self._apply_all_borders(px, self._active_clip)
            self._canvas.set_pixmap(px)
            self._apply_drag_target_to_canvas()

    # ── Image helpers ─────────────────────────────────────────────────

    def _load_image(self, path: str) -> None:
        px = QPixmap(path)
        if px.isNull():
            self._orig_pixmap = None
            self._canvas.clear()
            self._info_label.setText("読み込みエラー")
        else:
            self._orig_pixmap = px
            self._apply_image_with_effects()

    def _apply_video_with_effects(self) -> None:
        if self._last_raw_frame_px is None:
            return
        px = self._last_raw_frame_px
        if self._active_effects:
            from mv_editor.video.effects import apply_effects
            ep  = self._active_clip.effect_params  if self._active_clip else {}
            ek  = self._active_clip.effect_keyframes if self._active_clip else {}
            dur = self._active_clip.duration_ms    if self._active_clip else 0
            tl  = self._active_clip.timeline_ms    if self._active_clip else 0
            px = apply_effects(px, self._active_effects, self._clip_progress, ep, ek,
                               clip_duration_ms=dur, clip_timeline_ms=tl,
                               audio_data=self._audio_analysis)
        if self._active_clip:
            px = self._apply_all_borders(px, self._active_clip)
        self._canvas.set_pixmap(px)

    def _apply_image_with_effects(self) -> None:
        if self._orig_pixmap is None:
            return
        px = self._orig_pixmap.scaled(
            self._canvas.output_area_size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        if self._active_effects:
            from mv_editor.video.effects import apply_effects
            ep  = self._active_clip.effect_params  if self._active_clip else {}
            ek  = self._active_clip.effect_keyframes if self._active_clip else {}
            dur = self._active_clip.duration_ms    if self._active_clip else 0
            tl  = self._active_clip.timeline_ms    if self._active_clip else 0
            px = apply_effects(px, self._active_effects, self._clip_progress, ep, ek,
                               clip_duration_ms=dur, clip_timeline_ms=tl,
                               audio_data=self._audio_analysis)
        if self._active_clip:
            px = self._apply_all_borders(px, self._active_clip)
        self._canvas.set_pixmap(px)
        self._apply_drag_target_to_canvas()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._re_render_at_current_size()

    # ── Media status / error ──────────────────────────────────────────

    @Slot(QMediaPlayer.MediaStatus)
    def _on_media_status(self, status: QMediaPlayer.MediaStatus) -> None:
        if status in (
            QMediaPlayer.MediaStatus.LoadedMedia,
            QMediaPlayer.MediaStatus.BufferedMedia,
            QMediaPlayer.MediaStatus.BufferingMedia,
        ):
            self._video_loading = False
            self._player.setPosition(self._pending_pos)
            if self._pending_play:
                self._player.play()
            else:
                self._player.pause()
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            self._video_loading = False
            name = Path(self._active_path).name if self._active_path else ""
            self._info_label.setText(f"再生できません: {name}")

    @Slot(QMediaPlayer.Error, str)
    def _on_error(self, _err: QMediaPlayer.Error, msg: str) -> None:
        self._video_loading = False
        self._info_label.setText(f"エラー: {msg}")
