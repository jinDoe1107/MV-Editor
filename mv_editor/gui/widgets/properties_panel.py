from __future__ import annotations

import copy
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QRect, Qt, Signal, Slot
from PySide6.QtGui import QBrush, QColor, QIcon, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFontComboBox,
    QGraphicsOpacityEffect,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from mv_editor.gui.widgets.keyframe_strip import KeyframeStrip
from mv_editor.model.clip import ClipItem

# Shared effect clipboard: {"eid": str, "params": dict, "keyframes": dict}
_effect_clipboard: dict | None = None

# Shared motion clipboard: {"props": dict, "keyframes": dict}
_motion_clipboard: dict | None = None

# ── Module-level layout constants ────────────────────────────────────
_LEFT_COL_W  = 168   # fixed width of the label/spinbox column
_ROW_H       = 26    # unified row height
_HDR_H       = 20    # section header height
_KF_STYLE_ON  = "font-size:9px;padding:0;color:#f0b030;background:transparent;border:none;"
_KF_STYLE_OFF = "font-size:9px;padding:0;color:#444;    background:transparent;border:none;"
_KF_SNAP_FPS: int = 30  # キーフレームスナップ用FPS（Premiere Pro準拠の固定フレーム単位）

# Clip transform property schema.
# stored ↔ display: display = (stored - offset) * scale  |  stored = display/scale + offset
_CLIP_PROPS: list[dict] = [
    {"key": "pos_x",    "label": "X 座標",     "min": -4000.0, "max": 4000.0, "step": 10.0, "decs": 0, "suffix": " px", "scale": 1.0, "offset": 0.0},
    {"key": "pos_y",    "label": "Y 座標",     "min": -2500.0, "max": 2500.0, "step": 10.0, "decs": 0, "suffix": " px", "scale": 1.0, "offset": 0.0},
    {"key": "scale_x",  "label": "スケール W", "min":   1.0,  "max": 500.0, "step": 1.0,  "decs": 1, "suffix": " %", "scale": 100.0, "offset": 0.0},
    {"key": "scale_y",  "label": "スケール H", "min":   1.0,  "max": 500.0, "step": 1.0,  "decs": 1, "suffix": " %", "scale": 100.0, "offset": 0.0},
    {"key": "rotation", "label": "回転",       "min": -360.0, "max": 360.0, "step": 1.0,  "decs": 1, "suffix": "°",  "scale":   1.0, "offset": 0.0},
    {"key": "opacity",  "label": "透明度",     "min":   0.0,  "max": 100.0, "step": 1.0,  "decs": 1, "suffix": " %", "scale": 100.0, "offset": 0.0},
    {"key": "speed",    "label": "速度",       "min":   0.1,  "max":   4.0, "step": 0.1,  "decs": 2, "suffix": "x",  "scale":   1.0, "offset": 0.0},
]


_TEXT_PROPS: list[dict] = [
    {"key": "font_size", "label": "サイズ",  "min":    8.0, "max": 400.0,  "step":  1.0, "decs": 0, "suffix": " px", "scale": 1.0, "offset": 0.0},
    {"key": "pos_x",     "label": "X 座標",  "min": -4000.0, "max": 4000.0, "step": 10.0, "decs": 0, "suffix": " px", "scale": 1.0, "offset": 0.0},
    {"key": "pos_y",     "label": "Y 座標",  "min": -2500.0, "max": 2500.0, "step": 10.0, "decs": 0, "suffix": " px", "scale": 1.0, "offset": 0.0},
]


def _rgba_btn_style(r: int, g: int, b: int, a: int) -> str:
    return (
        f"background: rgba({r},{g},{b},{a});"
        "border: 1px solid #666; border-radius: 2px;"
    )


def _two_col_row(left: QWidget, right: QWidget) -> QWidget:
    """Pack left (fixed _LEFT_COL_W px) beside right (expanding) into one row widget."""
    left.setFixedWidth(_LEFT_COL_W)
    row = QWidget()
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    lay.addWidget(left)
    lay.addWidget(right, 1)
    return row


def _section_header(text: str, bg: str = "#1a2230") -> QWidget:
    w = QWidget()
    w.setFixedHeight(_HDR_H)
    w.setStyleSheet(f"background:{bg};")
    lay = QHBoxLayout(w)
    lay.setContentsMargins(6, 0, 6, 0)
    lbl = QLabel(text)
    lbl.setStyleSheet("color:#88aaff;font-size:10px;font-weight:bold;background:transparent;")
    lay.addWidget(lbl)
    lay.addStretch()
    return w


def _thin_sep() -> QWidget:
    w = QWidget()
    w.setFixedHeight(3)
    w.setStyleSheet("background:#0d0d0d;")
    return w


class GradientStopBar(QWidget):
    """Premiere-style gradient stop editor.

    Drag a triangle marker to reposition a color stop.
    Double-click a marker to open the color picker for that stop.
    """

    positions_changed = Signal(list)    # [pos1, pos2, pos3] as floats 0–1
    color_changed     = Signal(int, QColor)  # stop_index (0–2), new QColor

    _BAR_H  = 22
    _PAD_X  = 8
    _MRK_H  = 10
    _MRK_W  = 7

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._colors: list[QColor] = [QColor(128, 128, 128)] * 3
        self._positions: list[float] = [0.0, 0.5, 1.0]
        self._stop_count: int = 3
        self._selected = -1
        self._drag_idx = -1
        self.setFixedHeight(self._BAR_H + self._MRK_H + 8)
        self.setMinimumWidth(80)
        self.setMouseTracking(True)

    def set_stops(self, colors: list[QColor], positions: list[float]) -> None:
        self._colors    = list(colors)
        self._positions = list(positions)
        self.update()

    def set_stop_count(self, n: int) -> None:
        self._stop_count = max(2, min(3, n))
        if self._selected >= self._stop_count:
            self._selected = -1
        self.update()

    # ── geometry helpers ────────────────────────────────────────────────

    def _bar_rect(self) -> QRect:
        return QRect(self._PAD_X, 2, self.width() - 2 * self._PAD_X, self._BAR_H)

    def _pos_to_x(self, pos: float) -> int:
        r = self._bar_rect()
        return int(r.left() + pos * r.width())

    def _x_to_pos(self, x: int) -> float:
        r = self._bar_rect()
        return max(0.0, min(1.0, (x - r.left()) / max(1, r.width())))

    def _hit_marker(self, x: int, y: int) -> int:
        bar_bot = 2 + self._BAR_H
        if y < bar_bot - 2:
            return -1
        for i, pos in enumerate(self._positions[:self._stop_count]):
            if abs(x - self._pos_to_x(pos)) <= self._MRK_W + 2:
                return i
        return -1

    # ── paint ───────────────────────────────────────────────────────────

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bar = self._bar_rect()

        # Gradient preview bar (active stops only)
        lg = QLinearGradient(bar.left(), 0, bar.right(), 0)
        for pos, col in zip(self._positions[:self._stop_count], self._colors[:self._stop_count]):
            lg.setColorAt(max(0.0, min(1.0, pos)), col)
        p.fillRect(bar, QBrush(lg))
        p.setPen(QPen(QColor("#444"), 1))
        p.drawRect(bar)

        # Triangle markers below the bar (active stops only)
        marker_top = bar.bottom() + 3
        for i, (pos, col) in enumerate(zip(self._positions[:self._stop_count], self._colors[:self._stop_count])):
            mx = self._pos_to_x(pos)
            path = QPainterPath()
            path.moveTo(mx, marker_top)
            path.lineTo(mx - self._MRK_W, marker_top + self._MRK_H)
            path.lineTo(mx + self._MRK_W, marker_top + self._MRK_H)
            path.closeSubpath()
            p.setBrush(QBrush(col))
            border = QColor("#ffffff") if i == self._selected else QColor("#888888")
            p.setPen(QPen(border, 1.5 if i == self._selected else 1.0))
            p.drawPath(path)

        p.end()

    # ── mouse ────────────────────────────────────────────────────────────

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            idx = self._hit_marker(int(event.position().x()), int(event.position().y()))
            self._selected = idx
            self._drag_idx = idx
            self.update()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_idx >= 0 and (event.buttons() & Qt.MouseButton.LeftButton):
            self._positions[self._drag_idx] = self._x_to_pos(int(event.position().x()))
            self.update()
            self.positions_changed.emit(list(self._positions))
        cursor = Qt.CursorShape.SizeHorCursor if self._hit_marker(
            int(event.position().x()), int(event.position().y())) >= 0 \
            else Qt.CursorShape.ArrowCursor
        self.setCursor(cursor)

    def mouseReleaseEvent(self, _event) -> None:
        self._drag_idx = -1

    def mouseDoubleClickEvent(self, event) -> None:
        idx = self._hit_marker(int(event.position().x()), int(event.position().y()))
        if idx >= 0:
            c = QColorDialog.getColor(self._colors[idx], self, "色を選択")
            if c.isValid():
                self._colors[idx] = c
                self.update()
                self.color_changed.emit(idx, c)


def _make_eye_icon(enabled: bool) -> QIcon:
    """Draw a simple eye icon; open = effect on, dimmed = effect off."""
    W, H = 16, 14
    px = QPixmap(W, H)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    col = QColor("#b0b0b0") if enabled else QColor("#606060")
    pen = QPen(col, 1.1)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    # Lens shape: two quadratic Bézier arcs (taller eye_h)
    cx, cy = W / 2.0, H / 2.0
    path = QPainterPath()
    path.moveTo(1.0, cy)
    path.quadTo(cx, cy - 6.0, W - 1.0, cy)   # top arc
    path.quadTo(cx, cy + 6.0, 1.0, cy)        # bottom arc
    p.drawPath(path)

    # Pupil
    p.setBrush(col)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(cx, cy), 2.5, 2.5)

    p.end()
    return QIcon(px)


def _align_btn(symbol: str, tooltip: str) -> QPushButton:
    btn = QPushButton(symbol)
    btn.setFixedSize(24, 24)
    btn.setToolTip(tooltip)
    btn.setStyleSheet("font-size:13px;")
    return btn


class PropertiesPanel(QGroupBox):
    """Premiere-Pro-style Effect Controls: left column = properties + effects,
       right column = keyframe strips.  All numeric params support keyframes."""

    clip_changed    = Signal()
    align_requested = Signal(str)
    seek_requested  = Signal(int)   # ms — forwarded from strip playhead drags

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("プロパティ", parent)
        self._clip: ClipItem | None = None
        self._blocking: bool = False
        self._clip_progress: float = 0.0
        self._lock_ratio_checked: bool = False

        # {prop_key: {"spinbox", "toggle", "strip", "scale", "offset"}}
        self._clip_prop_widgets: dict[str, dict] = {}
        # {(eff_id, param_key): {"spinbox", "toggle", "strip", "scale"}}
        self._kf_widgets: dict[tuple[str, str], dict] = {}
        # {eff_id: left_header_QWidget}  for selection highlight
        self._effect_header_widgets: dict[str, QWidget] = {}
        # {(eff_id, param_key): QCheckBox}  for mutual-exclusion logic
        self._checkbox_widgets: dict[tuple[str, str], QCheckBox] = {}
        # {eff_id: QPushButton}  eye toggle buttons
        self._effect_visible_btns: dict[str, QPushButton] = {}
        # {eff_id: QWidget}  param-rows container (for opacity dimming)
        self._effect_containers: dict[str, QWidget] = {}
        self._selected_effect_id: str | None = None

        self._build_ui()
        self._set_enabled(False)

    # ── Static UI skeleton ─────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 12, 6, 6)
        root.setSpacing(4)

        # ── Top bar: clip name + reset button ─────────────────────────
        top = QHBoxLayout()
        self._name_label = QLabel("クリップ未選択")
        self._name_label.setStyleSheet("color:#aaa;font-size:11px;")
        self._reset_btn = QPushButton("リセット")
        self._reset_btn.setFixedSize(56, 20)
        self._reset_btn.clicked.connect(self._on_reset)
        top.addWidget(self._name_label, 1)
        top.addWidget(self._reset_btn)
        root.addLayout(top)

        # ── Alignment buttons (always visible, outside scroll) ─────────
        align_box = QWidget()
        align_box.setStyleSheet("background:#161b22;border-radius:2px;")
        ab_lay = QHBoxLayout(align_box)
        ab_lay.setContentsMargins(4, 3, 4, 3)
        ab_lay.setSpacing(2)

        self._btn_fill    = _align_btn("⊡", "画角いっぱいに表示")
        self._btn_center  = _align_btn("⊕", "縦横方向に中央揃え")
        self._btn_left    = _align_btn("⇤", "左揃え")
        self._btn_hcenter = _align_btn("↔", "水平方向に中央揃え")
        self._btn_right   = _align_btn("⇥", "右揃え")
        self._btn_top     = _align_btn("⇡", "上揃え")
        self._btn_vcenter = _align_btn("↕", "垂直方向に中央揃え")
        self._btn_bottom  = _align_btn("⇣", "下揃え")

        for b in (self._btn_fill, self._btn_center, self._btn_left,
                  self._btn_hcenter, self._btn_right,
                  self._btn_top, self._btn_vcenter, self._btn_bottom):
            ab_lay.addWidget(b)
        ab_lay.addStretch()
        root.addWidget(align_box)

        self._btn_fill.clicked.connect(lambda: self.align_requested.emit("fill"))
        self._btn_center.clicked.connect(lambda: self.align_requested.emit("center"))
        self._btn_left.clicked.connect(lambda: self.align_requested.emit("left"))
        self._btn_hcenter.clicked.connect(lambda: self.align_requested.emit("hcenter"))
        self._btn_right.clicked.connect(lambda: self.align_requested.emit("right"))
        self._btn_top.clicked.connect(lambda: self.align_requested.emit("top"))
        self._btn_vcenter.clicked.connect(lambda: self.align_requested.emit("vcenter"))
        self._btn_bottom.clicked.connect(lambda: self.align_requested.emit("bottom"))

        # ── Main scrollable two-column content ─────────────────────────
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._content = QWidget()
        self._content_lay = QVBoxLayout(self._content)
        self._content_lay.setContentsMargins(0, 0, 0, 0)
        self._content_lay.setSpacing(0)
        self._scroll.setWidget(self._content)
        root.addWidget(self._scroll, 1)

        # Keyboard shortcuts (fire only when focus is not in a text/spin widget)
        sc_copy = QShortcut(QKeySequence.StandardKey.Copy, self)
        sc_copy.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sc_copy.activated.connect(self._on_copy_shortcut)
        sc_paste = QShortcut(QKeySequence.StandardKey.Paste, self)
        sc_paste.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sc_paste.activated.connect(self._on_paste_shortcut)

    def _set_enabled(self, enabled: bool) -> None:
        self._scroll.setEnabled(enabled)
        self._reset_btn.setEnabled(enabled)
        for b in (self._btn_fill, self._btn_center, self._btn_left,
                  self._btn_hcenter, self._btn_right,
                  self._btn_top, self._btn_vcenter, self._btn_bottom):
            b.setEnabled(enabled)

    # ── Public API ─────────────────────────────────────────────────────

    def set_clip(self, clip: ClipItem | None) -> None:
        self._clip = clip
        if clip is None:
            self._name_label.setText("クリップ未選択")
            self._set_enabled(False)
        else:
            if clip.clip_type == "text":
                self._name_label.setText(clip.text_content or "テキスト")
            elif clip.clip_type == "visualizer":
                self._name_label.setText("ビジュアライザ")
            else:
                self._name_label.setText(Path(clip.path).name)
            self._set_enabled(True)
            self._load()

    def refresh(self) -> None:
        self._load()

    @Slot(int)
    def set_audio_position(self, ms: int) -> None:
        """Move all strip playheads and update interpolated spinbox values."""
        if self._clip is None:
            return
        dur = max(1, self._clip.duration_ms)
        t   = max(0.0, min(1.0, (ms - self._clip.timeline_ms) / dur))
        self._clip_progress = t

        from mv_editor.video.effects import interpolate_keyframes

        for key, info in self._clip_prop_widgets.items():
            info["strip"].set_playhead(t)
            kf = self._clip.clip_keyframes.get(key, [])
            if kf:
                sel = info["strip"].selected_index()
                if 0 <= sel < len(kf):
                    sv = kf[sel][1]          # selected keyframe's stored value
                else:
                    sv = interpolate_keyframes(kf, t)
                dv = (sv - info["offset"]) * info["scale"]
                self._blocking = True
                info["spinbox"].setValue(dv)
                self._blocking = False

        for (eid, key), info in self._kf_widgets.items():
            info["strip"].set_playhead(t)
            kf = self._clip.effect_keyframes.get(eid, {}).get(key, [])
            if kf:
                sel = info["strip"].selected_index()
                if 0 <= sel < len(kf):
                    v = kf[sel][1]           # selected keyframe's raw value
                else:
                    v = interpolate_keyframes(kf, t)
                self._blocking = True
                info["spinbox"].setValue(v * info["scale"])
                self._blocking = False

    # ── Keyframe strip zoom sync ───────────────────────────────────────

    def _all_kf_strips(self) -> list:
        strips = []
        for v in self._clip_prop_widgets.values():
            strips.append(v["strip"])
        for v in self._kf_widgets.values():
            strips.append(v["strip"])
        return strips

    def _sync_kf_zoom(self, zoom: float, scroll_t: float) -> None:
        for s in self._all_kf_strips():
            s.set_zoom(zoom, scroll_t)

    # ── Internal rebuild ───────────────────────────────────────────────

    def _load(self) -> None:
        if self._clip is None:
            return
        self._blocking = True
        self._rebuild_all()
        self._blocking = False

    def _rebuild_all(self) -> None:
        """Clear and rebuild the entire two-column content area."""
        self._clip_prop_widgets.clear()
        self._kf_widgets.clear()
        self._effect_header_widgets.clear()
        self._checkbox_widgets.clear()
        self._effect_visible_btns.clear()
        self._effect_containers.clear()
        self._selected_effect_id = None

        while self._content_lay.count():
            item = self._content_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if self._clip is None:
            self._content_lay.addStretch()
            return

        clip = self._clip

        if clip.clip_type == "text":
            self._rebuild_text()
            return

        if clip.clip_type == "visualizer":
            self._rebuild_visualizer()
            return

        # ── モーション section ────────────────────────────────────────
        self._content_lay.addWidget(self._make_motion_section_header())
        for p in _CLIP_PROPS:
            self._content_lay.addWidget(self._make_clip_prop_row(p))
            if p["key"] == "scale_y":
                self._content_lay.addWidget(self._make_lock_ratio_row())

        self._content_lay.addWidget(_thin_sep())

        self._content_lay.addWidget(_thin_sep())

        # ── 境界線 section ────────────────────────────────────────────
        self._build_border_section()

        self._content_lay.addWidget(_thin_sep())

        # ── エフェクト section ────────────────────────────────────────
        self._content_lay.addWidget(self._make_effects_section_header())
        if not clip.effects:
            ph = QLabel("(エフェクトなし)")
            ph.setStyleSheet("color:#666;font-size:10px;padding:4px 14px;")
            self._content_lay.addWidget(ph)
        else:
            from mv_editor.video.effects import EFFECT_PARAM_UI, EFFECT_DEFAULTS
            from mv_editor.gui.widgets.effects_panel import EFFECT_LABELS
            for eid in clip.effects:
                self._add_effect_rows(eid, EFFECT_PARAM_UI, EFFECT_DEFAULTS, EFFECT_LABELS)

        self._content_lay.addStretch()

    def _make_clip_prop_row(self, p: dict) -> QWidget:
        key = p["key"]; sc = p["scale"]; off = p["offset"]
        sv      = getattr(self._clip, key)
        kf_list = self._clip.clip_keyframes.get(key, [])
        has_kf  = bool(kf_list)

        if has_kf:
            from mv_editor.video.effects import interpolate_keyframes
            sv = interpolate_keyframes(kf_list, self._clip_progress)

        dv = (sv - off) * sc

        sb = QDoubleSpinBox()
        sb.setRange(p["min"], p["max"]); sb.setSingleStep(p["step"])
        sb.setDecimals(p["decs"]); sb.setSuffix(p["suffix"])
        sb.setMinimumWidth(72); sb.setFixedHeight(22); sb.setValue(dv)

        toggle = QPushButton("◆" if has_kf else "◇")
        toggle.setFixedSize(14, 14)
        toggle.setStyleSheet(_KF_STYLE_ON if has_kf else _KF_STYLE_OFF)
        toggle.setToolTip("キーフレームのON/OFF")

        strip = KeyframeStrip()
        strip.set_keyframes([x[0] for x in kf_list])
        strip.set_playhead(self._clip_progress)
        strip.set_duration_ms(self._clip.duration_ms if self._clip else 0)
        strip.setFixedHeight(_ROW_H)

        self._clip_prop_widgets[key] = {
            "spinbox": sb, "toggle": toggle, "strip": strip,
            "scale": sc, "offset": off,
        }

        sb.valueChanged.connect(
            lambda v, k=key, s=sc, o=off: self._on_clip_prop_spin(k, v, s, o)
        )
        toggle.clicked.connect(lambda _, k=key: self._on_clip_kf_toggle(k))
        strip.add_requested.connect(lambda t, k=key: self._on_clip_kf_add(k, t))
        strip.remove_requested.connect(lambda i, k=key: self._on_clip_kf_remove(k, i))
        strip.selected.connect(
            lambda i, k=key, s=sc, o=off: self._on_clip_kf_selected(k, i, s, o)
        )
        strip.moved.connect(lambda oi, nt, k=key: self._on_clip_kf_move(k, oi, nt))
        strip.playhead_dragged.connect(self._on_strip_playhead_dragged)
        strip.zoom_changed.connect(self._sync_kf_zoom)

        left = QWidget(); left.setFixedHeight(_ROW_H)
        ll = QHBoxLayout(left); ll.setContentsMargins(14, 1, 2, 1); ll.setSpacing(2)
        lbl = QLabel(p["label"]); lbl.setStyleSheet("color:#999;font-size:10px;")
        ll.addWidget(lbl); ll.addStretch(); ll.addWidget(toggle); ll.addWidget(sb)

        return _two_col_row(left, strip)

    def _make_lock_ratio_row(self) -> QWidget:
        old = self._lock_ratio_checked
        self._lock_ratio = QCheckBox("比率を保つ")
        self._lock_ratio.setChecked(old)
        self._lock_ratio.stateChanged.connect(
            lambda s: setattr(self, "_lock_ratio_checked",
                              s == Qt.CheckState.Checked.value)
        )
        row = QWidget(); row.setFixedHeight(_ROW_H)
        lay = QHBoxLayout(row); lay.setContentsMargins(14, 0, 2, 0)
        lay.addWidget(self._lock_ratio); lay.addStretch()
        return row

    def _add_effect_rows(
        self,
        eid: str,
        EFFECT_PARAM_UI: dict,
        EFFECT_DEFAULTS: dict,
        EFFECT_LABELS: dict,
    ) -> None:
        clip   = self._clip
        ename  = EFFECT_LABELS.get(eid, eid)
        schema = EFFECT_PARAM_UI.get(eid, [])
        defs   = EFFECT_DEFAULTS.get(eid, {})
        stored = clip.effect_params.get(eid, {})

        # ── Effect header row (always full opacity) ───────────────────
        disabled = bool(stored.get("_disabled", False))

        left_hdr = QWidget(); left_hdr.setFixedHeight(_ROW_H)
        left_hdr.setStyleSheet("background:#1e2530;")
        lh = QHBoxLayout(left_hdr); lh.setContentsMargins(4, 0, 2, 0); lh.setSpacing(2)

        fx_lbl = QLabel("fx"); fx_lbl.setFixedWidth(14)
        fx_lbl.setStyleSheet("color:#5588ff;font-size:8px;font-weight:bold;background:transparent;")

        name_btn = QPushButton(ename); name_btn.setFlat(True)
        name_btn.setStyleSheet(
            "QPushButton{text-align:left;font-weight:bold;color:#ccc;font-size:10px;"
            "background:transparent;border:none;padding:0;}"
            "QPushButton:hover{color:#fff;}"
        )
        name_btn.clicked.connect(lambda _, e=eid: self._on_select_effect(e))

        eye_btn = QPushButton()
        eye_btn.setIcon(_make_eye_icon(not disabled))
        eye_btn.setFixedSize(18, 16)
        eye_btn.setFlat(True)
        eye_btn.setToolTip("エフェクトのオン/オフ")
        eye_btn.setStyleSheet("padding:0;background:transparent;border:none;")
        eye_btn.clicked.connect(lambda _, e=eid: self._on_toggle_effect_visible(e))
        self._effect_visible_btns[eid] = eye_btn

        rm_btn = QPushButton("×"); rm_btn.setFixedSize(14, 14)
        rm_btn.setStyleSheet("font-size:10px;padding:0;color:#666;background:transparent;border:none;")
        rm_btn.clicked.connect(lambda _, e=eid: self._on_remove_effect(e))

        lh.addWidget(fx_lbl); lh.addWidget(name_btn, 1); lh.addWidget(eye_btn); lh.addWidget(rm_btn)

        right_hdr = QWidget(); right_hdr.setFixedHeight(_ROW_H)
        right_hdr.setStyleSheet("background:#181e24;border-bottom:1px solid #2a2a2a;")

        self._content_lay.addWidget(_two_col_row(left_hdr, right_hdr))
        self._effect_header_widgets[eid] = left_hdr

        for w in (left_hdr, name_btn):
            w.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            w.customContextMenuRequested.connect(
                lambda pos, _w=w, e=eid: self._show_effect_context_menu(e, _w.mapToGlobal(pos))
            )

        # ── Parameter rows container (dimmed when disabled) ────────────
        param_container = QWidget()
        param_lay = QVBoxLayout(param_container)
        param_lay.setContentsMargins(0, 0, 0, 0)
        param_lay.setSpacing(0)
        if disabled:
            oe = QGraphicsOpacityEffect()
            oe.setOpacity(0.35)
            param_container.setGraphicsEffect(oe)
        self._effect_containers[eid] = param_container

        # Parameter rows
        for p in schema:
            key        = p["key"]
            stored_val = stored.get(key, defs.get(key, p.get("default", 0)))

            if p["widget"] == "spin":
                sc       = p.get("scale", 1.0)
                kf_list  = clip.effect_keyframes.get(eid, {}).get(key, [])
                has_kf   = bool(kf_list)

                if has_kf:
                    from mv_editor.video.effects import interpolate_keyframes
                    dv = interpolate_keyframes(kf_list, self._clip_progress) * sc
                else:
                    dv = float(stored_val) * sc

                sb = QDoubleSpinBox()
                sb.setRange(p["min"], p["max"]); sb.setSingleStep(p["step"])
                sb.setDecimals(p["decimals"]); sb.setSuffix(p.get("suffix", ""))
                sb.setMinimumWidth(72); sb.setFixedHeight(22); sb.setValue(dv)

                toggle = QPushButton("◆" if has_kf else "◇")
                toggle.setFixedSize(14, 14)
                toggle.setStyleSheet(_KF_STYLE_ON if has_kf else _KF_STYLE_OFF)
                toggle.setToolTip("キーフレームのON/OFF")

                strip = KeyframeStrip()
                strip.set_keyframes([x[0] for x in kf_list])
                strip.set_playhead(self._clip_progress)
                strip.set_duration_ms(self._clip.duration_ms if self._clip else 0)
                strip.setFixedHeight(_ROW_H)

                self._kf_widgets[(eid, key)] = {
                    "strip": strip, "spinbox": sb,
                    "scale": sc,    "toggle": toggle,
                }

                sb.valueChanged.connect(
                    lambda v, e=eid, k=key, s=sc: self._on_kf_aware_spin(e, k, v, s)
                )
                toggle.clicked.connect(lambda _, e=eid, k=key: self._on_kf_toggle(e, k))
                strip.add_requested.connect(lambda t, e=eid, k=key: self._on_kf_add(e, k, t))
                strip.remove_requested.connect(lambda i, e=eid, k=key: self._on_kf_remove(e, k, i))
                strip.selected.connect(
                    lambda i, e=eid, k=key, s=sc: self._on_kf_selected(e, k, i, s)
                )
                strip.moved.connect(lambda oi, nt, e=eid, k=key: self._on_kf_move(e, k, oi, nt))
                strip.playhead_dragged.connect(self._on_strip_playhead_dragged)
                strip.zoom_changed.connect(self._sync_kf_zoom)

                left_p = QWidget(); left_p.setFixedHeight(_ROW_H)
                lp = QHBoxLayout(left_p); lp.setContentsMargins(14, 1, 2, 1); lp.setSpacing(2)
                plbl = QLabel(p["label"]); plbl.setStyleSheet("color:#999;font-size:10px;")
                lp.addWidget(plbl); lp.addStretch(); lp.addWidget(toggle); lp.addWidget(sb)
                param_lay.addWidget(_two_col_row(left_p, strip))

            elif p["widget"] == "combo":
                stored_v = stored.get(key, defs.get(key, p.get("default", "")))
                left_c = QWidget(); left_c.setFixedHeight(_ROW_H)
                lc = QHBoxLayout(left_c); lc.setContentsMargins(14, 1, 2, 1); lc.setSpacing(4)
                clbl = QLabel(p["label"]); clbl.setStyleSheet("color:#999;font-size:10px;")
                combo = QComboBox(); combo.setFixedHeight(22)
                for val, text in p["choices"]:
                    combo.addItem(text, val)
                idx = combo.findData(stored_v)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
                combo.currentIndexChanged.connect(
                    lambda _, e=eid, k=key, w=combo:
                        self._on_effect_param_combo(e, k, w.currentData())
                )
                lc.addWidget(clbl); lc.addStretch(); lc.addWidget(combo)
                right_e = QWidget(); right_e.setFixedHeight(_ROW_H)
                right_e.setStyleSheet("background:#111;")
                param_lay.addWidget(_two_col_row(left_c, right_e))

            elif p["widget"] == "checkbox":
                stored_v = bool(stored.get(key, p.get("default", False)))
                left_c = QWidget(); left_c.setFixedHeight(_ROW_H)
                lc = QHBoxLayout(left_c); lc.setContentsMargins(14, 1, 2, 1); lc.setSpacing(6)
                clbl = QLabel(p["label"]); clbl.setStyleSheet("color:#999;font-size:10px;")
                cb = QCheckBox(); cb.setChecked(stored_v)
                cb.stateChanged.connect(
                    lambda state, e=eid, k=key: self._on_effect_param_checkbox(e, k, state)
                )
                self._checkbox_widgets[(eid, key)] = cb
                lc.addWidget(clbl); lc.addWidget(cb); lc.addStretch()
                right_e = QWidget(); right_e.setFixedHeight(_ROW_H)
                right_e.setStyleSheet("background:#111;")
                param_lay.addWidget(_two_col_row(left_c, right_e))

            elif p["widget"] == "seed":
                stored_v = int(stored.get(key, p.get("default", 0)))
                left_c = QWidget(); left_c.setFixedHeight(_ROW_H)
                lc = QHBoxLayout(left_c); lc.setContentsMargins(14, 1, 2, 1); lc.setSpacing(4)
                clbl = QLabel(p["label"]); clbl.setStyleSheet("color:#999;font-size:10px;")
                sb_seed = QSpinBox()
                sb_seed.setRange(0, 99999); sb_seed.setValue(stored_v)
                sb_seed.setFixedWidth(70); sb_seed.setFixedHeight(22)
                rand_btn = QPushButton("乱")
                rand_btn.setFixedSize(26, 22)
                rand_btn.setToolTip("ランダムなシード値を生成")
                rand_btn.setStyleSheet("font-size:10px;padding:0;color:#aaa;")
                sb_seed.valueChanged.connect(
                    lambda v, e=eid, k=key: self._on_effect_param_seed(e, k, v)
                )
                rand_btn.clicked.connect(
                    lambda _, e=eid, k=key, w=sb_seed: self._randomize_seed(e, k, w)
                )
                lc.addWidget(clbl); lc.addStretch()
                lc.addWidget(sb_seed); lc.addWidget(rand_btn)
                right_e = QWidget(); right_e.setFixedHeight(_ROW_H)
                right_e.setStyleSheet("background:#111;")
                param_lay.addWidget(_two_col_row(left_c, right_e))

            elif p["widget"] == "color_rgba":
                _def = p.get("default", (255, 255, 255, 255))
                r = int(stored.get(f"{key}_r", defs.get(f"{key}_r", _def[0])))
                g = int(stored.get(f"{key}_g", defs.get(f"{key}_g", _def[1])))
                b = int(stored.get(f"{key}_b", defs.get(f"{key}_b", _def[2])))
                a = int(stored.get(f"{key}_a", defs.get(f"{key}_a", _def[3])))
                left_c = QWidget(); left_c.setFixedHeight(_ROW_H)
                lc = QHBoxLayout(left_c); lc.setContentsMargins(14, 1, 2, 1); lc.setSpacing(4)
                clbl = QLabel(p["label"]); clbl.setStyleSheet("color:#999;font-size:10px;")
                col_btn = QPushButton()
                col_btn.setFixedSize(52, 22)
                col_btn.setStyleSheet(
                    f"background:rgba({r},{g},{b},{a});border:1px solid #555;border-radius:3px;"
                )

                def _on_color_pick(_checked=False, _e=eid, _k=key, _btn=col_btn,
                                   _r=r, _g=g, _b=b, _a=a):
                    cur = QColor(_r, _g, _b, _a)
                    c = QColorDialog.getColor(
                        cur, self, "色を選択",
                        QColorDialog.ColorDialogOption.ShowAlphaChannel,
                    )
                    if not c.isValid():
                        return
                    _btn.setStyleSheet(
                        f"background:rgba({c.red()},{c.green()},{c.blue()},{c.alpha()});"
                        "border:1px solid #555;border-radius:3px;"
                    )
                    self._on_effect_param_color(_e, _k, c.red(), c.green(), c.blue(), c.alpha())

                col_btn.clicked.connect(_on_color_pick)
                lc.addWidget(clbl); lc.addStretch(); lc.addWidget(col_btn)
                right_e = QWidget(); right_e.setFixedHeight(_ROW_H)
                right_e.setStyleSheet("background:#111;")
                param_lay.addWidget(_two_col_row(left_c, right_e))

        # Separator inside param container; add container to main layout
        param_lay.addWidget(_thin_sep())
        self._content_lay.addWidget(param_container)

    # ── Clip property keyframe handlers ───────────────────────────────

    def _on_clip_prop_spin(self, key: str, dv: float, scale: float, offset: float) -> None:
        if self._clip is None or self._blocking:
            return
        sv = dv / scale + offset

        # Lock-ratio for scale_x ↔ scale_y (only when no keyframes on both)
        if key in ("scale_x", "scale_y") and self._lock_ratio_checked:
            other = "scale_y" if key == "scale_x" else "scale_x"
            curr  = getattr(self._clip, key, 1.0)
            if curr > 0 and not self._clip.clip_keyframes.get(other, []):
                ratio     = getattr(self._clip, other, 1.0) / curr
                new_other = sv * ratio
                other_p   = next(p for p in _CLIP_PROPS if p["key"] == other)
                info      = self._clip_prop_widgets.get(other)
                if info:
                    self._blocking = True
                    info["spinbox"].setValue((new_other - other_p["offset"]) * other_p["scale"])
                    self._blocking = False
                    setattr(self._clip, other, new_other)

        kf = self._clip.clip_keyframes.get(key, [])
        if kf:
            info = self._clip_prop_widgets.get(key)
            sel  = info["strip"].selected_index() if info else -1
            if 0 <= sel < len(kf):
                kf[sel] = (kf[sel][0], sv)
                self._clip.clip_keyframes[key] = kf
            else:
                self._upsert_clip_kf(key, self._clip_progress, sv)
        else:
            setattr(self._clip, key, sv)
        self.clip_changed.emit()

    def _on_clip_kf_toggle(self, key: str) -> None:
        if self._clip is None:
            return
        info = self._clip_prop_widgets.get(key)
        if info is None:
            return
        kf = self._clip.clip_keyframes.get(key, [])
        if kf:
            from mv_editor.video.effects import interpolate_keyframes
            sv = interpolate_keyframes(kf, self._clip_progress)
            setattr(self._clip, key, sv)
            self._clip.clip_keyframes.pop(key, None)
            info["strip"].set_keyframes([])
            info["toggle"].setText("◇"); info["toggle"].setStyleSheet(_KF_STYLE_OFF)
            self._blocking = True
            info["spinbox"].setValue((sv - info["offset"]) * info["scale"])
            self._blocking = False
        else:
            dv = info["spinbox"].value()
            sv = dv / info["scale"] + info["offset"]
            self._upsert_clip_kf(key, self._clip_progress, sv)
        self.clip_changed.emit()

    def _on_clip_kf_add(self, key: str, t: float) -> None:
        if self._clip is None:
            return
        info = self._clip_prop_widgets.get(key)
        if info is None:
            return
        dv = info["spinbox"].value()
        sv = dv / info["scale"] + info["offset"]
        self._upsert_clip_kf(key, t, sv)
        self.clip_changed.emit()

    def _on_clip_kf_remove(self, key: str, idx: int) -> None:
        if self._clip is None:
            return
        kf = list(self._clip.clip_keyframes.get(key, []))
        if 0 <= idx < len(kf):
            kf.pop(idx)
            self._clip.clip_keyframes[key] = kf
            info = self._clip_prop_widgets.get(key)
            if info:
                info["strip"].set_keyframes([x[0] for x in kf])
                if not kf:
                    info["toggle"].setText("◇"); info["toggle"].setStyleSheet(_KF_STYLE_OFF)
        self.clip_changed.emit()

    def _on_clip_kf_selected(self, key: str, idx: int, scale: float, offset: float) -> None:
        if self._clip is None or idx < 0:
            return
        kf = self._clip.clip_keyframes.get(key, [])
        if 0 <= idx < len(kf):
            info = self._clip_prop_widgets.get(key)
            if info:
                self._blocking = True
                info["spinbox"].setValue((kf[idx][1] - offset) * scale)
                self._blocking = False

    def _frame_tol(self) -> float:
        if self._clip is None or self._clip.duration_ms <= 0:
            return 0.005
        return 1.0 / (_KF_SNAP_FPS * self._clip.duration_ms / 1000.0)

    def _snap_to_frame(self, t: float) -> float:
        if self._clip is None or self._clip.duration_ms <= 0:
            return t
        dur_s = self._clip.duration_ms / 1000.0
        frame = round(t * dur_s * _KF_SNAP_FPS)
        return max(0.0, min(1.0, frame / (_KF_SNAP_FPS * dur_s)))

    def _upsert_clip_kf(self, key: str, t: float, value: float) -> None:
        t = self._snap_to_frame(t)
        tol = self._frame_tol()
        kf = list(self._clip.clip_keyframes.get(key, []))
        for i, (kt, _) in enumerate(kf):
            if abs(kt - t) < tol:
                kf[i] = (t, value); break
        else:
            kf.append((t, value)); kf.sort(key=lambda x: x[0])
        self._clip.clip_keyframes[key] = kf
        info = self._clip_prop_widgets.get(key)
        if info:
            info["strip"].set_keyframes([x[0] for x in kf])
            info["toggle"].setText("◆"); info["toggle"].setStyleSheet(_KF_STYLE_ON)

    # ── Effect parameter keyframe handlers ─────────────────────────────

    def _on_kf_aware_spin(self, eid: str, key: str, dv: float, scale: float) -> None:
        if self._clip is None or self._blocking:
            return
        sv = dv / scale if scale else dv
        kf = self._clip.effect_keyframes.get(eid, {}).get(key, [])
        if kf:
            info = self._kf_widgets.get((eid, key))
            sel  = info["strip"].selected_index() if info else -1
            if 0 <= sel < len(kf):
                kf[sel] = (kf[sel][0], sv)
                self._clip.effect_keyframes[eid][key] = kf
            else:
                self._upsert_eff_kf(eid, key, self._clip_progress, sv)
        else:
            self._clip.effect_params.setdefault(eid, {})[key] = sv
        self.clip_changed.emit()

    def _on_effect_param_combo(self, eid: str, key: str, value: str) -> None:
        if self._clip is None or self._blocking:
            return
        self._clip.effect_params.setdefault(eid, {})[key] = value
        self.clip_changed.emit()

    def _on_effect_param_checkbox(self, eid: str, key: str, state: int) -> None:
        if self._clip is None or self._blocking:
            return
        checked = (state == Qt.CheckState.Checked.value)
        self._clip.effect_params.setdefault(eid, {})[key] = checked
        # beat_sync ↔ random_vary は相互排他
        if checked and key in ("beat_sync", "random_vary"):
            other = "random_vary" if key == "beat_sync" else "beat_sync"
            other_cb = self._checkbox_widgets.get((eid, other))
            if other_cb is not None and other_cb.isChecked():
                self._blocking = True
                other_cb.setChecked(False)
                self._blocking = False
                self._clip.effect_params[eid][other] = False
        self.clip_changed.emit()

    def _on_effect_param_seed(self, eid: str, key: str, value: int) -> None:
        if self._clip is None or self._blocking:
            return
        self._clip.effect_params.setdefault(eid, {})[key] = int(value)
        self.clip_changed.emit()

    def _on_effect_param_color(self, eid: str, key: str, r: int, g: int, b: int, a: int) -> None:
        if self._clip is None or self._blocking:
            return
        ep = self._clip.effect_params.setdefault(eid, {})
        ep[f"{key}_r"] = r
        ep[f"{key}_g"] = g
        ep[f"{key}_b"] = b
        ep[f"{key}_a"] = a
        self.clip_changed.emit()

    def _randomize_seed(self, eid: str, key: str, spinbox: QSpinBox) -> None:
        import random
        spinbox.setValue(random.randint(0, 99999))

    def _on_kf_toggle(self, eid: str, key: str) -> None:
        if self._clip is None:
            return
        info = self._kf_widgets.get((eid, key))
        if not info:
            return
        kf = self._clip.effect_keyframes.get(eid, {}).get(key, [])
        if kf:
            from mv_editor.video.effects import interpolate_keyframes
            sv = interpolate_keyframes(kf, self._clip_progress)
            self._clip.effect_params.setdefault(eid, {})[key] = sv
            self._clip.effect_keyframes.get(eid, {}).pop(key, None)
            info["strip"].set_keyframes([])
            info["toggle"].setText("◇"); info["toggle"].setStyleSheet(_KF_STYLE_OFF)
            self._blocking = True
            info["spinbox"].setValue(sv * info["scale"])
            self._blocking = False
        else:
            dv = info["spinbox"].value()
            sv = dv / info["scale"] if info["scale"] else dv
            self._upsert_eff_kf(eid, key, self._clip_progress, sv)
        self.clip_changed.emit()

    def _on_kf_add(self, eid: str, key: str, t: float) -> None:
        if self._clip is None:
            return
        info = self._kf_widgets.get((eid, key))
        if not info:
            return
        dv = info["spinbox"].value()
        sv = dv / info["scale"] if info["scale"] else dv
        self._upsert_eff_kf(eid, key, t, sv)
        self.clip_changed.emit()

    def _on_kf_remove(self, eid: str, key: str, idx: int) -> None:
        if self._clip is None:
            return
        kf = list(self._clip.effect_keyframes.get(eid, {}).get(key, []))
        if 0 <= idx < len(kf):
            kf.pop(idx)
            self._clip.effect_keyframes[eid][key] = kf
            info = self._kf_widgets.get((eid, key))
            if info:
                info["strip"].set_keyframes([x[0] for x in kf])
                if not kf:
                    info["toggle"].setText("◇"); info["toggle"].setStyleSheet(_KF_STYLE_OFF)
        self.clip_changed.emit()

    def _on_kf_selected(self, eid: str, key: str, idx: int, scale: float) -> None:
        if self._clip is None or idx < 0:
            return
        kf = self._clip.effect_keyframes.get(eid, {}).get(key, [])
        if 0 <= idx < len(kf):
            info = self._kf_widgets.get((eid, key))
            if info:
                self._blocking = True
                info["spinbox"].setValue(kf[idx][1] * scale)
                self._blocking = False

    def _upsert_eff_kf(self, eid: str, key: str, t: float, value: float) -> None:
        t = self._snap_to_frame(t)
        tol = self._frame_tol()
        self._clip.effect_keyframes.setdefault(eid, {})
        kf = list(self._clip.effect_keyframes[eid].get(key, []))
        for i, (kt, _) in enumerate(kf):
            if abs(kt - t) < tol:
                kf[i] = (t, value); break
        else:
            kf.append((t, value)); kf.sort(key=lambda x: x[0])
        self._clip.effect_keyframes[eid][key] = kf
        info = self._kf_widgets.get((eid, key))
        if info:
            info["strip"].set_keyframes([x[0] for x in kf])
            info["toggle"].setText("◆"); info["toggle"].setStyleSheet(_KF_STYLE_ON)

    def _on_select_effect(self, eid: str) -> None:
        self._selected_effect_id = eid
        for e, w in self._effect_header_widgets.items():
            w.setStyleSheet(
                "background:#2a3a50;" if e == eid else "background:#1e2530;"
            )

    def _on_toggle_effect_visible(self, eid: str) -> None:
        if self._clip is None:
            return
        params = self._clip.effect_params.setdefault(eid, {})
        disabled = not params.get("_disabled", False)
        params["_disabled"] = disabled

        btn = self._effect_visible_btns.get(eid)
        if btn:
            btn.setIcon(_make_eye_icon(not disabled))

        container = self._effect_containers.get(eid)
        if container:
            if disabled:
                oe = QGraphicsOpacityEffect()
                oe.setOpacity(0.35)
                container.setGraphicsEffect(oe)
            else:
                container.setGraphicsEffect(None)

        self.clip_changed.emit()

    # ── Motion copy / paste ───────────────────────────────────────────

    def _make_motion_section_header(self) -> QWidget:
        w = _section_header("モーション")
        w.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        w.customContextMenuRequested.connect(
            lambda pos: self._show_motion_context_menu(w.mapToGlobal(pos))
        )
        return w

    def _show_motion_context_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        copy_act = menu.addAction("モーションをコピー")
        copy_act.setEnabled(self._clip is not None)
        copy_act.triggered.connect(self._copy_motion)
        paste_act = menu.addAction("モーションを貼り付け")
        paste_act.setEnabled(_motion_clipboard is not None and self._clip is not None)
        paste_act.triggered.connect(self._paste_motion)
        menu.exec(global_pos)

    def _copy_motion(self) -> None:
        global _motion_clipboard
        if self._clip is None:
            return
        _motion_clipboard = {
            "props": {p["key"]: getattr(self._clip, p["key"]) for p in _CLIP_PROPS},
            "keyframes": copy.deepcopy(self._clip.clip_keyframes),
        }

    def _paste_motion(self) -> None:
        global _motion_clipboard
        if self._clip is None or _motion_clipboard is None:
            return
        for key, val in _motion_clipboard["props"].items():
            if hasattr(self._clip, key):
                setattr(self._clip, key, val)
        self._clip.clip_keyframes = copy.deepcopy(_motion_clipboard["keyframes"])
        self._rebuild_all()
        self.clip_changed.emit()

    # ── Effect copy / paste ────────────────────────────────────────────

    def _make_effects_section_header(self) -> QWidget:
        w = _section_header("エフェクト")
        w.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        w.customContextMenuRequested.connect(
            lambda pos: self._show_paste_menu(w.mapToGlobal(pos))
        )
        return w

    def _show_effect_context_menu(self, eid: str, global_pos: QPoint) -> None:
        menu = QMenu(self)
        copy_act = menu.addAction("コピー")
        copy_act.triggered.connect(lambda: self._copy_effect(eid))
        menu.addSeparator()
        del_act = menu.addAction("削除")
        del_act.triggered.connect(lambda: self._on_remove_effect(eid))
        menu.exec(global_pos)

    def _show_paste_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        paste_act = menu.addAction("貼り付け")
        paste_act.setEnabled(_effect_clipboard is not None and self._clip is not None)
        paste_act.triggered.connect(self._paste_effect)
        menu.exec(global_pos)

    def _copy_effect(self, eid: str) -> None:
        global _effect_clipboard
        if self._clip is None:
            return
        _effect_clipboard = {
            "eid": eid,
            "params": copy.deepcopy(self._clip.effect_params.get(eid, {})),
            "keyframes": copy.deepcopy(self._clip.effect_keyframes.get(eid, {})),
        }

    def _paste_effect(self) -> None:
        global _effect_clipboard
        if self._clip is None or _effect_clipboard is None:
            return
        eid = _effect_clipboard["eid"]
        if eid not in self._clip.effects:
            self._clip.effects.append(eid)
        self._clip.effect_params[eid] = copy.deepcopy(_effect_clipboard["params"])
        self._clip.effect_keyframes[eid] = copy.deepcopy(_effect_clipboard["keyframes"])
        self._rebuild_all()
        self.clip_changed.emit()

    @Slot()
    def _on_copy_shortcut(self) -> None:
        fw = QApplication.focusWidget()
        if isinstance(fw, (QLineEdit, QAbstractSpinBox)):
            return
        if self._selected_effect_id:
            self._copy_effect(self._selected_effect_id)

    @Slot()
    def _on_paste_shortcut(self) -> None:
        fw = QApplication.focusWidget()
        if isinstance(fw, (QLineEdit, QAbstractSpinBox)):
            return
        self._paste_effect()

    def _on_remove_effect(self, eid: str) -> None:
        if self._clip is None:
            return
        if eid in self._clip.effects:
            self._clip.effects.remove(eid)
        self._clip.effect_params.pop(eid, None)
        self._clip.effect_keyframes.pop(eid, None)
        self._rebuild_all()
        self.clip_changed.emit()

    # ── Text clip UI ───────────────────────────────────────────────────

    def _rebuild_visualizer(self) -> None:
        clip = self._clip
        from mv_editor.video.effects import EFFECT_PARAM_UI, EFFECT_DEFAULTS, interpolate_keyframes

        eid    = "visualizer"
        schema = EFFECT_PARAM_UI.get(eid, [])
        defs   = EFFECT_DEFAULTS.get(eid, {})
        stored = clip.effect_params.get(eid, {})

        # ── モーション ──────────────────────────────────────────────
        self._content_lay.addWidget(self._make_motion_section_header())
        for p in _CLIP_PROPS:
            if p["key"] == "speed":
                continue
            self._content_lay.addWidget(self._make_clip_prop_row(p))
            if p["key"] == "scale_y":
                self._content_lay.addWidget(self._make_lock_ratio_row())
        self._content_lay.addWidget(_thin_sep())

        # ── ビジュアライザ設定 ──────────────────────────────────────
        self._content_lay.addWidget(_section_header("ビジュアライザ設定"))
        self._viz_grad_widgets: list[QWidget] = []   # toggled when gradient != none

        for p in schema:
            key       = p["key"]
            stored_val = stored.get(key, defs.get(key, p.get("default", 0)))

            if p["widget"] == "spin":
                sc      = p.get("scale", 1.0)
                kf_list = clip.effect_keyframes.get(eid, {}).get(key, [])
                has_kf  = bool(kf_list)
                dv = (interpolate_keyframes(kf_list, self._clip_progress) if has_kf
                      else float(stored_val)) * sc

                sb = QDoubleSpinBox()
                sb.setRange(p["min"], p["max"]); sb.setSingleStep(p["step"])
                sb.setDecimals(p["decimals"]); sb.setSuffix(p.get("suffix", ""))
                sb.setMinimumWidth(72); sb.setFixedHeight(22); sb.setValue(dv)

                toggle = QPushButton("◆" if has_kf else "◇")
                toggle.setFixedSize(14, 14)
                toggle.setStyleSheet(_KF_STYLE_ON if has_kf else _KF_STYLE_OFF)
                toggle.setToolTip("キーフレームのON/OFF")

                strip = KeyframeStrip()
                strip.set_keyframes([x[0] for x in kf_list])
                strip.set_playhead(self._clip_progress)
                strip.setFixedHeight(_ROW_H)

                self._kf_widgets[(eid, key)] = {
                    "strip": strip, "spinbox": sb, "scale": sc, "toggle": toggle,
                }
                sb.valueChanged.connect(
                    lambda v, e=eid, k=key, s=sc: self._on_kf_aware_spin(e, k, v, s))
                toggle.clicked.connect(
                    lambda _, e=eid, k=key: self._on_kf_toggle(e, k))
                strip.add_requested.connect(
                    lambda t, e=eid, k=key: self._on_kf_add(e, k, t))
                strip.remove_requested.connect(
                    lambda i, e=eid, k=key: self._on_kf_remove(e, k, i))
                strip.selected.connect(
                    lambda i, e=eid, k=key, s=sc: self._on_kf_selected(e, k, i, s))
                strip.moved.connect(
                    lambda oi, nt, e=eid, k=key: self._on_kf_move(e, k, oi, nt))
                strip.playhead_dragged.connect(self._on_strip_playhead_dragged)
                strip.zoom_changed.connect(self._sync_kf_zoom)

                left_p = QWidget(); left_p.setFixedHeight(_ROW_H)
                lp = QHBoxLayout(left_p); lp.setContentsMargins(14, 1, 2, 1); lp.setSpacing(2)
                plbl = QLabel(p["label"]); plbl.setStyleSheet("color:#999;font-size:10px;")
                lp.addWidget(plbl); lp.addStretch(); lp.addWidget(toggle); lp.addWidget(sb)
                self._content_lay.addWidget(_two_col_row(left_p, strip))

            elif p["widget"] == "combo":
                stored_v = stored.get(key, defs.get(key, p.get("default", "")))
                left_c = QWidget(); left_c.setFixedHeight(_ROW_H)
                lc = QHBoxLayout(left_c); lc.setContentsMargins(14, 1, 2, 1); lc.setSpacing(4)
                clbl = QLabel(p["label"]); clbl.setStyleSheet("color:#999;font-size:10px;")
                combo = QComboBox(); combo.setFixedHeight(22)
                for val, text in p["choices"]:
                    combo.addItem(text, val)
                idx = combo.findData(stored_v)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
                combo.currentIndexChanged.connect(
                    lambda _, e=eid, k=key, w=combo:
                        self._on_effect_param_combo(e, k, w.currentData()))
                if key == "viz_gradient":
                    combo.currentIndexChanged.connect(
                        lambda _, w=combo: self._update_viz_grad_visibility(w.currentData()))
                if key == "viz_color_count":
                    combo.currentIndexChanged.connect(
                        lambda _, w=combo: self._update_viz_color_count(w.currentData()))
                lc.addWidget(clbl); lc.addStretch(); lc.addWidget(combo)
                right_e = QWidget(); right_e.setFixedHeight(_ROW_H)
                right_e.setStyleSheet("background:#111;")
                _row_w = _two_col_row(left_c, right_e)
                self._content_lay.addWidget(_row_w)
                if key == "viz_color_count":
                    self._viz_grad_widgets.append(_row_w)

            elif p["widget"] == "checkbox":
                stored_v = bool(stored.get(key, p.get("default", False)))
                left_c = QWidget(); left_c.setFixedHeight(_ROW_H)
                lc = QHBoxLayout(left_c); lc.setContentsMargins(14, 1, 2, 1); lc.setSpacing(6)
                clbl = QLabel(p["label"]); clbl.setStyleSheet("color:#999;font-size:10px;")
                cb = QCheckBox(); cb.setChecked(stored_v)
                cb.stateChanged.connect(
                    lambda state, e=eid, k=key: self._on_effect_param_checkbox(e, k, state)
                )
                lc.addWidget(clbl); lc.addWidget(cb); lc.addStretch()
                right_e = QWidget(); right_e.setFixedHeight(_ROW_H)
                right_e.setStyleSheet("background:#111;")
                self._content_lay.addWidget(_two_col_row(left_c, right_e))

        # Gradient stop bar (visual editor)
        from mv_editor.video.effects import EFFECT_DEFAULTS as _GDED
        _gvp  = clip.effect_params.get("visualizer", {})
        _gdef = _GDED.get("visualizer", {})
        _grad_colors = [
            QColor(int(_gvp.get("color_r",  _gdef.get("color_r",  0))),
                   int(_gvp.get("color_g",  _gdef.get("color_g",  200))),
                   int(_gvp.get("color_b",  _gdef.get("color_b",  255)))),
            QColor(int(_gvp.get("color2_r", _gdef.get("color2_r", 255))),
                   int(_gvp.get("color2_g", _gdef.get("color2_g", 100))),
                   int(_gvp.get("color2_b", _gdef.get("color2_b", 0)))),
            QColor(int(_gvp.get("color3_r", _gdef.get("color3_r", 255))),
                   int(_gvp.get("color3_g", _gdef.get("color3_g", 255))),
                   int(_gvp.get("color3_b", _gdef.get("color3_b", 255)))),
        ]
        _grad_pos = [
            float(_gvp.get("color1_pos", _gdef.get("color1_pos", 0.0))),
            float(_gvp.get("color2_pos", _gdef.get("color2_pos", 0.5))),
            float(_gvp.get("color3_pos", _gdef.get("color3_pos", 1.0))),
        ]
        _color_count = int(_gvp.get("viz_color_count", _gdef.get("viz_color_count", 3)))
        grad_bar = GradientStopBar()
        grad_bar.set_stops(_grad_colors, _grad_pos)
        grad_bar.set_stop_count(_color_count)
        grad_bar.positions_changed.connect(self._on_viz_grad_positions_changed)
        grad_bar.color_changed.connect(self._on_viz_grad_color_changed)
        self._grad_bar = grad_bar

        bar_wrap = QWidget()
        bw_lay = QHBoxLayout(bar_wrap)
        bw_lay.setContentsMargins(14, 4, 14, 4)
        bw_lay.addWidget(grad_bar)

        hint_lbl = QLabel("ドラッグで位置を変更  ／  ダブルクリックで色を変更")
        hint_lbl.setStyleSheet("color:#555;font-size:9px;padding:0 14px 4px;")

        self._viz_grad_widgets += [bar_wrap, hint_lbl]
        _grad_visible = _gvp.get("viz_gradient", _gdef.get("viz_gradient", "none")) != "none"
        for _w in self._viz_grad_widgets:
            _w.setVisible(_grad_visible)

        self._content_lay.addWidget(bar_wrap)
        self._content_lay.addWidget(hint_lbl)
        self._content_lay.addWidget(_thin_sep())

        # ── エフェクト ──────────────────────────────────────────────
        self._content_lay.addWidget(self._make_effects_section_header())
        if not clip.effects:
            ph = QLabel("(エフェクトなし)")
            ph.setStyleSheet("color:#666;font-size:10px;padding:4px 14px;")
            self._content_lay.addWidget(ph)
        else:
            from mv_editor.gui.widgets.effects_panel import EFFECT_LABELS
            for eid2 in clip.effects:
                self._add_effect_rows(eid2, EFFECT_PARAM_UI, EFFECT_DEFAULTS, EFFECT_LABELS)

        self._content_lay.addStretch()

    def _rebuild_text(self) -> None:
        clip = self._clip

        # ── テキスト section ──────────────────────────────────────────
        self._content_lay.addWidget(_section_header("テキスト"))

        # 表示内容 row
        left_t = QWidget(); left_t.setFixedHeight(_ROW_H)
        lt = QHBoxLayout(left_t); lt.setContentsMargins(14, 1, 2, 1); lt.setSpacing(4)
        lt.addWidget(QLabel("テキスト内容"))
        lt.itemAt(0).widget().setStyleSheet("color:#999;font-size:10px;")
        right_t = QWidget(); right_t.setFixedHeight(_ROW_H)
        rt = QHBoxLayout(right_t); rt.setContentsMargins(4, 2, 4, 2)
        self._text_content_edit = QLineEdit(clip.text_content)
        self._text_content_edit.setFixedHeight(22)
        self._text_content_edit.setStyleSheet("font-size:11px;")
        rt.addWidget(self._text_content_edit)
        self._content_lay.addWidget(_two_col_row(left_t, right_t))

        # フォント row
        left_f = QWidget(); left_f.setFixedHeight(_ROW_H)
        lf = QHBoxLayout(left_f); lf.setContentsMargins(14, 1, 2, 1); lf.setSpacing(4)
        lf.addWidget(QLabel("フォント"))
        lf.itemAt(0).widget().setStyleSheet("color:#999;font-size:10px;")
        right_f = QWidget(); right_f.setFixedHeight(_ROW_H)
        rf = QHBoxLayout(right_f); rf.setContentsMargins(4, 2, 4, 2)
        self._font_combo = QFontComboBox()
        self._font_combo.setFixedHeight(22)
        from PySide6.QtGui import QFont
        self._font_combo.setCurrentFont(QFont(clip.font_family))
        rf.addWidget(self._font_combo)
        self._content_lay.addWidget(_two_col_row(left_f, right_f))

        self._content_lay.addWidget(_thin_sep())

        # ── 文字色・背景色 sections (gradient-aware) ─────────────────
        self._build_text_grad_section(is_bg=False)
        self._content_lay.addWidget(_thin_sep())
        self._build_text_grad_section(is_bg=True)

        # 装飾 row
        left_d = QWidget(); left_d.setFixedHeight(_ROW_H)
        ld = QHBoxLayout(left_d); ld.setContentsMargins(14, 1, 2, 1); ld.setSpacing(4)
        deco_lbl = QLabel("装飾"); deco_lbl.setStyleSheet("color:#999;font-size:10px;")
        ld.addWidget(deco_lbl); ld.addStretch()

        right_d = QWidget(); right_d.setFixedHeight(_ROW_H)
        rd = QHBoxLayout(right_d); rd.setContentsMargins(4, 2, 4, 2); rd.setSpacing(6)
        self._bold_cb = QCheckBox("B")
        self._bold_cb.setStyleSheet("font-weight:bold;font-size:11px;color:#ccc;")
        self._bold_cb.setChecked(clip.text_bold)
        self._italic_cb = QCheckBox("I")
        self._italic_cb.setStyleSheet("font-style:italic;font-size:11px;color:#ccc;")
        self._italic_cb.setChecked(clip.text_italic)
        self._underline_cb = QCheckBox("U")
        self._underline_cb.setStyleSheet("text-decoration:underline;font-size:11px;color:#ccc;")
        self._underline_cb.setChecked(clip.text_underline)
        rd.addWidget(self._bold_cb)
        rd.addWidget(self._italic_cb)
        rd.addWidget(self._underline_cb)
        rd.addStretch()
        self._content_lay.addWidget(_two_col_row(left_d, right_d))

        self._content_lay.addWidget(_thin_sep())

        # ── サイズ・配置 section ──────────────────────────────────────
        self._content_lay.addWidget(_section_header("サイズ・配置"))
        for p in _TEXT_PROPS:
            self._content_lay.addWidget(self._make_clip_prop_row(p))

        # 自動配置ボタン
        btn_row = QWidget(); btn_row.setFixedHeight(28)
        br_lay = QHBoxLayout(btn_row)
        br_lay.setContentsMargins(14, 2, 4, 2); br_lay.setSpacing(4)
        auto_btn = QPushButton("⊕ 中央に配置")
        auto_btn.setFixedHeight(22)
        auto_btn.setToolTip("テキストを画面中央に配置")
        auto_btn.clicked.connect(lambda: self.align_requested.emit("center"))
        br_lay.addWidget(auto_btn)
        br_lay.addStretch()
        self._content_lay.addWidget(btn_row)

        self._content_lay.addWidget(_thin_sep())

        # ── 境界線 section ────────────────────────────────────────────
        self._build_border_section()

        self._content_lay.addWidget(_thin_sep())

        # ── エフェクト section ────────────────────────────────────────
        self._content_lay.addWidget(self._make_effects_section_header())
        if not clip.effects:
            ph = QLabel("(エフェクトなし — タイムラインのクリップにドロップして追加)")
            ph.setStyleSheet("color:#666;font-size:10px;padding:4px 14px;")
            ph.setWordWrap(True)
            self._content_lay.addWidget(ph)
        else:
            from mv_editor.video.effects import EFFECT_PARAM_UI, EFFECT_DEFAULTS
            from mv_editor.gui.widgets.effects_panel import EFFECT_LABELS
            for eid in clip.effects:
                self._add_effect_rows(eid, EFFECT_PARAM_UI, EFFECT_DEFAULTS, EFFECT_LABELS)

        self._content_lay.addStretch()

        # Connect text-specific signals AFTER setting initial values
        self._text_content_edit.textChanged.connect(self._on_text_content_changed)
        self._font_combo.currentFontChanged.connect(self._on_font_changed)
        self._bold_cb.toggled.connect(lambda v: self._on_text_style_changed("text_bold", v))
        self._italic_cb.toggled.connect(lambda v: self._on_text_style_changed("text_italic", v))
        self._underline_cb.toggled.connect(lambda v: self._on_text_style_changed("text_underline", v))

    def _on_text_content_changed(self, text: str) -> None:
        if self._clip is None or self._blocking:
            return
        self._clip.text_content = text
        self.clip_changed.emit()

    def _on_font_changed(self, font) -> None:
        if self._clip is None or self._blocking:
            return
        self._clip.font_family = font.family()
        self.clip_changed.emit()

    def _on_text_style_changed(self, attr: str, value: bool) -> None:
        if self._clip is None or self._blocking:
            return
        setattr(self._clip, attr, value)
        self.clip_changed.emit()

    def _make_color_row_widget(self, label: str, attr: str) -> QWidget:
        """Create a color-picker row and return it (does NOT add to layout)."""
        rgba = getattr(self._clip, attr, (255, 255, 255, 255))

        left = QWidget(); left.setFixedHeight(_ROW_H)
        ll = QHBoxLayout(left); ll.setContentsMargins(14, 1, 2, 1); ll.setSpacing(4)
        lbl = QLabel(label); lbl.setStyleSheet("color:#999;font-size:10px;")
        ll.addWidget(lbl); ll.addStretch()

        btn = QPushButton()
        btn.setFixedSize(48, 16)
        btn.setStyleSheet(_rgba_btn_style(*rgba))

        def _pick(_checked: bool = False, _attr: str = attr, _btn: QPushButton = btn) -> None:
            if self._clip is None:
                return
            cur = QColor(*getattr(self._clip, _attr))
            c = QColorDialog.getColor(
                cur, self, "色を選択",
                QColorDialog.ColorDialogOption.ShowAlphaChannel,
            )
            if c.isValid():
                new_rgba = (c.red(), c.green(), c.blue(), c.alpha())
                setattr(self._clip, _attr, new_rgba)
                _btn.setStyleSheet(_rgba_btn_style(*new_rgba))
                self.clip_changed.emit()

        btn.clicked.connect(_pick)

        right = QWidget(); right.setFixedHeight(_ROW_H)
        rl = QHBoxLayout(right); rl.setContentsMargins(4, 2, 4, 2)
        rl.addWidget(btn); rl.addStretch()

        return _two_col_row(left, right)

    def _add_color_row(self, label: str, attr: str) -> None:
        self._content_lay.addWidget(self._make_color_row_widget(label, attr))

    def _add_viz_color_row(
        self, label: str, r_key: str, g_key: str, b_key: str,
        pos_key: str | None = None,
    ) -> None:
        from mv_editor.video.effects import EFFECT_DEFAULTS as _ED
        _POS_DEFAULTS = {"color1_pos": 0.0, "color2_pos": 0.5, "color3_pos": 1.0}
        vp   = self._clip.effect_params.get("visualizer", {})
        defs = _ED.get("visualizer", {})
        r = int(vp.get(r_key, defs.get(r_key, 128)))
        g = int(vp.get(g_key, defs.get(g_key, 128)))
        b = int(vp.get(b_key, defs.get(b_key, 128)))

        left = QWidget(); left.setFixedHeight(_ROW_H)
        ll = QHBoxLayout(left); ll.setContentsMargins(14, 1, 2, 1); ll.setSpacing(4)
        lbl = QLabel(label); lbl.setStyleSheet("color:#999;font-size:10px;")
        ll.addWidget(lbl); ll.addStretch()

        btn = QPushButton()
        btn.setFixedSize(48, 16)
        btn.setStyleSheet(_rgba_btn_style(r, g, b, 255))

        def _pick(_checked=False, _rk=r_key, _gk=g_key, _bk=b_key, _btn=btn):
            if self._clip is None:
                return
            from mv_editor.video.effects import EFFECT_DEFAULTS as ED2
            vp2  = self._clip.effect_params.get("visualizer", {})
            d2   = ED2.get("visualizer", {})
            cur  = QColor(int(vp2.get(_rk, d2.get(_rk, 128))),
                          int(vp2.get(_gk, d2.get(_gk, 128))),
                          int(vp2.get(_bk, d2.get(_bk, 128))))
            c = QColorDialog.getColor(cur, self, "色を選択")
            if c.isValid():
                vp3 = self._clip.effect_params.setdefault("visualizer", {})
                vp3[_rk] = c.red(); vp3[_gk] = c.green(); vp3[_bk] = c.blue()
                _btn.setStyleSheet(_rgba_btn_style(c.red(), c.green(), c.blue(), 255))
                self.clip_changed.emit()

        btn.clicked.connect(_pick)

        right = QWidget(); right.setFixedHeight(_ROW_H)
        rl = QHBoxLayout(right); rl.setContentsMargins(4, 2, 4, 2); rl.setSpacing(4)
        rl.addWidget(btn)

        if pos_key is not None:
            pos_default = _POS_DEFAULTS.get(pos_key, 0.0)
            pos_val = float(vp.get(pos_key, defs.get(pos_key, pos_default))) * 100.0
            pos_sb = QDoubleSpinBox()
            pos_sb.setRange(0.0, 100.0)
            pos_sb.setSingleStep(5.0)
            pos_sb.setDecimals(0)
            pos_sb.setSuffix(" %")
            pos_sb.setFixedHeight(22)
            pos_sb.setMinimumWidth(62)
            pos_sb.setValue(pos_val)
            pos_sb.valueChanged.connect(
                lambda v, pk=pos_key: self._on_viz_color_pos_changed(pk, v))
            rl.addWidget(pos_sb)

        rl.addStretch()
        self._content_lay.addWidget(_two_col_row(left, right))

    def _on_viz_color_pos_changed(self, pos_key: str, val: float) -> None:
        if self._clip is None:
            return
        vp = self._clip.effect_params.setdefault("visualizer", {})
        vp[pos_key] = val / 100.0
        self.clip_changed.emit()

    # ── text/bg gradient section ──────────────────────────────────────

    def _build_text_grad_section(self, is_bg: bool = False) -> None:
        """Build gradient section for text color (is_bg=False) or background (is_bg=True)."""
        clip = self._clip
        pfx       = "text_bg" if is_bg else "text"
        hdr_lbl   = "背景色" if is_bg else "文字色"
        c1_attr   = f"{pfx}_color"
        c2_attr   = f"{pfx}_color2"
        c3_attr   = f"{pfx}_color3"
        grad_attr = f"{pfx}_gradient"
        cnt_attr  = f"{pfx}_color_count"
        p1_attr   = f"{pfx}_color1_pos"
        p2_attr   = f"{pfx}_color2_pos"
        p3_attr   = f"{pfx}_color3_pos"
        gws_key   = f"_{pfx}_grad_widgets"
        g3ws_key  = f"_{pfx}_grad3_widgets"
        bar_key   = f"_{pfx}_grad_bar"
        nws_key   = f"_{pfx}_none_widgets"
        dws_key   = f"_{pfx}_diag_widgets"
        angle_attr = f"{pfx}_diagonal_angle"

        self._content_lay.addWidget(_section_header(hdr_lbl))

        grad_ws:  list[QWidget] = []
        grad3_ws: list[QWidget] = []
        none_ws:  list[QWidget] = []
        diag_ws:  list[QWidget] = []
        setattr(self, gws_key,  grad_ws)
        setattr(self, g3ws_key, grad3_ws)
        setattr(self, nws_key,  none_ws)
        setattr(self, dws_key,  diag_ws)

        # グラデーション combo
        cur_grad = getattr(clip, grad_attr, "none")
        grad_combo = QComboBox(); grad_combo.setFixedHeight(22)
        for v, t in [("none", "なし"), ("horizontal", "横"), ("vertical", "縦"), ("diagonal", "斜め")]:
            grad_combo.addItem(t, v)
        idx = grad_combo.findData(cur_grad)
        if idx >= 0:
            grad_combo.setCurrentIndex(idx)

        def _on_grad(_, _wc=grad_combo, _ga=grad_attr, _gwk=gws_key, _nwk=nws_key, _dwk=dws_key):
            val = _wc.currentData()
            if not self._clip or self._blocking:
                return
            setattr(self._clip, _ga, val)
            self.clip_changed.emit()
            vis = val != "none"
            for w in getattr(self, _gwk, []):
                w.setVisible(vis)
            for w in getattr(self, _nwk, []):
                w.setVisible(not vis)
            for w in getattr(self, _dwk, []):
                w.setVisible(val == "diagonal")

        grad_combo.currentIndexChanged.connect(_on_grad)

        lc = QWidget(); lc.setFixedHeight(_ROW_H)
        ll = QHBoxLayout(lc); ll.setContentsMargins(14, 1, 2, 1); ll.setSpacing(4)
        lb = QLabel("グラデーション"); lb.setStyleSheet("color:#999;font-size:10px;")
        ll.addWidget(lb); ll.addStretch(); ll.addWidget(grad_combo)
        rc = QWidget(); rc.setFixedHeight(_ROW_H); rc.setStyleSheet("background:#111;")
        self._content_lay.addWidget(_two_col_row(lc, rc))

        # 角度 spinbox [shown only when gradient=diagonal]
        cur_angle = int(getattr(clip, angle_attr, 45))
        angle_spin = QSpinBox(); angle_spin.setFixedHeight(22)
        angle_spin.setRange(0, 359); angle_spin.setSuffix("°")
        angle_spin.setValue(cur_angle)

        def _on_angle(val, _aa=angle_attr):
            if not self._clip or self._blocking:
                return
            setattr(self._clip, _aa, float(val))
            self.clip_changed.emit()

        angle_spin.valueChanged.connect(_on_angle)

        lac = QWidget(); lac.setFixedHeight(_ROW_H)
        lla = QHBoxLayout(lac); lla.setContentsMargins(14, 1, 2, 1); lla.setSpacing(4)
        lba = QLabel("角度"); lba.setStyleSheet("color:#999;font-size:10px;")
        lla.addWidget(lba); lla.addStretch(); lla.addWidget(angle_spin)
        rac = QWidget(); rac.setFixedHeight(_ROW_H); rac.setStyleSheet("background:#111;")
        angle_row = _two_col_row(lac, rac)
        self._content_lay.addWidget(angle_row)
        diag_ws.append(angle_row)

        # カラー 1 [hidden when gradient != none]
        c1_row = self._make_color_row_widget("カラー", c1_attr)
        self._content_lay.addWidget(c1_row)
        none_ws.append(c1_row)

        # カラー数 combo [hidden when gradient=none]
        cur_cnt = int(getattr(clip, cnt_attr, 2))
        cnt_combo = QComboBox(); cnt_combo.setFixedHeight(22)
        for v, t in [("2", "2色"), ("3", "3色")]:
            cnt_combo.addItem(t, v)
        idx2 = cnt_combo.findData(str(cur_cnt))
        if idx2 >= 0:
            cnt_combo.setCurrentIndex(idx2)

        def _on_cnt(_, _wc=cnt_combo, _ca=cnt_attr, _bk=bar_key):
            val = _wc.currentData()
            if not self._clip or self._blocking:
                return
            setattr(self._clip, _ca, int(val))
            self.clip_changed.emit()
            bar = getattr(self, _bk, None)
            if bar:
                bar.set_stop_count(int(val))

        cnt_combo.currentIndexChanged.connect(_on_cnt)

        lcc = QWidget(); lcc.setFixedHeight(_ROW_H)
        llc = QHBoxLayout(lcc); llc.setContentsMargins(14, 1, 2, 1); llc.setSpacing(4)
        lbc = QLabel("カラー数"); lbc.setStyleSheet("color:#999;font-size:10px;")
        llc.addWidget(lbc); llc.addStretch(); llc.addWidget(cnt_combo)
        rcc = QWidget(); rcc.setFixedHeight(_ROW_H); rcc.setStyleSheet("background:#111;")
        cnt_row = _two_col_row(lcc, rcc)
        self._content_lay.addWidget(cnt_row)
        grad_ws.append(cnt_row)


        # GradientStopBar
        c1 = QColor(*getattr(clip, c1_attr, (255, 255, 255, 255)))
        c2 = QColor(*getattr(clip, c2_attr, (255, 255, 255, 255)))
        c3 = QColor(*getattr(clip, c3_attr, (255, 255, 255, 255)))
        ps = [
            float(getattr(clip, p1_attr, 0.0)),
            float(getattr(clip, p2_attr, 1.0)),
            float(getattr(clip, p3_attr, 1.0)),
        ]
        bar = GradientStopBar()
        bar.set_stops([c1, c2, c3], ps)
        bar.set_stop_count(cur_cnt)
        setattr(self, bar_key, bar)

        def _on_bar_pos(positions, _p1=p1_attr, _p2=p2_attr, _p3=p3_attr):
            if not self._clip:
                return
            setattr(self._clip, _p1, positions[0])
            setattr(self._clip, _p2, positions[1])
            setattr(self._clip, _p3, positions[2])
            self.clip_changed.emit()

        def _on_bar_color(idx, color, _c1=c1_attr, _c2=c2_attr, _c3=c3_attr):
            if not self._clip:
                return
            attrs = [_c1, _c2, _c3]
            if 0 <= idx < len(attrs):
                setattr(self._clip, attrs[idx],
                        (color.red(), color.green(), color.blue(), color.alpha()))
            self.clip_changed.emit()

        bar.positions_changed.connect(_on_bar_pos)
        bar.color_changed.connect(_on_bar_color)

        bar_wrap = QWidget()
        bw = QHBoxLayout(bar_wrap)
        bw.setContentsMargins(14, 4, 14, 4)
        bw.addWidget(bar)
        hint = QLabel("ドラッグで位置を変更  ／  ダブルクリックで色を変更")
        hint.setStyleSheet("color:#555;font-size:9px;padding:0 14px 4px;")
        grad_ws += [bar_wrap, hint]
        self._content_lay.addWidget(bar_wrap)
        self._content_lay.addWidget(hint)

        # Initial visibility
        vis = cur_grad != "none"
        for w in grad_ws:
            w.setVisible(vis)
        for w in none_ws:
            w.setVisible(not vis)
        for w in diag_ws:
            w.setVisible(cur_grad == "diagonal")

    def _update_viz_color_count(self, value: str) -> None:
        bar = getattr(self, "_grad_bar", None)
        if bar is not None:
            bar.set_stop_count(int(value))

    def _update_viz_grad_visibility(self, grad_value: str) -> None:
        visible = grad_value != "none"
        for w in getattr(self, "_viz_grad_widgets", []):
            w.setVisible(visible)

    def _on_viz_grad_positions_changed(self, positions: list) -> None:
        if self._clip is None:
            return
        vp = self._clip.effect_params.setdefault("visualizer", {})
        vp["color1_pos"] = positions[0]
        vp["color2_pos"] = positions[1]
        vp["color3_pos"] = positions[2]
        self.clip_changed.emit()

    def _build_border_section(self) -> None:
        """Build the 境界線 section supporting up to 2 layers."""
        clip = self._clip
        border2_active = getattr(clip, 'border2_active', False)

        # ── 境界線 1 header with + button ────────────────────────────────
        hdr1 = QWidget(); hdr1.setFixedHeight(_HDR_H)
        hdr1.setStyleSheet("background:#1a2230;")
        hdr1_lay = QHBoxLayout(hdr1); hdr1_lay.setContentsMargins(6, 0, 4, 0)
        lbl1 = QLabel("境界線 1")
        lbl1.setStyleSheet("color:#88aaff;font-size:10px;font-weight:bold;background:transparent;")
        hdr1_lay.addWidget(lbl1); hdr1_lay.addStretch()
        if not border2_active:
            add_btn = QPushButton("+")
            add_btn.setFixedSize(16, 16)
            add_btn.setStyleSheet(
                "QPushButton{color:#88aaff;font-size:11px;font-weight:bold;"
                "background:transparent;border:1px solid #334;border-radius:2px;padding:0;}"
                "QPushButton:hover{background:#223;}"
            )
            add_btn.setToolTip("境界線を追加")
            def _on_add():
                if not self._clip or self._blocking:
                    return
                self._clip.border2_active = True
                self._clip.border2_enabled = True
                self.set_clip(self._clip)
            add_btn.clicked.connect(_on_add)
            hdr1_lay.addWidget(add_btn)
        self._content_lay.addWidget(hdr1)
        self._build_one_border_controls("border")

        # ── 境界線 2 section (if active) ──────────────────────────────────
        if border2_active:
            hdr2 = QWidget(); hdr2.setFixedHeight(_HDR_H)
            hdr2.setStyleSheet("background:#1a2230;")
            hdr2_lay = QHBoxLayout(hdr2); hdr2_lay.setContentsMargins(6, 0, 4, 0)
            lbl2 = QLabel("境界線 2")
            lbl2.setStyleSheet("color:#88aaff;font-size:10px;font-weight:bold;background:transparent;")
            hdr2_lay.addWidget(lbl2); hdr2_lay.addStretch()
            rm_btn = QPushButton("−")
            rm_btn.setFixedSize(16, 16)
            rm_btn.setStyleSheet(
                "QPushButton{color:#f06060;font-size:11px;font-weight:bold;"
                "background:transparent;border:1px solid #644;border-radius:2px;padding:0;}"
                "QPushButton:hover{background:#322;}"
            )
            rm_btn.setToolTip("境界線 2 を削除")
            def _on_remove():
                if not self._clip or self._blocking:
                    return
                self._clip.border2_active = False
                self._clip.border2_enabled = False
                self.set_clip(self._clip)
            rm_btn.clicked.connect(_on_remove)
            hdr2_lay.addWidget(rm_btn)
            self._content_lay.addWidget(hdr2)
            self._build_one_border_controls("border2")

    def _build_one_border_controls(self, prefix: str) -> None:
        """Build all controls for one border layer (prefix = 'border' or 'border2')."""
        clip = self._clip
        pf = prefix

        # ── Enable checkbox ──────────────────────────────────────────────
        enabled = getattr(clip, f'{pf}_enabled', False)
        left_cb = QWidget(); left_cb.setFixedHeight(_ROW_H)
        lcb = QHBoxLayout(left_cb); lcb.setContentsMargins(14, 1, 2, 1); lcb.setSpacing(4)
        lbl_cb = QLabel("有効"); lbl_cb.setStyleSheet("color:#999;font-size:10px;")
        lcb.addWidget(lbl_cb); lcb.addStretch()
        right_cb = QWidget(); right_cb.setFixedHeight(_ROW_H)
        rcb = QHBoxLayout(right_cb); rcb.setContentsMargins(4, 2, 4, 2)
        enable_cb = QCheckBox(); enable_cb.setChecked(enabled)
        rcb.addWidget(enable_cb); rcb.addStretch()
        enable_row = _two_col_row(left_cb, right_cb)
        self._content_lay.addWidget(enable_row)

        # ── Collapsible content widgets ──────────────────────────────────
        border_widgets: list[QWidget] = []

        # 幅
        cur_w = float(getattr(clip, f'{pf}_width', 4.0))
        width_spin = QSpinBox(); width_spin.setFixedHeight(22)
        width_spin.setRange(1, 300); width_spin.setSuffix(" px"); width_spin.setValue(int(cur_w))
        lw = QWidget(); lw.setFixedHeight(_ROW_H)
        llw = QHBoxLayout(lw); llw.setContentsMargins(14, 1, 2, 1); llw.setSpacing(4)
        lb_w = QLabel("幅"); lb_w.setStyleSheet("color:#999;font-size:10px;")
        llw.addWidget(lb_w); llw.addStretch(); llw.addWidget(width_spin)
        rw = QWidget(); rw.setFixedHeight(_ROW_H); rw.setStyleSheet("background:#111;")
        width_row = _two_col_row(lw, rw)
        self._content_lay.addWidget(width_row)
        border_widgets.append(width_row)

        # グラデーション combo
        cur_grad = getattr(clip, f'{pf}_gradient', 'none')
        grad_combo = QComboBox(); grad_combo.setFixedHeight(22)
        for v, t in [("none", "なし"), ("horizontal", "横"), ("vertical", "縦"), ("diagonal", "斜め")]:
            grad_combo.addItem(t, v)
        idx = grad_combo.findData(cur_grad)
        if idx >= 0:
            grad_combo.setCurrentIndex(idx)
        lg_c = QWidget(); lg_c.setFixedHeight(_ROW_H)
        llg = QHBoxLayout(lg_c); llg.setContentsMargins(14, 1, 2, 1); llg.setSpacing(4)
        lb_g = QLabel("グラデーション"); lb_g.setStyleSheet("color:#999;font-size:10px;")
        llg.addWidget(lb_g); llg.addStretch(); llg.addWidget(grad_combo)
        rg_c = QWidget(); rg_c.setFixedHeight(_ROW_H); rg_c.setStyleSheet("background:#111;")
        grad_row = _two_col_row(lg_c, rg_c)
        self._content_lay.addWidget(grad_row)
        border_widgets.append(grad_row)

        # 角度 spinbox (diagonal only)
        cur_angle = int(getattr(clip, f'{pf}_diagonal_angle', 45.0))
        angle_spin = QSpinBox(); angle_spin.setFixedHeight(22)
        angle_spin.setRange(0, 359); angle_spin.setSuffix("°"); angle_spin.setValue(cur_angle)
        la_c = QWidget(); la_c.setFixedHeight(_ROW_H)
        lla = QHBoxLayout(la_c); lla.setContentsMargins(14, 1, 2, 1); lla.setSpacing(4)
        lb_a = QLabel("角度"); lb_a.setStyleSheet("color:#999;font-size:10px;")
        lla.addWidget(lb_a); lla.addStretch(); lla.addWidget(angle_spin)
        ra_c = QWidget(); ra_c.setFixedHeight(_ROW_H); ra_c.setStyleSheet("background:#111;")
        angle_row = _two_col_row(la_c, ra_c)
        self._content_lay.addWidget(angle_row)
        border_widgets.append(angle_row)
        diag_only = [angle_row]

        # カラー数 combo (gradient only)
        cur_cnt = int(getattr(clip, f'{pf}_color_count', 2))
        cnt_combo = QComboBox(); cnt_combo.setFixedHeight(22)
        for v, t in [("2", "2色"), ("3", "3色")]:
            cnt_combo.addItem(t, v)
        idx2 = cnt_combo.findData(str(cur_cnt))
        if idx2 >= 0:
            cnt_combo.setCurrentIndex(idx2)
        lc_c = QWidget(); lc_c.setFixedHeight(_ROW_H)
        llc = QHBoxLayout(lc_c); llc.setContentsMargins(14, 1, 2, 1); llc.setSpacing(4)
        lb_c = QLabel("カラー数"); lb_c.setStyleSheet("color:#999;font-size:10px;")
        llc.addWidget(lb_c); llc.addStretch(); llc.addWidget(cnt_combo)
        rc_c = QWidget(); rc_c.setFixedHeight(_ROW_H); rc_c.setStyleSheet("background:#111;")
        cnt_row = _two_col_row(lc_c, rc_c)
        self._content_lay.addWidget(cnt_row)
        border_widgets.append(cnt_row)
        grad_only = [cnt_row]

        # GradientStopBar
        c1 = QColor(*getattr(clip, f'{pf}_color', (255, 255, 255, 255)))
        c2 = QColor(*getattr(clip, f'{pf}_color2', (255, 255, 255, 255)))
        c3 = QColor(*getattr(clip, f'{pf}_color3', (255, 255, 255, 255)))
        ps = [
            float(getattr(clip, f'{pf}_color1_pos', 0.0)),
            float(getattr(clip, f'{pf}_color2_pos', 1.0)),
            float(getattr(clip, f'{pf}_color3_pos', 1.0)),
        ]
        bar = GradientStopBar()
        bar.set_stops([c1, c2, c3], ps)
        bar.set_stop_count(cur_cnt)
        setattr(self, f'_{pf}_grad_bar', bar)

        bar_wrap = QWidget()
        bw_lay = QHBoxLayout(bar_wrap)
        bw_lay.setContentsMargins(14, 4, 14, 4)
        bw_lay.addWidget(bar)
        hint = QLabel("ドラッグで位置を変更  ／  ダブルクリックで色を変更")
        hint.setStyleSheet("color:#555;font-size:9px;padding:0 14px 4px;")
        self._content_lay.addWidget(bar_wrap)
        self._content_lay.addWidget(hint)
        border_widgets += [bar_wrap, hint]
        grad_only += [bar_wrap, hint]

        # None-grad: solid color swatch
        none_color_row = self._make_color_row_widget("カラー", f'{pf}_color')
        self._content_lay.addWidget(none_color_row)
        border_widgets.append(none_color_row)
        none_only = [none_color_row]

        # ── Visibility helpers ───────────────────────────────────────────
        def _update_vis():
            if not enable_cb.isChecked():
                return
            g = grad_combo.currentData()
            is_grad = g != 'none'
            for w in grad_only:
                w.setVisible(is_grad)
            for w in none_only:
                w.setVisible(not is_grad)
            for w in diag_only:
                w.setVisible(g == 'diagonal')

        def _update_border_vis():
            on = enable_cb.isChecked()
            for w in border_widgets:
                w.setVisible(on)
            if on:
                _update_vis()

        _update_vis()
        _update_border_vis()

        # ── Signal connections ───────────────────────────────────────────
        def _on_enable(checked, _pf=pf):
            if not self._clip or self._blocking:
                return
            setattr(self._clip, f'{_pf}_enabled', checked)
            self.clip_changed.emit()
            _update_border_vis()

        def _on_width(val, _pf=pf):
            if not self._clip or self._blocking:
                return
            setattr(self._clip, f'{_pf}_width', float(val))
            self.clip_changed.emit()

        def _on_grad(_, _pf=pf):
            if not self._clip or self._blocking:
                return
            setattr(self._clip, f'{_pf}_gradient', grad_combo.currentData())
            self.clip_changed.emit()
            _update_vis()

        def _on_angle(val, _pf=pf):
            if not self._clip or self._blocking:
                return
            setattr(self._clip, f'{_pf}_diagonal_angle', float(val))
            self.clip_changed.emit()

        def _on_cnt(_, _pf=pf):
            if not self._clip or self._blocking:
                return
            val = int(cnt_combo.currentData())
            setattr(self._clip, f'{_pf}_color_count', val)
            self.clip_changed.emit()
            bar.set_stop_count(val)

        def _on_bar_pos(positions, _pf=pf):
            if not self._clip:
                return
            setattr(self._clip, f'{_pf}_color1_pos', positions[0])
            setattr(self._clip, f'{_pf}_color2_pos', positions[1])
            setattr(self._clip, f'{_pf}_color3_pos', positions[2])
            self.clip_changed.emit()

        def _on_bar_color(idx, color, _pf=pf):
            if not self._clip:
                return
            attrs = [f'{_pf}_color', f'{_pf}_color2', f'{_pf}_color3']
            if 0 <= idx < len(attrs):
                setattr(self._clip, attrs[idx],
                        (color.red(), color.green(), color.blue(), color.alpha()))
            self.clip_changed.emit()

        enable_cb.toggled.connect(_on_enable)
        width_spin.valueChanged.connect(_on_width)
        grad_combo.currentIndexChanged.connect(_on_grad)
        angle_spin.valueChanged.connect(_on_angle)
        cnt_combo.currentIndexChanged.connect(_on_cnt)
        bar.positions_changed.connect(_on_bar_pos)
        bar.color_changed.connect(_on_bar_color)

    def _on_viz_grad_color_changed(self, idx: int, color: QColor) -> None:
        if self._clip is None:
            return
        _KEYS = [
            ("color_r",  "color_g",  "color_b"),
            ("color2_r", "color2_g", "color2_b"),
            ("color3_r", "color3_g", "color3_b"),
        ]
        rk, gk, bk = _KEYS[idx]
        vp = self._clip.effect_params.setdefault("visualizer", {})
        vp[rk] = color.red()
        vp[gk] = color.green()
        vp[bk] = color.blue()
        self.clip_changed.emit()

    def _on_strip_playhead_dragged(self, t: float) -> None:
        if self._clip is None:
            return
        ms = self._clip.timeline_ms + int(t * self._clip.duration_ms)
        self.seek_requested.emit(ms)

    def _on_clip_kf_move(self, key: str, old_idx: int, new_t: float) -> None:
        if self._clip is None:
            return
        new_t = self._snap_to_frame(new_t)
        tol = self._frame_tol()
        kf = list(self._clip.clip_keyframes.get(key, []))
        if 0 <= old_idx < len(kf):
            _, val = kf.pop(old_idx)
            kf = [(kt, kv) for kt, kv in kf if abs(kt - new_t) >= tol]
            kf.append((new_t, val))
            kf.sort(key=lambda x: x[0])
            self._clip.clip_keyframes[key] = kf
            info = self._clip_prop_widgets.get(key)
            if info:
                info["strip"].set_keyframes([x[0] for x in kf])
        self.clip_changed.emit()

    def _on_kf_move(self, eid: str, key: str, old_idx: int, new_t: float) -> None:
        if self._clip is None:
            return
        new_t = self._snap_to_frame(new_t)
        tol = self._frame_tol()
        kf = list(self._clip.effect_keyframes.get(eid, {}).get(key, []))
        if 0 <= old_idx < len(kf):
            _, val = kf.pop(old_idx)
            kf = [(kt, kv) for kt, kv in kf if abs(kt - new_t) >= tol]
            kf.append((new_t, val))
            kf.sort(key=lambda x: x[0])
            self._clip.effect_keyframes[eid][key] = kf
            info = self._kf_widgets.get((eid, key))
            if info:
                info["strip"].set_keyframes([x[0] for x in kf])
        self.clip_changed.emit()

    @Slot()
    def _on_reset(self) -> None:
        if self._clip is None:
            return
        c = self._clip
        c.pos_x = 0.0; c.pos_y = 0.0
        c.scale_x = 1.0; c.scale_y = 1.0
        c.speed = 1.0; c.rotation = 0.0; c.opacity = 1.0
        if c.clip_type == "text":
            c.font_size = 64.0
            c.text_color = (255, 255, 255, 255)
            c.text_bg_color = (0, 0, 0, 0)
            c.text_bold = False
            c.text_italic = False
            c.text_underline = False
        elif c.clip_type == "visualizer":
            from mv_editor.video.effects import EFFECT_DEFAULTS
            c.effect_params["visualizer"] = dict(EFFECT_DEFAULTS.get("visualizer", {}))
            c.effect_keyframes.pop("visualizer", None)
        else:
            c.effects.clear()
            c.effect_params.clear()
            c.effect_keyframes.clear()
        c.clip_keyframes.clear()
        self._load()
        self.clip_changed.emit()
