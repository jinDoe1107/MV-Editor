from __future__ import annotations

import math
from typing import Callable

import numpy as np
from PySide6.QtCore import QPointF, QRect, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygon,
    QRadialGradient,
    QTransform,
)

_FMT = QImage.Format.Format_RGBA8888
_DYNAMIC_EFFECTS = frozenset({
    "fade_in", "fade_out", "zoom_in", "zoom_out",
    "slide_in_left", "slide_in_right", "slide_in_up", "slide_in_down",
    "visualizer", "glitch", "vhs", "lofi", "oldfilm", "instant", "nightbokeh",
    "strobe", "chromatic_aberration",
})

# Default parameter values per effect (stored units)
EFFECT_DEFAULTS: dict[str, dict] = {
    "fade_in":    {"duration_ms": 500, "easing": "linear"},
    "fade_out":   {"duration_ms": 500, "easing": "linear"},
    "zoom_in":    {"scale_amount": 0.30,   "easing": "linear"},
    "zoom_out":   {"scale_amount": 0.30,   "easing": "linear"},
    "slide_in_left":  {"duration_ms": 1000, "easing": "C"},
    "slide_in_right": {"duration_ms": 1000, "easing": "C"},
    "slide_in_up":    {"duration_ms": 1000, "easing": "C"},
    "slide_in_down":  {"duration_ms": 1000, "easing": "C"},
    "visualizer": {
        "style": "bar",
        "color_r": 0,    "color_g": 200, "color_b": 255,
        "color2_r": 255, "color2_g": 100, "color2_b": 0,
        "color3_r": 255, "color3_g": 255, "color3_b": 255,
        "color1_pos": 0.0, "color2_pos": 0.5, "color3_pos": 1.0,
        "viz_color_count": 3,
        "viz_gradient": "none",
        "viz_y_px": 0,
        "viz_height": 1.0,
        "viz_freq_lo": 0,
        "viz_freq_hi": 20000,
        "viz_bands": 32,
        "viz_thickness": 2,
        "viz_opacity": 1.0,
    },
    "brightness": {"amount": 40},
    "contrast":   {"amount": 0.30},
    "saturation": {"amount": 0.40},
    "blur":       {"amount": 0.20},
    "sharpen":    {"amount": 0.30},
    "vhs":        {"amount": 0.50, "beat_sync": False, "random_vary": False, "seed": 0},
    "glitch":     {"amount": 0.50, "beat_sync": False, "random_vary": False, "seed": 0},
    "lofi":       {"amount": 0.50, "beat_sync": False, "random_vary": False, "seed": 0},
    "oldfilm":    {"amount": 0.50, "beat_sync": False, "random_vary": False, "seed": 0},
    "instant":     {"amount": 0.50, "beat_sync": False, "random_vary": False, "seed": 0},
    "nightbokeh":  {"amount": 0.50, "beat_sync": False, "random_vary": False, "seed": 0},
    "chromatic_aberration": {"amount": 0.30, "direction": "horizontal", "beat_sync": False, "random_vary": False, "seed": 0},
    "bloom":         {"amount": 0.60, "threshold": 0.65, "radius": 12},
    "strobe":        {"color": "white", "threshold": 0.70, "amount": 0.90, "beat_sync": True},
    "mirror":        {"mode": "lr", "source": "left"},
    "zoom_blur":     {"amount": 0.40, "samples": 8},
    "pixelate":      {"block_size": 16},
    "color_overlay": {"color_r": 255, "color_g": 100, "color_b": 200, "opacity": 0.40, "blend_mode": "screen"},
    "neon_edge":     {"color_r": 0, "color_g": 255, "color_b": 200, "amount": 0.80, "threshold": 0.15, "glow_radius": 6, "beat_sync": False, "random_vary": False, "seed": 0},
    "radial_blur": {"amount": 0.50, "center_size": 0.40, "softness": 0.30},
    "tilt_shift":  {"amount": 0.50, "center": 0.50, "band_width": 0.25, "softness": 0.20},
    "edge_blur":   {"amount": 0.60, "threshold": 0.10, "radius": 8},
    "outer_glow":  {
        "radius": 20,
        "color_r": 255, "color_g": 255, "color_b": 255, "color_a": 255,
    },
}

# UI schema for properties panel: each entry describes one editable parameter.
# spin: stored = display / scale  (scale=1 means stored == display)
# combo: stored is the raw value string, display is the label
EFFECT_PARAM_UI: dict[str, list[dict]] = {
    "fade_in": [
        {"key": "duration_ms", "label": "フェード時間", "widget": "spin",
         "min": 100.0, "max": 5000.0, "step": 100.0, "decimals": 0, "suffix": " ms",
         "scale": 1.0, "default": 500},
        {"key": "easing", "label": "緩急", "widget": "combo",
         "choices": [("linear", "線形"), ("ease_in", "イーズイン"), ("ease_out", "イーズアウト")],
         "default": "linear"},
    ],
    "fade_out": [
        {"key": "duration_ms", "label": "フェード時間", "widget": "spin",
         "min": 100.0, "max": 5000.0, "step": 100.0, "decimals": 0, "suffix": " ms",
         "scale": 1.0, "default": 500},
        {"key": "easing", "label": "緩急", "widget": "combo",
         "choices": [("linear", "線形"), ("ease_in", "イーズイン"), ("ease_out", "イーズアウト")],
         "default": "linear"},
    ],
    "zoom_in": [
        {"key": "scale_amount", "label": "ズーム量", "widget": "spin",
         "min": 5.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.30},
        {"key": "easing", "label": "緩急", "widget": "combo",
         "choices": [("linear", "線形"), ("ease_in", "イーズイン"), ("ease_out", "イーズアウト")],
         "default": "linear"},
    ],
    "zoom_out": [
        {"key": "scale_amount", "label": "ズーム量", "widget": "spin",
         "min": 5.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.30},
        {"key": "easing", "label": "緩急", "widget": "combo",
         "choices": [("linear", "線形"), ("ease_in", "イーズイン"), ("ease_out", "イーズアウト")],
         "default": "linear"},
    ],
    "brightness": [
        {"key": "amount", "label": "明るさ", "widget": "spin",
         "min": -100.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 1.0, "default": 40},
    ],
    "contrast": [
        {"key": "amount", "label": "強さ", "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.30},
    ],
    "saturation": [
        {"key": "amount", "label": "強さ", "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.40},
    ],
    "blur": [
        {"key": "amount", "label": "強さ", "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.20},
    ],
    "sharpen": [
        {"key": "amount", "label": "強さ", "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.30},
    ],
    "vhs": [
        {"key": "amount",      "label": "強さ",           "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.50},
        {"key": "beat_sync",   "label": "ビートに同期",   "widget": "checkbox", "default": False},
        {"key": "random_vary", "label": "ランダム変動",   "widget": "checkbox", "default": False},
        {"key": "seed",        "label": "シード値",       "widget": "seed",     "default": 0},
    ],
    "glitch": [
        {"key": "amount",      "label": "強さ",           "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.50},
        {"key": "beat_sync",   "label": "ビートに同期",   "widget": "checkbox", "default": False},
        {"key": "random_vary", "label": "ランダム変動",   "widget": "checkbox", "default": False},
        {"key": "seed",        "label": "シード値",       "widget": "seed",     "default": 0},
    ],
    "lofi": [
        {"key": "amount",      "label": "強さ",           "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.50},
        {"key": "beat_sync",   "label": "ビートに同期",   "widget": "checkbox", "default": False},
        {"key": "random_vary", "label": "ランダム変動",   "widget": "checkbox", "default": False},
        {"key": "seed",        "label": "シード値",       "widget": "seed",     "default": 0},
    ],
    "oldfilm": [
        {"key": "amount",      "label": "強さ",           "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.50},
        {"key": "beat_sync",   "label": "ビートに同期",   "widget": "checkbox", "default": False},
        {"key": "random_vary", "label": "ランダム変動",   "widget": "checkbox", "default": False},
        {"key": "seed",        "label": "シード値",       "widget": "seed",     "default": 0},
    ],
    "instant": [
        {"key": "amount",      "label": "強さ",           "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.50},
        {"key": "beat_sync",   "label": "ビートに同期",   "widget": "checkbox", "default": False},
        {"key": "random_vary", "label": "ランダム変動",   "widget": "checkbox", "default": False},
        {"key": "seed",        "label": "シード値",       "widget": "seed",     "default": 0},
    ],
    "nightbokeh": [
        {"key": "amount",      "label": "強さ",           "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.50},
        {"key": "beat_sync",   "label": "ビートに同期",   "widget": "checkbox", "default": False},
        {"key": "random_vary", "label": "ランダム変動",   "widget": "checkbox", "default": False},
        {"key": "seed",        "label": "シード値",       "widget": "seed",     "default": 0},
    ],
    "slide_in_left": [
        {"key": "duration_ms", "label": "スライド時間", "widget": "spin",
         "min": 100.0, "max": 5000.0, "step": 100.0, "decimals": 0, "suffix": " ms",
         "scale": 1.0, "default": 1000},
        {"key": "easing", "label": "カーブ", "widget": "combo",
         "choices": [("A", "A（加速）"), ("B", "B（線形）"), ("C", "C（減速）")],
         "default": "C"},
    ],
    "slide_in_right": [
        {"key": "duration_ms", "label": "スライド時間", "widget": "spin",
         "min": 100.0, "max": 5000.0, "step": 100.0, "decimals": 0, "suffix": " ms",
         "scale": 1.0, "default": 1000},
        {"key": "easing", "label": "カーブ", "widget": "combo",
         "choices": [("A", "A（加速）"), ("B", "B（線形）"), ("C", "C（減速）")],
         "default": "C"},
    ],
    "slide_in_up": [
        {"key": "duration_ms", "label": "スライド時間", "widget": "spin",
         "min": 100.0, "max": 5000.0, "step": 100.0, "decimals": 0, "suffix": " ms",
         "scale": 1.0, "default": 1000},
        {"key": "easing", "label": "カーブ", "widget": "combo",
         "choices": [("A", "A（加速）"), ("B", "B（線形）"), ("C", "C（減速）")],
         "default": "C"},
    ],
    "slide_in_down": [
        {"key": "duration_ms", "label": "スライド時間", "widget": "spin",
         "min": 100.0, "max": 5000.0, "step": 100.0, "decimals": 0, "suffix": " ms",
         "scale": 1.0, "default": 1000},
        {"key": "easing", "label": "カーブ", "widget": "combo",
         "choices": [("A", "A（加速）"), ("B", "B（線形）"), ("C", "C（減速）")],
         "default": "C"},
    ],
    "visualizer": [
        {"key": "style", "label": "スタイル", "widget": "combo",
         "choices": [
             ("bar",            "棒グラフ"),
             ("mirror_bar",     "ミラー棒グラフ"),
             ("circle",         "サークルバー"),
             ("wave",           "波形ライン"),
             ("filled_wave",    "塗りつぶし波形"),
             ("radial",         "放射バー"),
             ("oscilloscope",   "オシロスコープ"),
             ("dot_matrix",     "ドットマトリクス"),
             ("frequency_curve","周波数曲線"),
             ("concentric",     "同心円"),
         ],
         "default": "bar"},
        {"key": "viz_y_px", "label": "垂直位置 (↑+)", "widget": "spin",
         "min": -960.0, "max": 1080.0, "step": 10.0, "decimals": 0, "suffix": " px",
         "scale": 1.0, "default": 0},
        {"key": "viz_height", "label": "最大高さ", "widget": "spin",
         "min": 5.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 1.0},
        {"key": "viz_freq_lo", "label": "開始周波数", "widget": "spin",
         "min": 0.0, "max": 20000.0, "step": 100.0, "decimals": 0, "suffix": " Hz",
         "scale": 1.0, "default": 0},
        {"key": "viz_freq_hi", "label": "終了周波数", "widget": "spin",
         "min": 100.0, "max": 20000.0, "step": 100.0, "decimals": 0, "suffix": " Hz",
         "scale": 1.0, "default": 20000},
        {"key": "viz_bands", "label": "周波数バンド", "widget": "spin",
         "min": 4.0, "max": 64.0, "step": 4.0, "decimals": 0, "suffix": "",
         "scale": 1.0, "default": 32},
        {"key": "viz_thickness", "label": "太さ", "widget": "spin",
         "min": 1.0, "max": 20.0, "step": 1.0, "decimals": 0, "suffix": " px",
         "scale": 1.0, "default": 2},
        {"key": "viz_opacity", "label": "不透明度", "widget": "spin",
         "min": 10.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 1.0},
        {"key": "viz_gradient", "label": "グラデーション", "widget": "combo",
         "choices": [("none", "なし"), ("vertical", "縦"), ("horizontal", "横")],
         "default": "none"},
        {"key": "viz_color_count", "label": "カラー数", "widget": "combo",
         "choices": [("2", "2色"), ("3", "3色")],
         "default": "3"},
    ],
    "chromatic_aberration": [
        {"key": "amount",      "label": "ずれ幅",       "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.30},
        {"key": "direction",   "label": "方向",          "widget": "combo",
         "choices": [("horizontal", "水平"), ("radial", "放射状")], "default": "horizontal"},
        {"key": "beat_sync",   "label": "ビートに同期",  "widget": "checkbox", "default": False},
        {"key": "random_vary", "label": "ランダム変動",  "widget": "checkbox", "default": False},
        {"key": "seed",        "label": "シード値",      "widget": "seed", "default": 0},
    ],
    "bloom": [
        {"key": "amount",    "label": "グロー強さ",   "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.60},
        {"key": "threshold", "label": "輝度しきい値", "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.65},
        {"key": "radius",    "label": "ぼかし半径",   "widget": "spin",
         "min": 2.0, "max": 60.0, "step": 2.0, "decimals": 0, "suffix": " px",
         "scale": 1.0, "default": 12},
    ],
    "strobe": [
        {"key": "color",     "label": "フラッシュ色", "widget": "combo",
         "choices": [("white", "白"), ("black", "黒"), ("red", "赤")], "default": "white"},
        {"key": "threshold", "label": "振幅しきい値", "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.70},
        {"key": "amount",    "label": "強さ",         "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.90},
        {"key": "beat_sync", "label": "ビートに同期", "widget": "checkbox", "default": True},
    ],
    "mirror": [
        {"key": "mode",   "label": "ミラー軸", "widget": "combo",
         "choices": [("lr", "左右"), ("ud", "上下"), ("both", "左右+上下")], "default": "lr"},
        {"key": "source", "label": "基準側",   "widget": "combo",
         "choices": [("left", "左側を反転"), ("right", "右側を反転"),
                     ("top", "上側を反転"), ("bottom", "下側を反転")], "default": "left"},
    ],
    "zoom_blur": [
        {"key": "amount",  "label": "強さ", "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.40},
        {"key": "samples", "label": "品質", "widget": "spin",
         "min": 4.0, "max": 20.0, "step": 2.0, "decimals": 0, "suffix": " steps",
         "scale": 1.0, "default": 8},
    ],
    "pixelate": [
        {"key": "block_size", "label": "ブロックサイズ", "widget": "spin",
         "min": 2.0, "max": 64.0, "step": 2.0, "decimals": 0, "suffix": " px",
         "scale": 1.0, "default": 16},
    ],
    "color_overlay": [
        {"key": "opacity",    "label": "不透明度",      "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.40},
        {"key": "blend_mode", "label": "ブレンドモード", "widget": "combo",
         "choices": [("screen", "スクリーン"), ("multiply", "乗算"),
                     ("overlay", "オーバーレイ"), ("normal", "通常")], "default": "screen"},
        {"key": "color_r", "label": "カラー R", "widget": "spin",
         "min": 0.0, "max": 255.0, "step": 1.0, "decimals": 0, "suffix": "",
         "scale": 1.0, "default": 255},
        {"key": "color_g", "label": "カラー G", "widget": "spin",
         "min": 0.0, "max": 255.0, "step": 1.0, "decimals": 0, "suffix": "",
         "scale": 1.0, "default": 100},
        {"key": "color_b", "label": "カラー B", "widget": "spin",
         "min": 0.0, "max": 255.0, "step": 1.0, "decimals": 0, "suffix": "",
         "scale": 1.0, "default": 200},
    ],
    "neon_edge": [
        {"key": "amount",      "label": "グロー強さ", "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.80},
        {"key": "threshold",   "label": "エッジ感度", "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.15},
        {"key": "glow_radius", "label": "グロー半径", "widget": "spin",
         "min": 1.0, "max": 30.0, "step": 1.0, "decimals": 0, "suffix": " px",
         "scale": 1.0, "default": 6},
        {"key": "color_r", "label": "カラー R", "widget": "spin",
         "min": 0.0, "max": 255.0, "step": 1.0, "decimals": 0, "suffix": "",
         "scale": 1.0, "default": 0},
        {"key": "color_g", "label": "カラー G", "widget": "spin",
         "min": 0.0, "max": 255.0, "step": 1.0, "decimals": 0, "suffix": "",
         "scale": 1.0, "default": 255},
        {"key": "color_b", "label": "カラー B", "widget": "spin",
         "min": 0.0, "max": 255.0, "step": 1.0, "decimals": 0, "suffix": "",
         "scale": 1.0, "default": 200},
        {"key": "beat_sync",   "label": "ビートに同期", "widget": "checkbox", "default": False},
        {"key": "random_vary", "label": "ランダム変動", "widget": "checkbox", "default": False},
        {"key": "seed",        "label": "シード値",     "widget": "seed",     "default": 0},
    ],
    "radial_blur": [
        {"key": "amount",      "label": "ぼかし強度", "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.50},
        {"key": "center_size", "label": "クリア範囲",  "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.40},
        {"key": "softness",    "label": "なじみ",      "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.30},
    ],
    "tilt_shift": [
        {"key": "amount",     "label": "ぼかし強度", "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.50},
        {"key": "center",     "label": "中心位置",   "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.50},
        {"key": "band_width", "label": "シャープ幅", "widget": "spin",
         "min": 5.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.25},
        {"key": "softness",   "label": "なじみ",     "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.20},
    ],
    "edge_blur": [
        {"key": "amount",    "label": "ぼかし強度", "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.60},
        {"key": "threshold", "label": "エッジ感度", "widget": "spin",
         "min": 0.0, "max": 100.0, "step": 5.0, "decimals": 0, "suffix": " %",
         "scale": 100.0, "default": 0.10},
        {"key": "radius",    "label": "ぼかし半径", "widget": "spin",
         "min": 2.0, "max": 40.0, "step": 2.0, "decimals": 0, "suffix": " px",
         "scale": 1.0, "default": 8},
    ],
    "outer_glow": [
        {"key": "radius", "label": "範囲", "widget": "spin",
         "min": 1.0, "max": 300.0, "step": 1.0, "decimals": 0, "suffix": " px",
         "scale": 1.0, "default": 20},
        {"key": "color", "label": "色", "widget": "color_rgba",
         "default": (255, 255, 255, 255)},
    ],
}


def interpolate_keyframes(kf_list: list[tuple[float, float]], t: float) -> float:
    """Linear interpolation over a sorted list of (progress, value) keyframes."""
    kf = sorted(kf_list, key=lambda x: x[0])
    if t <= kf[0][0]:
        return kf[0][1]
    if t >= kf[-1][0]:
        return kf[-1][1]
    for i in range(len(kf) - 1):
        t0, v0 = kf[i]
        t1, v1 = kf[i + 1]
        if t0 <= t <= t1:
            f = (t - t0) / (t1 - t0) if t1 > t0 else 0.0
            return v0 + (v1 - v0) * f
    return kf[-1][1]


def apply_effects(
    px: QPixmap,
    effects: list[str],
    progress: float = 0.5,
    effect_params: dict[str, dict] | None = None,
    effect_keyframes: dict[str, dict] | None = None,
    clip_duration_ms: int = 0,
    clip_timeline_ms: int = 0,
    audio_data=None,
) -> QPixmap:
    """Apply each effect in *effects* to *px*.

    clip_duration_ms / clip_timeline_ms: used by time-based effects (slide_in, visualizer).
    audio_data: AudioAnalysisData instance; required by visualizer effect.
    """
    ep = effect_params or {}
    ek = effect_keyframes or {}
    for eff_id in effects:
        if ep.get(eff_id, {}).get("_disabled"):
            continue
        fn = _REGISTRY.get(eff_id)
        if fn is not None:
            params = {**EFFECT_DEFAULTS.get(eff_id, {}), **ep.get(eff_id, {})}
            for key, kf_list in ek.get(eff_id, {}).items():
                if kf_list:
                    params[key] = interpolate_keyframes(kf_list, progress)
            params["_clip_duration_ms"]  = clip_duration_ms
            params["_clip_timeline_ms"]  = clip_timeline_ms
            params["_audio_data"]        = audio_data
            px = fn(px, progress, params)
    return px


def is_dynamic(effects: list[str]) -> bool:
    """True if any effect changes with clip progress (fade / zoom)."""
    return any(e in _DYNAMIC_EFFECTS for e in effects)


# ── Easing ────────────────────────────────────────────────────────────

def _ease(t: float, mode: str) -> float:
    t = max(0.0, min(1.0, t))
    if mode in ("ease_in", "A"):   # A: 加速（ゆっくり始まり→速く終わる）
        return t * t
    elif mode in ("ease_out", "C"):  # C: 減速（速く始まり→ゆっくり終わる）
        return 1.0 - (1.0 - t) ** 2
    return t  # linear / B


# ── Pixel I/O ─────────────────────────────────────────────────────────

def _to_arr(px: QPixmap) -> tuple[np.ndarray, int, int]:
    img = px.toImage().convertToFormat(_FMT)
    h, w = img.height(), img.width()
    stride = img.bytesPerLine()
    ptr = img.constBits()
    if stride == w * 4:
        arr = np.frombuffer(ptr, dtype=np.uint8).reshape(h, w, 4).copy()
    else:
        raw = np.frombuffer(ptr, dtype=np.uint8, count=h * stride).reshape(h, stride)
        arr = raw[:, : w * 4].reshape(h, w, 4).copy()
    return arr, w, h


def _from_arr(arr: np.ndarray) -> QPixmap:
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    img = QImage(arr.data, w, h, w * 4, _FMT)
    return QPixmap.fromImage(img.copy())


# ── Separable box blur (cumsum method) ───────────────────────────────

def _blur1d(a: np.ndarray, radius: int, axis: int) -> np.ndarray:
    k = 2 * radius + 1
    N = a.shape[axis]
    pad = [(0, 0)] * a.ndim
    pad[axis] = (radius, radius)
    padded = np.pad(a.astype(np.float32), pad, mode="edge")
    z_shape = [1 if i == axis else s for i, s in enumerate(padded.shape)]
    ext = np.concatenate([np.zeros(z_shape, dtype=np.float32), padded], axis=axis)
    cum = np.cumsum(ext, axis=axis)
    hi = [slice(None)] * a.ndim
    lo = [slice(None)] * a.ndim
    hi[axis] = slice(k, k + N)
    lo[axis] = slice(0, N)
    return (cum[tuple(hi)] - cum[tuple(lo)]) / k


# ── Effect implementations ────────────────────────────────────────────

def _grayscale(px: QPixmap, _p: float, _params: dict) -> QPixmap:
    arr, *_ = _to_arr(px)
    r = arr[:, :, 0].astype(np.float32)
    g = arr[:, :, 1].astype(np.float32)
    b = arr[:, :, 2].astype(np.float32)
    gray = (0.299 * r + 0.587 * g + 0.114 * b).astype(np.uint8)
    arr[:, :, 0] = arr[:, :, 1] = arr[:, :, 2] = gray
    return _from_arr(arr)


def _sepia(px: QPixmap, _p: float, _params: dict) -> QPixmap:
    arr, *_ = _to_arr(px)
    r = arr[:, :, 0].astype(np.float32)
    g = arr[:, :, 1].astype(np.float32)
    b = arr[:, :, 2].astype(np.float32)
    arr[:, :, 0] = np.clip(r * 0.393 + g * 0.769 + b * 0.189, 0, 255).astype(np.uint8)
    arr[:, :, 1] = np.clip(r * 0.349 + g * 0.686 + b * 0.168, 0, 255).astype(np.uint8)
    arr[:, :, 2] = np.clip(r * 0.272 + g * 0.534 + b * 0.131, 0, 255).astype(np.uint8)
    return _from_arr(arr)


def _brightness(px: QPixmap, _p: float, params: dict) -> QPixmap:
    amount = int(params.get("amount", 40))
    if amount == 0:
        return px
    arr, *_ = _to_arr(px)
    arr[:, :, :3] = np.clip(arr[:, :, :3].astype(np.int16) + amount, 0, 255).astype(np.uint8)
    return _from_arr(arr)


def _contrast(px: QPixmap, _p: float, params: dict) -> QPixmap:
    # amount 0.0–1.0 → factor 1.0–3.0; 0% = neutral (factor 1.0)
    amount = float(params.get("amount", 0.30))
    if amount <= 0:
        return px
    factor = 1.0 + amount * 2.0
    arr, *_ = _to_arr(px)
    rgb = arr[:, :, :3].astype(np.float32)
    arr[:, :, :3] = np.clip((rgb - 128.0) * factor + 128.0, 0, 255).astype(np.uint8)
    return _from_arr(arr)


def _saturation(px: QPixmap, _p: float, params: dict) -> QPixmap:
    # amount 0.0–1.0 → factor 1.0–3.0; 0% = neutral (factor 1.0)
    amount = float(params.get("amount", 0.40))
    if amount <= 0:
        return px
    f = 1.0 + amount * 2.0
    arr, *_ = _to_arr(px)
    r = arr[:, :, 0].astype(np.float32)
    g = arr[:, :, 1].astype(np.float32)
    b = arr[:, :, 2].astype(np.float32)
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    arr[:, :, 0] = np.clip(lum + (r - lum) * f, 0, 255).astype(np.uint8)
    arr[:, :, 1] = np.clip(lum + (g - lum) * f, 0, 255).astype(np.uint8)
    arr[:, :, 2] = np.clip(lum + (b - lum) * f, 0, 255).astype(np.uint8)
    return _from_arr(arr)


def _blur(px: QPixmap, _p: float, params: dict) -> QPixmap:
    # amount 0.0–1.0 → radius 0–20px; 0% = no blur
    amount = float(params.get("amount", 0.20))
    if amount <= 0:
        return px
    radius = max(1, round(amount * 20))
    arr, *_ = _to_arr(px)
    ch = arr[:, :, :3].astype(np.float32)
    ch = _blur1d(ch, radius, 0)
    ch = _blur1d(ch, radius, 1)
    arr[:, :, :3] = np.clip(ch, 0, 255).astype(np.uint8)
    return _from_arr(arr)


def _sharpen(px: QPixmap, _p: float, params: dict) -> QPixmap:
    # amount 0.0–1.0 → strength 0–5.0; 0% = no sharpen
    amount = float(params.get("amount", 0.30))
    if amount <= 0:
        return px
    strength = amount * 5.0
    arr, *_ = _to_arr(px)
    ch = arr[:, :, :3].astype(np.float32)
    blurred = _blur1d(_blur1d(ch, 1, 0), 1, 1)
    arr[:, :, :3] = np.clip(ch + (ch - blurred) * strength, 0, 255).astype(np.uint8)
    return _from_arr(arr)


def _rand_vary(progress: float) -> float:
    """Return a pseudo-random 0-1 multiplier that changes ~20 times across a clip.

    Uses integer hashing so the same progress value always yields the same result,
    enabling deterministic per-frame rendering without storing state.
    """
    bucket = int(progress * 20)
    h = (bucket * 2654435761) & 0xFFFFFFFF
    h ^= h >> 16
    h = (h * 2246822519) & 0xFFFFFFFF
    h ^= h >> 13
    return (h & 0xFFFF) / 0xFFFF


def _vhs(px: QPixmap, progress: float, params: dict) -> QPixmap:
    amount = float(params.get("amount", 0.50))
    if params.get("beat_sync", False):
        audio_data = params.get("_audio_data")
        if audio_data is not None:
            tl_ms  = int(params.get("_clip_timeline_ms", 0))
            dur_ms = float(params.get("_clip_duration_ms", 0))
            abs_ms = tl_ms + int(progress * dur_ms)
            amount = amount * audio_data.get_amplitude(abs_ms)
    if params.get("random_vary", False):
        amount = amount * _rand_vary(progress)
    if amount <= 0:
        return px
    arr, w, h = _to_arr(px)
    out = arr.copy()

    # Chromatic aberration: R channel right, B channel left
    shift = max(1, round(amount * 10))
    if shift < w:
        out[:, shift:,     0] = arr[:, :w - shift, 0]
        out[:, :shift,     0] = arr[:, :1,          0]
        out[:, :w - shift, 2] = arr[:, shift:,      2]
        out[:, w - shift:, 2] = arr[:, -1:,         2]

    # Horizontal scan lines: darken every 3rd row
    line_strength = amount * 0.40
    out[::3, :, :3] = np.clip(
        out[::3, :, :3].astype(np.float32) * (1.0 - line_strength), 0, 255
    ).astype(np.uint8)

    # Mild luminance noise
    noise_amp = round(amount * 18)
    if noise_amp > 0:
        rng = np.random.default_rng(int(params.get("seed", 0)))
        noise = rng.integers(-noise_amp, noise_amp + 1, size=(h, w, 3), dtype=np.int16)
        out[:, :, :3] = np.clip(out[:, :, :3].astype(np.int16) + noise, 0, 255).astype(np.uint8)

    return _from_arr(out)


def _glitch(px: QPixmap, progress: float, params: dict) -> QPixmap:
    amount = float(params.get("amount", 0.50))
    if params.get("beat_sync", False):
        audio_data = params.get("_audio_data")
        if audio_data is not None:
            tl_ms  = int(params.get("_clip_timeline_ms", 0))
            dur_ms = float(params.get("_clip_duration_ms", 0))
            abs_ms = tl_ms + int(progress * dur_ms)
            amount = amount * audio_data.get_amplitude(abs_ms)
    if params.get("random_vary", False):
        amount = amount * _rand_vary(progress)
    if amount <= 0:
        return px
    arr, w, h = _to_arr(px)
    # Hash the frame index so adjacent frames get wildly different seeds
    raw = int(progress * 65536)
    h_seed = (raw * 2654435761) & 0xFFFFFFFF
    h_seed ^= h_seed >> 16
    h_seed = (h_seed * 2246822519) & 0xFFFFFFFF
    h_seed ^= h_seed >> 13
    seed  = int(params.get("seed", 0))
    rng   = np.random.default_rng((h_seed ^ seed) & 0x7FFFFFFF)
    out = arr.copy()

    # Random horizontal band displacements
    n_bands = max(2, round(amount * 12))
    max_band_h = max(2, round(h * 0.06 * amount))
    max_shift  = max(1, round(w * 0.10 * amount))
    for _ in range(n_bands):
        y0    = int(rng.integers(0, h))
        bh    = int(rng.integers(1, max_band_h + 1))
        y1    = min(h, y0 + bh)
        shift = int(rng.integers(-max_shift, max_shift + 1))
        if shift > 0 and shift < w:
            out[y0:y1, shift:,     :] = arr[y0:y1, :w - shift, :]
            out[y0:y1, :shift,     :] = arr[y0:y1, :1,          :]
        elif shift < 0 and -shift < w:
            s = -shift
            out[y0:y1, :w - s,    :] = arr[y0:y1, s:,          :]
            out[y0:y1, w - s:,    :] = arr[y0:y1, -1:,          :]

    # Chromatic aberration (stronger than VHS)
    ca = max(1, round(amount * 18))
    result = out.copy()
    if ca < w:
        result[:, ca:,     0] = out[:, :w - ca, 0]
        result[:, :ca,     0] = out[:, :1,       0]
        result[:, :w - ca, 2] = out[:, ca:,      2]
        result[:, w - ca:, 2] = out[:, -1:,      2]

    return _from_arr(result)


def _lofi(px: QPixmap, progress: float, params: dict) -> QPixmap:
    amount = float(params.get("amount", 0.50))
    if params.get("beat_sync", False):
        audio_data = params.get("_audio_data")
        if audio_data is not None:
            tl_ms  = int(params.get("_clip_timeline_ms", 0))
            dur_ms = float(params.get("_clip_duration_ms", 0))
            abs_ms = tl_ms + int(progress * dur_ms)
            amount = amount * audio_data.get_amplitude(abs_ms)
    if params.get("random_vary", False):
        amount = amount * _rand_vary(progress)
    if amount <= 0:
        return px
    arr, w, h = _to_arr(px)

    # Deterministic hash-based RNG (combined with user seed for reproducibility)
    raw  = int(progress * 65536)
    hs   = (raw * 2654435761) & 0xFFFFFFFF
    hs  ^= hs >> 16
    hs   = (hs * 2246822519) & 0xFFFFFFFF
    hs  ^= hs >> 13
    seed = int(params.get("seed", 0))
    rng  = np.random.default_rng((hs ^ seed) & 0x7FFFFFFF)

    f = arr[:, :, :3].astype(np.float32)

    # Warm amber tint: push R up, G slight up, B down
    f[:, :, 0] = np.clip(f[:, :, 0] + amount * 22, 0, 255)
    f[:, :, 1] = np.clip(f[:, :, 1] + amount * 6,  0, 255)
    f[:, :, 2] = np.clip(f[:, :, 2] - amount * 30, 0, 255)

    # Partial desaturation toward the warm luma
    lum = 0.299 * f[:, :, 0] + 0.587 * f[:, :, 1] + 0.114 * f[:, :, 2]
    desat = amount * 0.35
    f[:, :, 0] = lum + (f[:, :, 0] - lum) * (1.0 - desat)
    f[:, :, 1] = lum + (f[:, :, 1] - lum) * (1.0 - desat)
    f[:, :, 2] = lum + (f[:, :, 2] - lum) * (1.0 - desat)

    # Film grain
    noise_amp = round(amount * 14)
    if noise_amp > 0:
        noise = rng.integers(-noise_amp, noise_amp + 1, size=(h, w, 3), dtype=np.int16)
        f = f + noise

    arr[:, :, :3] = np.clip(f, 0, 255).astype(np.uint8)
    return _from_arr(arr)


def _oldfilm(px: QPixmap, progress: float, params: dict) -> QPixmap:
    amount = float(params.get("amount", 0.50))
    if params.get("beat_sync", False):
        audio_data = params.get("_audio_data")
        if audio_data is not None:
            tl_ms  = int(params.get("_clip_timeline_ms", 0))
            dur_ms = float(params.get("_clip_duration_ms", 0))
            abs_ms = tl_ms + int(progress * dur_ms)
            amount = amount * audio_data.get_amplitude(abs_ms)
    if params.get("random_vary", False):
        amount = amount * _rand_vary(progress)
    if amount <= 0:
        return px
    arr, w, h = _to_arr(px)

    # Knuth hash for non-periodic per-frame RNG seed
    raw   = int(progress * 65536)
    hs    = (raw * 2654435761) & 0xFFFFFFFF
    hs   ^= hs >> 16
    hs    = (hs * 2246822519) & 0xFFFFFFFF
    hs   ^= hs >> 13
    seed  = int(params.get("seed", 0))
    rng   = np.random.default_rng((hs ^ seed) & 0x7FFFFFFF)

    out = arr.copy()

    # 1. Vertical jitter (gate weave): occasional frame shift
    if rng.random() < amount * 0.40:
        max_j = max(1, round(amount * 14))
        j = int(rng.integers(1, max_j + 1)) * (1 if rng.random() > 0.5 else -1)
        if j > 0 and j < h:
            out[:-j, :, :] = arr[j:, :, :]
            out[-j:,  :, :] = arr[-1:, :, :]
        elif j < 0 and -j < h:
            s = -j
            out[s:, :, :] = arr[:-s, :, :]
            out[:s, :, :] = arr[:1,  :, :]

    # 2. Dust/dirt particles (distorted ellipses, larger = rarer)
    # Size tiers: tiny(r≤2) 100%, small(r≤4) 50%, medium(r≤7) 25%, large(r≤12) 10%
    max_r   = max(2, round(amount * 12))
    n_dust  = int(rng.integers(0, max(1, round(amount * 35)) + 1))
    yy_g, xx_g = np.ogrid[:h, :w]
    for _ in range(n_dust):
        dx = int(rng.integers(0, w))
        dy = int(rng.integers(0, h))
        # Sample radius with inverse-square probability: P(r) ∝ 1/r²
        u = float(rng.random())
        r = max(1, min(max_r, int(1.0 / max(u, 0.01))))
        # Large-size gate: r>7 → 25%, r>9 → 10%
        if r > 9 and float(rng.random()) > 0.10:
            r = int(rng.integers(1, 5))
        elif r > 7 and float(rng.random()) > 0.25:
            r = int(rng.integers(1, 5))
        # Distorted ellipse: random rx/ry ratio and slight rotation
        ry = r
        rx = max(1, r + int(rng.integers(-max(1, r // 3), max(1, r // 3) + 1)))
        angle = float(rng.random()) * np.pi
        cos_a, sin_a = np.cos(angle), np.sin(angle)
        rel_y = (yy_g - dy).astype(np.float32)
        rel_x = (xx_g - dx).astype(np.float32)
        rot_y = rel_y * cos_a - rel_x * sin_a
        rot_x = rel_y * sin_a + rel_x * cos_a
        mask = ((rot_x / max(1, rx)) ** 2 + (rot_y / max(1, ry)) ** 2) <= 1.0
        out[mask, :3] = 0

    # 3. Film scratch (occasional bright vertical streak)
    if rng.random() < amount * 0.22:
        sx = int(rng.integers(0, w))
        sw = max(1, round(amount * 1.5))
        x1 = max(0, sx - sw)
        x2 = min(w, sx + sw + 1)
        boost = 0.7 + float(rng.random()) * 0.5
        out[:, x1:x2, :3] = np.clip(
            out[:, x1:x2, :3].astype(np.float32) * (1.0 + boost), 0, 255
        ).astype(np.uint8)

    # 4. Film grain
    noise_amp = round(amount * 16)
    if noise_amp > 0:
        noise = rng.integers(-noise_amp, noise_amp + 1, size=(h, w, 3), dtype=np.int16)
        out[:, :, :3] = np.clip(out[:, :, :3].astype(np.int16) + noise, 0, 255).astype(np.uint8)

    # 5. Faded/desaturated look (lift blacks slightly, reduce saturation)
    f = out[:, :, :3].astype(np.float32)
    lum = 0.299 * f[:, :, 0] + 0.587 * f[:, :, 1] + 0.114 * f[:, :, 2]
    desat = amount * 0.30
    f[:, :, 0] = lum + (f[:, :, 0] - lum) * (1.0 - desat)
    f[:, :, 1] = lum + (f[:, :, 1] - lum) * (1.0 - desat)
    f[:, :, 2] = lum + (f[:, :, 2] - lum) * (1.0 - desat)
    f = f * (1.0 - amount * 0.12) + amount * 0.12 * 28  # lift blacks
    out[:, :, :3] = np.clip(f, 0, 255).astype(np.uint8)

    return _from_arr(out)


def _instant(px: QPixmap, progress: float, params: dict) -> QPixmap:
    """Instant camera (Polaroid/Instax) look."""
    amount = float(params.get("amount", 0.50))
    if params.get("beat_sync", False):
        audio_data = params.get("_audio_data")
        if audio_data is not None:
            tl_ms  = int(params.get("_clip_timeline_ms", 0))
            dur_ms = float(params.get("_clip_duration_ms", 0))
            abs_ms = tl_ms + int(progress * dur_ms)
            amount = amount * audio_data.get_amplitude(abs_ms)
    if params.get("random_vary", False):
        amount = amount * _rand_vary(progress)
    if amount <= 0:
        return px
    arr, w, h = _to_arr(px)

    # Per-frame RNG (grain varies per frame)
    raw = int(progress * 65536)
    hs  = (raw * 2654435761) & 0xFFFFFFFF
    hs ^= hs >> 16
    hs  = (hs * 2246822519) & 0xFFFFFFFF
    hs ^= hs >> 13
    seed = int(params.get("seed", 0))
    rng  = np.random.default_rng((hs ^ seed) & 0x7FFFFFFF)

    f = arr[:, :, :3].astype(np.float32)

    # 1. Lift blacks — Polaroid/Instax shadow floor
    lift = amount * 35.0
    f = np.maximum(f, lift)

    # 2. Slight overexposure / milky highlight
    f = f + amount * 12.0

    # 3. Warm yellow-green color cast (Polaroid signature)
    f[:, :, 0] = f[:, :, 0] + amount * 10.0   # R +
    f[:, :, 1] = f[:, :, 1] + amount * 14.0   # G +
    f[:, :, 2] = f[:, :, 2] - amount * 8.0    # B -

    # 4. Gentle desaturation
    lum  = 0.299 * f[:, :, 0] + 0.587 * f[:, :, 1] + 0.114 * f[:, :, 2]
    desat = amount * 0.22
    f[:, :, 0] = lum + (f[:, :, 0] - lum) * (1.0 - desat)
    f[:, :, 1] = lum + (f[:, :, 1] - lum) * (1.0 - desat)
    f[:, :, 2] = lum + (f[:, :, 2] - lum) * (1.0 - desat)

    # 5. Warm vignette
    cy, cx = h / 2.0, w / 2.0
    yy, xx = np.ogrid[:h, :w]
    dist_n = np.sqrt(((yy - cy) / cy) ** 2 + ((xx - cx) / cx) ** 2)
    vig    = np.clip(1.0 - dist_n * 0.55 * amount, 0.35, 1.0)
    vig3   = vig[:, :, np.newaxis]
    f      = f * vig3
    edge   = np.clip(1.0 - vig, 0.0, 1.0)
    f[:, :, 0] += edge * amount * 28.0   # warm red tinge at edges
    f[:, :, 1] += edge * amount * 10.0

    # 6. Light leak: warm orange glow from a corner (position fixed by seed)
    rng_s    = np.random.default_rng(seed)
    corner   = int(rng_s.integers(0, 4))
    oy = 0.0    if corner in (0, 1) else float(h)
    ox = 0.0    if corner in (0, 2) else float(w)
    spread   = (0.45 + float(rng_s.random()) * 0.35) * max(w, h)
    leak_str = (0.25 + float(rng_s.random()) * 0.50) * amount
    d_corner = np.sqrt((yy - oy) ** 2 + (xx - ox) ** 2).astype(np.float32)
    leak     = np.exp(-d_corner / max(1.0, spread)) * leak_str * 110.0
    f[:, :, 0] = f[:, :, 0] + leak * 1.0
    f[:, :, 1] = f[:, :, 1] + leak * 0.38
    f[:, :, 2] = f[:, :, 2] + leak * 0.08

    # 7. Fine grain
    noise_amp = round(amount * 7)
    if noise_amp > 0:
        noise = rng.integers(-noise_amp, noise_amp + 1, size=(h, w, 3), dtype=np.int16)
        f = f + noise

    arr[:, :, :3] = np.clip(f, 0, 255).astype(np.uint8)
    return _from_arr(arr)


# ── Gaussian blur helpers (scipy-free, O(n) cumsum box-blur approx) ────

def _box_blur_2d(arr: np.ndarray, r: int) -> np.ndarray:
    """Single separable box blur (radius r) on a float32 2D array."""
    h, w = arr.shape
    # Horizontal
    cs = np.zeros((h, w + 1), dtype=np.float32)
    cs[:, 1:] = np.cumsum(arr, axis=1)
    j = np.arange(w)
    l = np.maximum(j - r, 0)
    re = np.minimum(j + r + 1, w)
    tmp = (cs[:, re] - cs[:, l]) / (re - l).astype(np.float32)[np.newaxis, :]
    # Vertical
    cs2 = np.zeros((h + 1, w), dtype=np.float32)
    cs2[1:] = np.cumsum(tmp, axis=0)
    i = np.arange(h)
    l2 = np.maximum(i - r, 0)
    re2 = np.minimum(i + r + 1, h)
    return (cs2[re2, :] - cs2[l2, :]) / (re2 - l2).astype(np.float32)[:, np.newaxis]


def _gauss_blur_rgb(rgb: np.ndarray, r: int, passes: int = 3) -> np.ndarray:
    """Approximate Gaussian blur (3 box-blur passes) on float32 (h, w, 3)."""
    out = rgb.copy()
    for _ in range(passes):
        out = np.stack([_box_blur_2d(out[:, :, c], r) for c in range(3)], axis=2)
    return out


def _nightbokeh(px: QPixmap, progress: float, params: dict) -> QPixmap:
    """Out-of-focus night scene: defocus blur + highlight bokeh bloom + blue tint."""
    amount = float(params.get("amount", 0.50))
    if params.get("beat_sync", False):
        audio_data = params.get("_audio_data")
        if audio_data is not None:
            tl_ms  = int(params.get("_clip_timeline_ms", 0))
            dur_ms = float(params.get("_clip_duration_ms", 0))
            abs_ms = tl_ms + int(progress * dur_ms)
            amount = amount * audio_data.get_amplitude(abs_ms)
    if params.get("random_vary", False):
        amount = amount * _rand_vary(progress)
    if amount <= 0:
        return px
    arr, w, h = _to_arr(px)

    f = arr[:, :, :3].astype(np.float32)

    # 1. Main defocus blur (large radius → everything soft)
    r_blur = max(1, round(amount * 20))
    blurred = _gauss_blur_rgb(f, r_blur)

    # 2. Highlight bloom — bright spots become large glowing circles
    lum    = 0.299 * f[:, :, 0] + 0.587 * f[:, :, 1] + 0.114 * f[:, :, 2]
    thresh = 210.0 - amount * 70.0          # amount=0.5 → thresh≈175
    hi     = np.clip((lum - thresh) / max(1.0, 255.0 - thresh), 0.0, 1.0)
    bloom_src = f * hi[:, :, np.newaxis]
    r_bloom   = max(2, round(amount * 40))
    bloom     = _gauss_blur_rgb(bloom_src, r_bloom, passes=2)
    bloom[:, :, 2] = np.clip(bloom[:, :, 2] * 1.4, 0, 255)  # cool-blue bloom tint

    # 3. Combine
    result = blurred + bloom * 2.0

    # 4. Night color grade: desaturate slightly + blue/cyan cast
    lum2 = 0.299 * result[:, :, 0] + 0.587 * result[:, :, 1] + 0.114 * result[:, :, 2]
    desat = amount * 0.18
    result[:, :, 0] = lum2 + (result[:, :, 0] - lum2) * (1.0 - desat)
    result[:, :, 1] = lum2 + (result[:, :, 1] - lum2) * (1.0 - desat)
    result[:, :, 2] = lum2 + (result[:, :, 2] - lum2) * (1.0 - desat)
    result[:, :, 0] -= amount * 12.0
    result[:, :, 2] += amount * 22.0

    # 5. Lift shadows (night scenes have ambient glow, not pure black)
    result = np.maximum(result, amount * 10.0)

    # 6. Soft vignette
    cy, cx = h / 2.0, w / 2.0
    yy, xx = np.ogrid[:h, :w]
    dist  = np.sqrt(((yy - cy) / max(1.0, cy)) ** 2 + ((xx - cx) / max(1.0, cx)) ** 2)
    vig   = np.clip(1.0 - dist * 0.28 * amount, 0.55, 1.0)
    result = result * vig[:, :, np.newaxis]

    arr[:, :, :3] = np.clip(result, 0, 255).astype(np.uint8)
    return _from_arr(arr)


def _fade_in(px: QPixmap, progress: float, params: dict) -> QPixmap:
    clip_dur_ms = float(params.get("_clip_duration_ms", 0))
    dur_ms = float(params.get("duration_ms", 500))
    easing = params.get("easing", "linear")
    dur_ratio = dur_ms / max(1.0, clip_dur_ms)
    if progress >= dur_ratio:
        return px
    alpha = _ease(progress / max(1e-9, dur_ratio), easing)
    result = QPixmap(px.size())
    result.fill(Qt.GlobalColor.transparent)
    p = QPainter(result)
    p.setOpacity(alpha)
    p.drawPixmap(0, 0, px)
    p.end()
    return result


def _fade_out(px: QPixmap, progress: float, params: dict) -> QPixmap:
    clip_dur_ms = float(params.get("_clip_duration_ms", 0))
    dur_ms = float(params.get("duration_ms", 500))
    easing = params.get("easing", "linear")
    dur_ratio = dur_ms / max(1.0, clip_dur_ms)
    remaining = 1.0 - progress
    if remaining >= dur_ratio:
        return px
    alpha = _ease(remaining / max(1e-9, dur_ratio), easing)
    result = QPixmap(px.size())
    result.fill(Qt.GlobalColor.transparent)
    p = QPainter(result)
    p.setOpacity(alpha)
    p.drawPixmap(0, 0, px)
    p.end()
    return result


def _vignette(px: QPixmap, _p: float, _params: dict) -> QPixmap:
    w, h = px.width(), px.height()
    result = QPixmap(px.size())
    p = QPainter(result)
    p.drawPixmap(0, 0, px)
    cx, cy = w / 2.0, h / 2.0
    r = max(w, h) * 0.72
    grad = QRadialGradient(cx, cy, r, cx, cy)
    grad.setColorAt(0.0, QColor(0, 0, 0, 0))
    grad.setColorAt(0.55, QColor(0, 0, 0, 0))
    grad.setColorAt(1.0, QColor(0, 0, 0, 190))
    p.setBrush(QBrush(grad))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRect(0, 0, w, h)
    p.end()
    return result


def _flip_h(px: QPixmap, _p: float, _params: dict) -> QPixmap:
    return px.transformed(QTransform().scale(-1, 1))


def _flip_v(px: QPixmap, _p: float, _params: dict) -> QPixmap:
    return px.transformed(QTransform().scale(1, -1))


def _zoom_in(px: QPixmap, progress: float, params: dict) -> QPixmap:
    scale_amount = float(params.get("scale_amount", 0.30))
    easing = params.get("easing", "linear")
    t = _ease(progress, easing)
    scale = 1.0 + t * scale_amount
    w, h = px.width(), px.height()
    sw, sh = max(w, int(w * scale)), max(h, int(h * scale))
    scaled = px.scaled(sw, sh, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                       Qt.TransformationMode.SmoothTransformation)
    return scaled.copy(QRect((scaled.width() - w) // 2, (scaled.height() - h) // 2, w, h))


def _slide_in(px: QPixmap, progress: float, params: dict, dx: int, dy: int) -> QPixmap:
    """Shared slide-in logic. dx/dy: direction sign (-1/0/+1) for x and y axis."""
    duration_ms  = float(params.get("duration_ms", 1000))
    clip_dur     = float(params.get("_clip_duration_ms", 0))
    easing       = params.get("easing", "C")
    ratio        = (duration_ms / clip_dur) if clip_dur > 0 else 0.2
    ratio        = min(ratio, 1.0)
    if progress >= ratio:
        return px
    t            = _ease(progress / ratio, easing)
    w, h         = px.width(), px.height()
    offset_x     = int(dx * w * (1.0 - t))
    offset_y     = int(dy * h * (1.0 - t))
    result       = QPixmap(px.size())
    result.fill(Qt.GlobalColor.transparent)
    p            = QPainter(result)
    p.drawPixmap(offset_x, offset_y, px)
    p.end()
    return result


def _slide_in_left(px: QPixmap, progress: float, params: dict) -> QPixmap:
    return _slide_in(px, progress, params, dx=-1, dy=0)


def _slide_in_right(px: QPixmap, progress: float, params: dict) -> QPixmap:
    return _slide_in(px, progress, params, dx=1, dy=0)


def _slide_in_up(px: QPixmap, progress: float, params: dict) -> QPixmap:
    return _slide_in(px, progress, params, dx=0, dy=-1)


def _slide_in_down(px: QPixmap, progress: float, params: dict) -> QPixmap:
    return _slide_in(px, progress, params, dx=0, dy=1)


def _zoom_out(px: QPixmap, progress: float, params: dict) -> QPixmap:
    scale_amount = float(params.get("scale_amount", 0.30))
    easing = params.get("easing", "linear")
    t = _ease(progress, easing)
    scale = 1.0 + scale_amount - t * scale_amount
    w, h = px.width(), px.height()
    sw, sh = max(w, int(w * scale)), max(h, int(h * scale))
    scaled = px.scaled(sw, sh, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                       Qt.TransformationMode.SmoothTransformation)
    return scaled.copy(QRect((scaled.width() - w) // 2, (scaled.height() - h) // 2, w, h))


# ── Audio visualizer ─────────────────────────────────────────────────

def _hz_to_mel(hz: float) -> float:
    return 2595.0 * math.log10(1.0 + hz / 700.0) if hz > 0 else 0.0


def _slice_spectrum(spec: np.ndarray, audio_data, freq_lo: float, freq_hi: float,
                    n_out: int) -> np.ndarray:
    """Slice mel-band spectrum to [freq_lo, freq_hi] Hz and resample to n_out bands."""
    n_in = len(spec)
    sr = getattr(audio_data, "sr", 44100)
    mel_max = _hz_to_mel(sr / 2.0)
    mel_lo  = _hz_to_mel(max(0.0, freq_lo))
    mel_hi  = _hz_to_mel(min(sr / 2.0, max(float(freq_hi), freq_lo + 1.0)))
    band_lo = max(0, int(n_in * mel_lo / mel_max))
    band_hi = min(n_in, max(band_lo + 1, int(n_in * mel_hi / mel_max)))
    sliced  = spec[band_lo:band_hi]
    if len(sliced) == 0:
        sliced = spec
    n_out = max(1, n_out)
    if len(sliced) == n_out:
        return sliced
    indices = np.linspace(0, len(sliced) - 1, n_out)
    return np.interp(indices, np.arange(len(sliced)), sliced).astype(np.float32)


def _viz_bar(p: QPainter, w: int, h: int, spec: np.ndarray, amp: float,
             col: QColor, _ad, _ms: int, thickness: int = 2) -> None:
    n = len(spec)
    bw = w / n
    p.setBrush(QBrush(col))
    p.setPen(Qt.PenStyle.NoPen)
    gap = max(0, thickness - 1)
    for i, v in enumerate(spec):
        bh = max(1, int(v * h * 0.85))
        p.drawRect(int(i * bw), h - bh, max(1, int(bw) - gap), bh)


def _viz_mirror_bar(p: QPainter, w: int, h: int, spec: np.ndarray, amp: float,
                    col: QColor, _ad, _ms: int, thickness: int = 2) -> None:
    n = len(spec)
    bw = w / n
    cy = h // 2
    p.setBrush(QBrush(col))
    p.setPen(Qt.PenStyle.NoPen)
    gap = max(0, thickness - 1)
    for i, v in enumerate(spec):
        bh = max(1, int(v * cy * 0.9))
        x = int(i * bw)
        pw = max(1, int(bw) - gap)
        p.drawRect(x, cy - bh, pw, bh)
        p.drawRect(x, cy, pw, bh)


def _viz_circle(p: QPainter, w: int, h: int, spec: np.ndarray, amp: float,
                col: QColor, _ad, _ms: int, thickness: int = 2) -> None:
    cx, cy = w / 2.0, h / 2.0
    base_r = min(w, h) * 0.20 + amp * min(w, h) * 0.08
    n = len(spec)
    p.setPen(QPen(col, max(1, thickness)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.drawEllipse(QPointF(cx, cy), base_r, base_r)
    p.setPen(QPen(col, max(1, thickness - 1)))
    for i in range(n):
        angle = (i / n) * 2.0 * math.pi - math.pi / 2.0
        v = float(spec[i])
        r2 = base_r + v * min(w, h) * 0.28
        p.drawLine(
            QPointF(cx + base_r * math.cos(angle), cy + base_r * math.sin(angle)),
            QPointF(cx + r2    * math.cos(angle), cy + r2    * math.sin(angle)),
        )


def _viz_wave(p: QPainter, w: int, h: int, spec: np.ndarray, amp: float,
              col: QColor, _ad, _ms: int, thickness: int = 2) -> None:
    n = len(spec)
    base_y = h * 0.7
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(col, max(1, thickness)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    pts = [QPointF(i / (n - 1) * w, base_y - spec[i] * h * 0.55) for i in range(n)]
    path.moveTo(pts[0])
    for i in range(1, len(pts) - 1):
        mx = (pts[i].x() + pts[i + 1].x()) / 2.0
        my = (pts[i].y() + pts[i + 1].y()) / 2.0
        path.quadTo(pts[i], QPointF(mx, my))
    path.lineTo(pts[-1])
    p.drawPath(path)


def _viz_filled_wave(p: QPainter, w: int, h: int, spec: np.ndarray, amp: float,
                     col: QColor, _ad, _ms: int, thickness: int = 2) -> None:
    n = len(spec)
    base_y = h * 0.85
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.moveTo(0.0, base_y)
    for i in range(n):
        x = i / (n - 1) * w
        y = base_y - spec[i] * h * 0.75
        path.lineTo(x, y)
    path.lineTo(float(w), base_y)
    path.closeSubpath()
    fill = QColor(col.red(), col.green(), col.blue(), 100)
    p.setBrush(QBrush(fill))
    p.setPen(QPen(col, max(1, thickness)))
    p.drawPath(path)


def _viz_radial(p: QPainter, w: int, h: int, spec: np.ndarray, amp: float,
                col: QColor, _ad, _ms: int, thickness: int = 2) -> None:
    cx, cy = w / 2.0, h / 2.0
    r_min = min(w, h) * 0.06
    r_max = min(w, h) * 0.46
    n = len(spec)
    p.setPen(QPen(col, max(1, thickness)))
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    for i in range(n):
        angle = (i / n) * 2.0 * math.pi
        r = r_min + float(spec[i]) * (r_max - r_min)
        p.drawLine(
            QPointF(cx + r_min * math.cos(angle), cy + r_min * math.sin(angle)),
            QPointF(cx + r     * math.cos(angle), cy + r     * math.sin(angle)),
        )


def _viz_oscilloscope(p: QPainter, w: int, h: int, spec: np.ndarray, amp: float,
                      col: QColor, ad, ms: int, thickness: int = 2) -> None:
    if ad is None:
        return
    wave = ad.get_waveform_slice(ms, w)
    cy = h / 2.0
    p.setPen(QPen(col, max(1, thickness)))
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.moveTo(0.0, cy - float(wave[0]) * cy * 0.9)
    for i in range(1, len(wave)):
        path.lineTo(float(i), cy - float(wave[i]) * cy * 0.9)
    p.drawPath(path)


def _viz_dot_matrix(p: QPainter, w: int, h: int, spec: np.ndarray, amp: float,
                    col: QColor, _ad, _ms: int, thickness: int = 2) -> None:
    cols = len(spec)
    rows = 10
    cw = w / cols
    ch = h / rows
    p.setBrush(QBrush(col))
    p.setPen(Qt.PenStyle.NoPen)
    gap = max(0, thickness - 1)
    for c in range(cols):
        n_lit = max(0, int(float(spec[c]) * rows))
        for r in range(n_lit):
            cx = int(c * cw + cw / 2)
            cy = int((rows - 1 - r) * ch + ch / 2)
            radius = max(1, int(min(cw, ch) / 2 - gap))
            p.drawEllipse(QPointF(cx, cy), radius, radius)


def _viz_frequency_curve(p: QPainter, w: int, h: int, spec: np.ndarray, amp: float,
                         col: QColor, _ad, _ms: int, thickness: int = 2) -> None:
    n = len(spec)
    base_y = h * 0.88
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    pts = [QPointF(i / (n - 1) * w, base_y - float(spec[i]) * h * 0.82) for i in range(n)]
    path.moveTo(pts[0])
    for i in range(1, len(pts)):
        if i < len(pts) - 1:
            mx = (pts[i].x() + pts[i + 1].x()) / 2.0
            my = (pts[i].y() + pts[i + 1].y()) / 2.0
            path.quadTo(pts[i], QPointF(mx, my))
        else:
            path.lineTo(pts[i])
    glow = QColor(col.red(), col.green(), col.blue(), 60)
    p.setPen(QPen(glow, max(1, thickness) * 3))
    p.drawPath(path)
    p.setPen(QPen(col, max(1, thickness)))
    p.drawPath(path)


def _viz_concentric(p: QPainter, w: int, h: int, spec: np.ndarray, amp: float,
                    col: QColor, _ad, _ms: int, thickness: int = 2) -> None:
    cx, cy = w / 2.0, h / 2.0
    n_circles = 8
    max_r = min(w, h) * 0.44
    step = len(spec) // n_circles
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    for i in range(n_circles):
        v = float(spec[i * step]) if i * step < len(spec) else 0.0
        r = (i + 1) / n_circles * max_r * (0.4 + v * 0.6)
        alpha = max(40, int(v * 220))
        pen_w = max(1.0, v * thickness * 2.0)
        c = QColor(col.red(), col.green(), col.blue(), alpha)
        p.setPen(QPen(c, pen_w))
        p.drawEllipse(QPointF(cx, cy), r, r)


# Styles whose natural anchor is the bottom edge (grow upward)
_LINEAR_VIZ = frozenset({"bar", "wave", "filled_wave", "dot_matrix", "frequency_curve"})

_VIZ_DISPATCH: dict[str, Callable] = {
    "bar":             _viz_bar,
    "mirror_bar":      _viz_mirror_bar,
    "circle":          _viz_circle,
    "wave":            _viz_wave,
    "filled_wave":     _viz_filled_wave,
    "radial":          _viz_radial,
    "oscilloscope":    _viz_oscilloscope,
    "dot_matrix":      _viz_dot_matrix,
    "frequency_curve": _viz_frequency_curve,
    "concentric":      _viz_concentric,
}


def _visualizer(px: QPixmap, progress: float, params: dict) -> QPixmap:
    audio_data = params.get("_audio_data")
    if audio_data is None:
        return px
    clip_dur     = float(params.get("_clip_duration_ms", 0))
    tl_ms        = int(params.get("_clip_timeline_ms", 0))
    abs_ms       = tl_ms + int(progress * clip_dur)
    style        = params.get("style", "bar")
    cr           = int(params.get("color_r", 0))
    cg           = int(params.get("color_g", 200))
    cb           = int(params.get("color_b", 255))
    cr2          = int(params.get("color2_r", cr))
    cg2          = int(params.get("color2_g", cg))
    cb2          = int(params.get("color2_b", cb))
    cr3          = int(params.get("color3_r", 255))
    cg3          = int(params.get("color3_g", 255))
    cb3          = int(params.get("color3_b", 255))
    color1_pos     = float(params.get("color1_pos", 0.0))
    color2_pos     = float(params.get("color2_pos", 0.5))
    color3_pos     = float(params.get("color3_pos", 1.0))
    viz_color_count = int(params.get("viz_color_count", 3))
    viz_op         = float(params.get("viz_opacity", 1.0))
    viz_y_px     = float(params.get("viz_y_px", 0))
    viz_h_ratio  = float(params.get("viz_height", 1.0))
    viz_gradient  = params.get("viz_gradient", "none")
    viz_freq_lo   = float(params.get("viz_freq_lo", 0))
    viz_freq_hi   = float(params.get("viz_freq_hi", 20000))
    viz_bands     = max(1, int(params.get("viz_bands", 32)))
    viz_thickness = max(1, int(params.get("viz_thickness", 2)))
    raw_spectrum  = audio_data.get_spectrum(abs_ms)
    amplitude     = audio_data.get_amplitude(abs_ms)
    spectrum      = _slice_spectrum(raw_spectrum, audio_data, viz_freq_lo, viz_freq_hi, viz_bands)

    W = px.width()
    H = px.height()
    draw_h = max(1, int(H * viz_h_ratio))
    if style in _LINEAR_VIZ:
        # Bottom-anchored: viz_y_px offsets the bottom edge up from the frame bottom
        draw_y = H - int(viz_y_px) - draw_h
    else:
        # Center-anchored: viz_y_px offsets the center up from the frame center
        draw_y = int(H / 2.0 - draw_h / 2.0 - viz_y_px)

    color  = QColor(cr, cg, cb)
    color2 = QColor(cr2, cg2, cb2)
    color3 = QColor(cr3, cg3, cb3)

    result = QPixmap(px.size())
    result.fill(Qt.GlobalColor.transparent)
    p = QPainter(result)
    p.drawPixmap(0, 0, px)
    p.setOpacity(viz_op)

    draw_fn = _VIZ_DISPATCH.get(style, _viz_bar)

    if viz_gradient == "none":
        p.save()
        p.setClipRect(0, draw_y, W, draw_h)
        p.translate(0, draw_y)
        draw_fn(p, W, draw_h, spectrum, amplitude, color, audio_data, abs_ms, viz_thickness)
        p.restore()
    else:
        # Draw visualizer shape in white on transparent temp pixmap
        tmp = QPixmap(W, draw_h)
        tmp.fill(Qt.GlobalColor.transparent)
        ptmp = QPainter(tmp)
        draw_fn(ptmp, W, draw_h, spectrum, amplitude, QColor(255, 255, 255), audio_data, abs_ms, viz_thickness)
        ptmp.end()

        # Create gradient fill pixmap
        grad_px = QPixmap(W, draw_h)
        grad_px.fill(Qt.GlobalColor.transparent)
        pgrad = QPainter(grad_px)
        if viz_gradient == "horizontal":
            lg = QLinearGradient(0, 0, W, 0)
        else:
            # Vertical: Color1=bottom(min amplitude), Color3=top(max amplitude).
            # Scale gradient top to actual max bar height so Color3 lands exactly
            # at the peak of the loudest bar in this frame.
            max_v = float(np.max(spectrum)) if len(spectrum) > 0 else 1.0
            grad_top_y = max(0, draw_h - int(max_v * draw_h))
            lg = QLinearGradient(0, draw_h, 0, grad_top_y)
        lg.setColorAt(color1_pos, color)
        lg.setColorAt(color2_pos, color2)
        if viz_color_count >= 3:
            lg.setColorAt(color3_pos, color3)
        pgrad.fillRect(0, 0, W, draw_h, QBrush(lg))
        pgrad.end()

        # Mask gradient with visualizer shape (DestinationIn uses source alpha)
        colored = QPixmap(W, draw_h)
        colored.fill(Qt.GlobalColor.transparent)
        pc = QPainter(colored)
        pc.drawPixmap(0, 0, grad_px)
        pc.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        pc.drawPixmap(0, 0, tmp)
        pc.end()

        p.drawPixmap(0, draw_y, colored)

    p.end()
    return result


def render_visualizer_clip(
    width: int,
    height: int,
    progress: float = 0.5,
    viz_params: dict | None = None,
    clip_duration_ms: int = 0,
    clip_timeline_ms: int = 0,
    audio_data=None,
) -> QPixmap:
    """Render a standalone visualizer clip on a transparent background."""
    px = QPixmap(width, height)
    px.fill(Qt.GlobalColor.transparent)
    params = {**EFFECT_DEFAULTS.get("visualizer", {}), **(viz_params or {})}
    params["_clip_duration_ms"] = clip_duration_ms
    params["_clip_timeline_ms"] = clip_timeline_ms
    params["_audio_data"] = audio_data
    return _visualizer(px, progress, params)


def _chromatic_aberration(px: QPixmap, progress: float, params: dict) -> QPixmap:
    amount = float(params.get("amount", 0.30))
    if params.get("beat_sync", False):
        audio_data = params.get("_audio_data")
        if audio_data is not None:
            tl_ms  = int(params.get("_clip_timeline_ms", 0))
            dur_ms = float(params.get("_clip_duration_ms", 0))
            abs_ms = tl_ms + int(progress * dur_ms)
            amount = amount * audio_data.get_amplitude(abs_ms)
    if params.get("random_vary", False):
        tl_ms  = int(params.get("_clip_timeline_ms", 0))
        dur_ms = float(params.get("_clip_duration_ms", 0))
        abs_ms = tl_ms + int(progress * dur_ms)
        bucket = (abs_ms // 100) + 1  # varies every 100 ms; +1 avoids bucket=0 → hash=0
        h2  = (bucket * 2654435761) & 0xFFFFFFFF
        h2 ^= h2 >> 16
        h2  = (h2 * 2246822519) & 0xFFFFFFFF
        h2 ^= h2 >> 13
        amount = amount * ((h2 & 0xFFFF) / 0xFFFF)
    if amount <= 0:
        return px
    arr, w, h = _to_arr(px)
    out = arr.copy()
    direction = params.get("direction", "horizontal")
    shift = max(1, round(amount * w * 0.04))
    if direction == "horizontal":
        out[:, shift:,     0] = arr[:, :w - shift, 0]
        out[:, :shift,     0] = arr[:, :1,          0]
        out[:, :w - shift, 2] = arr[:, shift:,      2]
        out[:, w - shift:, 2] = arr[:, -1:,         2]
    else:
        cx, cy = w / 2.0, h / 2.0
        ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
        dx = (xs - cx) / max(cx, 1.0)
        dy = (ys - cy) / max(cy, 1.0)
        xi_r = np.clip((xs + dx * shift).astype(np.int32), 0, w - 1)
        yi_r = np.clip((ys + dy * shift).astype(np.int32), 0, h - 1)
        xi_b = np.clip((xs - dx * shift).astype(np.int32), 0, w - 1)
        yi_b = np.clip((ys - dy * shift).astype(np.int32), 0, h - 1)
        out[:, :, 0] = arr[yi_r, xi_r, 0]
        out[:, :, 2] = arr[yi_b, xi_b, 2]
    return _from_arr(out)


def _bloom(px: QPixmap, _p: float, params: dict) -> QPixmap:
    amount    = float(params.get("amount", 0.60))
    threshold = float(params.get("threshold", 0.65))
    radius    = max(2, int(params.get("radius", 12)))
    if amount <= 0:
        return px
    arr, w, h = _to_arr(px)
    src = arr.astype(np.float32)
    luma = 0.299 * src[:, :, 0] + 0.587 * src[:, :, 1] + 0.114 * src[:, :, 2]
    mask = (luma > threshold * 255.0).astype(np.float32)
    bright = src.copy()
    bright[:, :, :3] *= mask[:, :, np.newaxis]
    for ch in range(3):
        blurred = _blur1d(_blur1d(bright[:, :, ch], radius, 0), radius, 1)
        blurred = np.clip(blurred * amount, 0.0, 255.0)
        src[:, :, ch] = np.clip(255.0 - (255.0 - src[:, :, ch]) * (255.0 - blurred) / 255.0, 0.0, 255.0)
    src[:, :, 3] = arr[:, :, 3].astype(np.float32)
    return _from_arr(np.clip(src, 0, 255).astype(np.uint8))


def _strobe(px: QPixmap, progress: float, params: dict) -> QPixmap:
    amount    = float(params.get("amount", 0.90))
    threshold = float(params.get("threshold", 0.70))
    color     = params.get("color", "white")
    beat_sync = params.get("beat_sync", True)

    flash_amp = 0.0
    if beat_sync:
        audio_data = params.get("_audio_data")
        if audio_data is not None:
            tl_ms  = int(params.get("_clip_timeline_ms", 0))
            dur_ms = float(params.get("_clip_duration_ms", 0))
            abs_ms = tl_ms + int(progress * dur_ms)
            amp = audio_data.get_amplitude(abs_ms)
            if amp >= threshold:
                flash_amp = amount
    else:
        # サイン波で定期的に明滅
        flash_amp = amount * max(0.0, math.sin(progress * math.pi * 20) ** 2)

    if flash_amp <= 0:
        return px

    arr, w, h = _to_arr(px)
    if color == "white":
        flash = np.array([255, 255, 255, 255], dtype=np.float32)
    elif color == "black":
        flash = np.array([0, 0, 0, 255], dtype=np.float32)
    else:
        flash = np.array([255, 0, 0, 255], dtype=np.float32)

    src = arr.astype(np.float32)
    out = src * (1.0 - flash_amp) + flash * flash_amp
    out[:, :, 3] = src[:, :, 3]
    return _from_arr(np.clip(out, 0, 255).astype(np.uint8))


def _mirror(px: QPixmap, _p: float, params: dict) -> QPixmap:
    mode   = params.get("mode", "lr")
    source = params.get("source", "left")
    arr, w, h = _to_arr(px)
    out = arr.copy()
    if mode in ("lr", "both"):
        half = w // 2
        if source == "left":
            out[:, half:w, :] = arr[:, :half, :][:, ::-1, :]
        else:
            out[:, :half, :] = arr[:, half:w, :][:, ::-1, :]
    if mode in ("ud", "both"):
        half = h // 2
        if source == "top":
            out[half:h, :, :] = arr[:half, :, :][::-1, :, :]
        else:
            out[:half, :, :] = arr[half:h, :, :][::-1, :, :]
    return _from_arr(out)


def _zoom_blur(px: QPixmap, _p: float, params: dict) -> QPixmap:
    amount  = float(params.get("amount", 0.40))
    samples = max(2, int(params.get("samples", 8)))
    if amount <= 0:
        return px
    arr, w, h = _to_arr(px)
    cx, cy = w / 2.0, h / 2.0
    result = np.zeros_like(arr, dtype=np.float32)
    ys_base = np.arange(h)
    xs_base = np.arange(w)
    for i in range(samples):
        scale_f = 1.0 + amount * 0.3 * i / max(samples - 1, 1)
        xs = np.clip(((xs_base - cx) / scale_f + cx).astype(np.int32), 0, w - 1)
        ys = np.clip(((ys_base - cy) / scale_f + cy).astype(np.int32), 0, h - 1)
        result += arr[np.ix_(ys, xs)].astype(np.float32)
    result /= samples
    return _from_arr(result.astype(np.uint8))


def _pixelate(px: QPixmap, _p: float, params: dict) -> QPixmap:
    bsize = max(2, int(params.get("block_size", 16)))
    arr, w, h = _to_arr(px)
    small = arr[::bsize, ::bsize]
    out   = np.repeat(np.repeat(small, bsize, axis=0), bsize, axis=1)
    return _from_arr(out[:h, :w])


def _color_overlay(px: QPixmap, _p: float, params: dict) -> QPixmap:
    opacity    = float(params.get("opacity", 0.40))
    blend_mode = params.get("blend_mode", "screen")
    cr = float(params.get("color_r", 255))
    cg = float(params.get("color_g", 100))
    cb = float(params.get("color_b", 200))
    if opacity <= 0:
        return px
    arr, w, h = _to_arr(px)
    src     = arr.astype(np.float32)
    overlay = np.full((h, w, 4), [cr, cg, cb, 255.0], dtype=np.float32)
    if blend_mode == "multiply":
        blended = src * overlay / 255.0
    elif blend_mode == "screen":
        blended = 255.0 - (255.0 - src) * (255.0 - overlay) / 255.0
    elif blend_mode == "overlay":
        low  = 2.0 * src * overlay / 255.0
        high = 255.0 - 2.0 * (255.0 - src) * (255.0 - overlay) / 255.0
        blended = np.where(src < 128.0, low, high)
    else:
        blended = overlay
    out = src * (1.0 - opacity) + blended * opacity
    out[:, :, 3] = src[:, :, 3]
    return _from_arr(np.clip(out, 0, 255).astype(np.uint8))


def _neon_edge(px: QPixmap, progress: float, params: dict) -> QPixmap:
    amount = float(params.get("amount", 0.80))
    if params.get("beat_sync", False):
        audio_data = params.get("_audio_data")
        if audio_data is not None:
            tl_ms  = int(params.get("_clip_timeline_ms", 0))
            dur_ms = float(params.get("_clip_duration_ms", 0))
            abs_ms = tl_ms + int(progress * dur_ms)
            amount = amount * audio_data.get_amplitude(abs_ms)
    if params.get("random_vary", False):
        amount = amount * _rand_vary(progress)
    threshold   = float(params.get("threshold", 0.15))
    glow_radius = max(1, int(params.get("glow_radius", 6)))
    cr = float(params.get("color_r", 0))
    cg = float(params.get("color_g", 255))
    cb = float(params.get("color_b", 200))
    if amount <= 0:
        return px
    arr, w, h = _to_arr(px)
    src  = arr.astype(np.float32)
    gray = (0.299 * src[:, :, 0] + 0.587 * src[:, :, 1] + 0.114 * src[:, :, 2])
    gx   = np.abs(np.diff(gray, axis=1, prepend=gray[:, :1]))
    gy   = np.abs(np.diff(gray, axis=0, prepend=gray[:1, :]))
    edge = gx + gy
    edge[edge < threshold * 255.0] = 0.0
    for _ in range(2):
        edge = _blur1d(_blur1d(edge, glow_radius, 0), glow_radius, 1)
    mx = edge.max()
    if mx > 0:
        edge = edge / mx
    glow_r = np.clip(edge * cr * amount, 0.0, 255.0)
    glow_g = np.clip(edge * cg * amount, 0.0, 255.0)
    glow_b = np.clip(edge * cb * amount, 0.0, 255.0)
    out = src.copy()
    out[:, :, 0] = np.clip(255.0 - (255.0 - src[:, :, 0]) * (255.0 - glow_r) / 255.0, 0.0, 255.0)
    out[:, :, 1] = np.clip(255.0 - (255.0 - src[:, :, 1]) * (255.0 - glow_g) / 255.0, 0.0, 255.0)
    out[:, :, 2] = np.clip(255.0 - (255.0 - src[:, :, 2]) * (255.0 - glow_b) / 255.0, 0.0, 255.0)
    return _from_arr(out.astype(np.uint8))


def _radial_blur(px: QPixmap, _p: float, params: dict) -> QPixmap:
    amount      = float(params.get("amount", 0.50))
    center_size = float(params.get("center_size", 0.40))
    softness    = float(params.get("softness", 0.30))
    if amount <= 0:
        return px
    arr, w, h = _to_arr(px)

    cy, cx = h / 2.0, w / 2.0
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    dist = np.sqrt(
        ((xs - cx) / max(cx, 1.0)) ** 2 + ((ys - cy) / max(cy, 1.0)) ** 2
    ) / np.sqrt(2.0)

    outer = min(center_size + max(softness, 0.01), 1.0)
    mask = np.clip((dist - center_size) / max(outer - center_size, 1e-6), 0.0, 1.0)

    radius = max(1, int(amount * min(w, h) * 0.06))
    blurred = arr.astype(np.float32)
    for ch in range(3):
        blurred[:, :, ch] = _blur1d(_blur1d(blurred[:, :, ch], radius, 0), radius, 1)

    m = mask[:, :, np.newaxis]
    out = arr.astype(np.float32) * (1.0 - m) + blurred * m
    out[:, :, 3] = arr[:, :, 3]
    return _from_arr(np.clip(out, 0, 255).astype(np.uint8))


def _tilt_shift(px: QPixmap, _p: float, params: dict) -> QPixmap:
    amount     = float(params.get("amount", 0.50))
    center     = float(params.get("center", 0.50))
    band_width = float(params.get("band_width", 0.25))
    softness   = float(params.get("softness", 0.20))
    if amount <= 0:
        return px
    arr, w, h = _to_arr(px)

    ys = np.arange(h, dtype=np.float32) / h
    half = band_width / 2.0
    dist = np.abs(ys - center) - half          # negative inside band
    mask_1d = np.clip(dist / max(softness, 0.01), 0.0, 1.0)
    mask = mask_1d[:, np.newaxis, np.newaxis]

    radius = max(1, int(amount * h * 0.06))
    blurred = arr.astype(np.float32)
    for ch in range(3):
        blurred[:, :, ch] = _blur1d(_blur1d(blurred[:, :, ch], radius, 0), radius, 1)

    out = arr.astype(np.float32) * (1.0 - mask) + blurred * mask
    out[:, :, 3] = arr[:, :, 3]
    return _from_arr(np.clip(out, 0, 255).astype(np.uint8))


def _edge_blur(px: QPixmap, _p: float, params: dict) -> QPixmap:
    amount    = float(params.get("amount", 0.60))
    threshold = float(params.get("threshold", 0.10))
    radius    = max(2, int(params.get("radius", 8)))
    if amount <= 0:
        return px
    arr, w, h = _to_arr(px)

    gray = (0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]).astype(np.float32) / 255.0
    gx = np.abs(np.diff(gray, axis=1, prepend=gray[:, :1]))
    gy = np.abs(np.diff(gray, axis=0, prepend=gray[:1, :]))
    edge = gx + gy
    max_e = edge.max()
    if max_e > 1e-6:
        edge = edge / max_e
    edge = np.clip((edge - threshold) / max(1.0 - threshold, 1e-6), 0.0, 1.0)

    # Spread the edge mask so blur covers the immediate surroundings of edges
    spread = max(1, radius // 2)
    edge = _blur1d(_blur1d(edge, spread, 0), spread, 1)
    edge = np.clip(edge * amount * 3.0, 0.0, 1.0)

    blurred = arr.astype(np.float32)
    for ch in range(3):
        blurred[:, :, ch] = _blur1d(_blur1d(blurred[:, :, ch], radius, 0), radius, 1)

    m = edge[:, :, np.newaxis]
    out = arr.astype(np.float32) * (1.0 - m) + blurred * m
    out[:, :, 3] = arr[:, :, 3]
    return _from_arr(np.clip(out, 0, 255).astype(np.uint8))


def _outer_glow(px: QPixmap, _p: float, params: dict) -> QPixmap:
    radius = max(1, int(params.get("radius", 20)))
    cr     = int(params.get("color_r", 255))
    cg     = int(params.get("color_g", 255))
    cb     = int(params.get("color_b", 255))
    ca     = int(params.get("color_a", 255))
    if ca <= 0:
        return px

    arr, w, h = _to_arr(px)
    f      = arr.astype(np.float32)
    orig_a = f[:, :, 3]

    silhouette = (orig_a > 128).astype(np.float32)

    if silhouette.min() >= 1.0:
        pad        = radius
        f          = np.pad(f, ((pad, pad), (pad, pad), (0, 0)), mode='constant', constant_values=0)
        silhouette = np.pad(silhouette, ((pad, pad), (pad, pad)), mode='constant', constant_values=0)
        orig_a     = f[:, :, 3]
        h, w       = f.shape[:2]

    blurred = silhouette.copy()
    for _ in range(3):
        blurred = _blur1d(_blur1d(blurred, radius, 0), radius, 1)
    blurred255 = np.clip(blurred * 255.0, 0.0, 255.0)

    outer = np.clip((blurred255 - silhouette * 255.0) / 255.0, 0.0, 1.0)

    out = f.copy()
    mask = outer > 0
    out[mask, 0] = cr
    out[mask, 1] = cg
    out[mask, 2] = cb
    out[mask, 3] = np.clip(outer[mask] * ca, 0.0, 255.0)

    return _from_arr(np.clip(out, 0, 255).astype(np.uint8))


_REGISTRY: dict[str, Callable[[QPixmap, float, dict], QPixmap]] = {
    "fade_in":    _fade_in,
    "fade_out":   _fade_out,
    "grayscale":  _grayscale,
    "sepia":      _sepia,
    "brightness": _brightness,
    "contrast":   _contrast,
    "saturation": _saturation,
    "blur":       _blur,
    "sharpen":    _sharpen,
    "vhs":        _vhs,
    "glitch":     _glitch,
    "lofi":       _lofi,
    "oldfilm":    _oldfilm,
    "instant":    _instant,
    "nightbokeh": _nightbokeh,
    "vignette":   _vignette,
    "flip_h":     _flip_h,
    "flip_v":     _flip_v,
    "zoom_in":       _zoom_in,
    "zoom_out":      _zoom_out,
    "slide_in_left":  _slide_in_left,
    "slide_in_right": _slide_in_right,
    "slide_in_up":    _slide_in_up,
    "slide_in_down":  _slide_in_down,
    "visualizer":             _visualizer,
    "chromatic_aberration":   _chromatic_aberration,
    "bloom":                  _bloom,
    "strobe":                 _strobe,
    "mirror":                 _mirror,
    "zoom_blur":              _zoom_blur,
    "pixelate":               _pixelate,
    "color_overlay":          _color_overlay,
    "neon_edge":              _neon_edge,
    "radial_blur":            _radial_blur,
    "tilt_shift":             _tilt_shift,
    "edge_blur":              _edge_blur,
    "outer_glow":             _outer_glow,
}
