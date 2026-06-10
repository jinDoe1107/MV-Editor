from __future__ import annotations

import math


def _fmt_ms(ms: int) -> str:
    ms = max(0, int(ms))
    m  = ms // 60_000
    s  = (ms % 60_000) // 1000
    return f"{m:02d}:{s:02d}"


def _fmt_ms_full(ms: int) -> str:
    ms  = max(0, int(ms))
    m   = ms // 60_000
    s   = (ms % 60_000) // 1000
    sss = ms % 1000
    return f"{m:02d}:{s:02d}.{sss:03d}"

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QPainter, QPen, QPolygon
from PySide6.QtWidgets import QWidget


class KeyframeStrip(QWidget):
    """Compact horizontal timeline strip with diamond keyframe markers and playhead."""

    add_requested    = Signal(float)       # t [0,1] where user clicked empty space
    remove_requested = Signal(int)         # index of keyframe to remove (Del key)
    selected         = Signal(int)         # index of selected keyframe (-1 = deselected)
    playhead_dragged = Signal(float)       # t [0,1] emitted while dragging the playhead
    moved            = Signal(int, float)  # (old_index, new_t) keyframe dragged to new position
    zoom_changed     = Signal(float, float)  # (zoom, scroll_t) emitted after zoom/pan

    _HIT_RADIUS     = 7
    _PLAYHEAD_HIT_W = 5   # horizontal hit half-width (px) for playhead grab
    _MARGIN         = 6
    _DRAG_THRESHOLD = 3   # px movement before drag is recognised
    _RULER_H        = 16  # height of the time ruler row at the top

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(18)
        self.setMinimumWidth(60)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setMouseTracking(True)
        self._kf_times: list[float] = []
        self._playhead: float = 0.0
        self._selected: int = -1
        self._dragging_playhead: bool = False
        self._drag_kf_idx: int = -1    # index of keyframe being dragged
        self._drag_kf_x: int = 0       # current x pixel during kf drag
        self._drag_started: bool = False
        self._zoom: float = 1.0
        self._scroll_t: float = 0.0
        self._duration_ms: float = 0.0
        self._ph_drag_x: int = -1

    # ── Public API ────────────────────────────────────────────────────

    def set_keyframes(self, kf_times: list[float]) -> None:
        self._kf_times = sorted(kf_times)
        if self._selected >= len(self._kf_times):
            self._selected = -1
        self.update()

    def set_playhead(self, t: float) -> None:
        self._playhead = max(0.0, min(1.0, t))
        self.update()

    def selected_index(self) -> int:
        return self._selected

    def deselect(self) -> None:
        if self._selected != -1:
            self._selected = -1
            self.update()

    def set_zoom(self, zoom: float, scroll_t: float) -> None:
        self._zoom = zoom
        self._scroll_t = scroll_t
        self._clamp_scroll()
        self.update()

    def set_duration_ms(self, ms: float) -> None:
        self._duration_ms = max(0.0, ms)
        self.update()

    # ── Coordinate helpers ────────────────────────────────────────────

    def _vis_dur_t(self) -> float:
        return 1.0 / max(1.0, self._zoom)

    def _clamp_scroll(self) -> None:
        if self._zoom <= 1.0:
            self._scroll_t = 0.0
            return
        vis_dur = self._vis_dur_t()
        self._scroll_t = max(0.0, min(1.0 - vis_dur, self._scroll_t))

    def _t_to_x(self, t: float) -> int:
        inner = self.width() - 2 * self._MARGIN
        vis_dur = self._vis_dur_t()
        return self._MARGIN + int((t - self._scroll_t) / vis_dur * max(0, inner))

    def _x_to_t(self, x: int) -> float:
        inner = max(1, self.width() - 2 * self._MARGIN)
        frac = (x - self._MARGIN) / inner
        vis_dur = self._vis_dur_t()
        return max(0.0, min(1.0, self._scroll_t + frac * vis_dur))

    def _hit_index(self, x: int) -> int:
        for i, t in enumerate(self._kf_times):
            if abs(x - self._t_to_x(t)) <= self._HIT_RADIUS:
                return i
        return -1

    # ── Rendering ─────────────────────────────────────────────────────

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w  = self.width()
        h  = self.height()
        rh = self._RULER_H
        inner = max(1, w - 2 * self._MARGIN)

        p.fillRect(self.rect(), QColor(0x22, 0x22, 0x22))

        # ── Ruler (top rh pixels) ─────────────────────────────────────
        p.fillRect(0, 0, w, rh, QColor(0x1a, 0x1a, 0x1c))
        p.setPen(QPen(QColor(0x44, 0x44, 0x44), 1))
        p.drawLine(0, rh - 1, w, rh - 1)

        _step_ms = 1000
        if self._duration_ms > 0:
            vis_dur_ms = self._duration_ms * self._vis_dur_t()
            # Choose tick interval so labels are at least ~40 px apart
            _STEPS = [50, 100, 200, 500, 1000, 2000, 5000, 10000, 30000, 60000]
            step_ms = _STEPS[-1]
            for s in _STEPS:
                if s / vis_dur_ms * inner >= 40:
                    step_ms = s
                    break
            _step_ms = step_ms

            start_ms  = self._scroll_t * self._duration_ms
            end_ms    = start_ms + vis_dur_ms
            first_ms  = math.ceil(start_ms / step_ms) * step_ms

            ruler_font = QFont()
            ruler_font.setPointSize(9)
            p.setFont(ruler_font)

            p.setClipRect(self._MARGIN, 0, inner, rh)
            cur_ms = first_ms
            while cur_ms <= end_ms + step_ms * 0.01:
                tx = self._t_to_x(cur_ms / self._duration_ms)
                p.setPen(QPen(QColor(0x55, 0x55, 0x55), 1))
                p.drawLine(tx, rh - 5, tx, rh - 1)
                label = _fmt_ms_full(cur_ms) if step_ms < 1000 else _fmt_ms(cur_ms)
                p.setPen(QPen(QColor(0x88, 0x88, 0x88), 1))
                p.drawText(tx + 2, 0, 54, rh - 2,
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                           label)
                cur_ms += step_ms
            p.setClipping(False)

        # ── Center line ───────────────────────────────────────────────
        cy = rh + (h - rh) // 2
        p.fillRect(self._MARGIN, cy - 1, inner, 2, QColor(0x55, 0x55, 0x55))

        # ── Diamonds (clipped to inner track area) ────────────────────
        p.setClipRect(self._MARGIN, rh, inner, h - rh)
        for i, t in enumerate(self._kf_times):
            if i == self._drag_kf_idx and self._drag_started:
                x = self._drag_kf_x
            else:
                x = self._t_to_x(t)
            color = QColor(0xff, 0xff, 0xff) if i == self._selected else QColor(0xf0, 0xb0, 0x30)
            p.setPen(QPen(QColor(0, 0, 0, 140), 0.8))
            p.setBrush(color)
            sz = 5
            p.drawPolygon(QPolygon([
                QPoint(x,      cy - sz),
                QPoint(x + sz, cy),
                QPoint(x,      cy + sz),
                QPoint(x - sz, cy),
            ]))
        p.setClipping(False)

        # ── Playhead — vertical line full height + triangle on ruler ──
        ph_x = self._t_to_x(self._playhead)
        ph_color = QColor(0x44, 0x99, 0xff)
        p.setPen(QPen(ph_color, 1.5))
        p.drawLine(ph_x, 0, ph_x, h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ph_color)
        p.drawPolygon(QPolygon([
            QPoint(ph_x - 4, 0),
            QPoint(ph_x + 4, 0),
            QPoint(ph_x,     5),
        ]))

        # ── Playhead drag time pill ───────────────────────────────────
        if self._dragging_playhead and self._ph_drag_x >= 0 and self._duration_ms > 0:
            t_cur = self._x_to_t(self._ph_drag_x)
            ms_cur = int(t_cur * self._duration_ms)
            pill_lbl = _fmt_ms_full(ms_cur) if _step_ms < 1000 else _fmt_ms(ms_cur)
            pf = QFont()
            pf.setPointSize(8)
            pf.setBold(True)
            p.setFont(pf)
            fm  = p.fontMetrics()
            tw  = fm.horizontalAdvance(pill_lbl) + 12
            th  = rh - 3
            lx  = self._ph_drag_x - tw // 2
            lx  = max(self._MARGIN, min(w - tw - self._MARGIN, lx))
            p.fillRect(lx, 1, tw, th, QColor(0x22, 0x44, 0xaa, 230))
            p.setPen(QPen(QColor(0x66, 0x99, 0xff, 180), 1))
            p.drawRect(lx, 1, tw - 1, th - 1)
            p.setPen(QColor(0xff, 0xff, 0xff))
            p.drawText(lx, 1, tw, th, Qt.AlignmentFlag.AlignCenter, pill_lbl)

        p.end()

    # ── Mouse / Keyboard ──────────────────────────────────────────────

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            x = event.pos().x()
            ph_x    = self._t_to_x(self._playhead)
            ph_dist = abs(x - ph_x)

            kf_idx  = self._hit_index(x)
            kf_dist = (abs(x - self._t_to_x(self._kf_times[kf_idx]))
                       if kf_idx >= 0 else float("inf"))

            if ph_dist <= self._PLAYHEAD_HIT_W and ph_dist <= kf_dist:
                self._dragging_playhead = True
                self._ph_drag_x = x
                self.setCursor(QCursor(Qt.CursorShape.SizeHorCursor))
                t = self._x_to_t(x)
                self._playhead = t
                self.playhead_dragged.emit(t)
            elif kf_idx >= 0:
                self._selected = kf_idx
                self.selected.emit(kf_idx)
                self._drag_kf_idx = kf_idx
                self._drag_kf_x = x
                self._drag_started = False
            else:
                self.add_requested.emit(self._x_to_t(x))
            self.update()

    def mouseMoveEvent(self, event) -> None:
        x = event.pos().x()
        if self._dragging_playhead:
            self._ph_drag_x = x
            t = self._x_to_t(x)
            self._playhead = t
            self.playhead_dragged.emit(t)
            self.update()
            return
        if self._drag_kf_idx >= 0:
            if not self._drag_started and abs(x - self._drag_kf_x) >= self._DRAG_THRESHOLD:
                self._drag_started = True
            if self._drag_started:
                self._drag_kf_x = x
                self.setCursor(QCursor(Qt.CursorShape.SizeHorCursor))
                self.update()
            return
        ph_x = self._t_to_x(self._playhead)
        if abs(x - ph_x) <= self._PLAYHEAD_HIT_W:
            self.setCursor(QCursor(Qt.CursorShape.SizeHorCursor))
        else:
            self.unsetCursor()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._dragging_playhead:
            self._dragging_playhead = False
            self._ph_drag_x = -1
            self.unsetCursor()
            self.update()
            return
        if self._drag_kf_idx >= 0:
            if self._drag_started:
                new_t = self._x_to_t(self._drag_kf_x)
                self.moved.emit(self._drag_kf_idx, new_t)
            self._drag_kf_idx = -1
            self._drag_kf_x = 0
            self._drag_started = False
            self.unsetCursor()

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            delta = event.pixelDelta().y()
        if delta == 0:
            event.accept()
            return
        px = event.position().x()
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            # ⌘+スクロール(Mac) / Ctrl+スクロール(Win) → ズーム
            factor = 1.15 if delta > 0 else (1.0 / 1.15)
            mouse_t = self._x_to_t(px)
            new_zoom = max(1.0, min(50.0, self._zoom * factor))
            vis_dur = 1.0 / new_zoom
            inner = max(1, self.width() - 2 * self._MARGIN)
            mouse_frac = max(0.0, min(1.0, (px - self._MARGIN) / inner))
            self._zoom = new_zoom
            self._scroll_t = mouse_t - mouse_frac * vis_dur
            self._clamp_scroll()
        else:
            # スクロール → 水平パン
            step = self._vis_dur_t() * 0.1
            self._scroll_t += step if delta < 0 else -step
            self._clamp_scroll()
        self.zoom_changed.emit(self._zoom, self._scroll_t)
        self.update()
        event.accept()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self._selected >= 0:
                self.remove_requested.emit(self._selected)
                event.accept()
                return
        super().keyPressEvent(event)
