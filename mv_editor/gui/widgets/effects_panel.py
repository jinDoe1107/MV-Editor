from __future__ import annotations

from PySide6.QtCore import QMimeData, Qt
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (
    QAbstractItemView,
    QGroupBox,
    QLabel,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

MIME_EFFECT = "application/x-mv-effect"

EFFECTS_LIST: list[tuple[str, str, str, str]] = [
    # (id, label, category, tooltip)
    ("fade_in",       "フェードイン",       "トランジション", "クリップの開始を徐々に明るく"),
    ("fade_out",      "フェードアウト",     "トランジション", "クリップの終了を徐々に暗く"),
    ("slide_in_left", "スライドイン←",     "トランジション", "左からスライドインする"),
    ("slide_in_right","スライドイン→",     "トランジション", "右からスライドインする"),
    ("slide_in_up",   "スライドイン↑",     "トランジション", "上からスライドインする"),
    ("slide_in_down", "スライドイン↓",     "トランジション", "下からスライドインする"),
    ("grayscale",  "グレースケール", "色調補正",       "映像を白黒に変換"),
    ("sepia",      "セピア",         "色調補正",       "映像をセピアトーンに変換"),
    ("brightness", "明るさ↑",        "色調補正",       "映像の明るさを上げる"),
    ("contrast",   "コントラスト↑",  "色調補正",       "映像のコントラストを上げる"),
    ("saturation", "彩度↑",          "色調補正",       "映像の彩度を上げる"),
    ("blur",       "ブラー",         "フィルター",     "映像をぼかす (ガウスブラー)"),
    ("sharpen",    "シャープ",       "フィルター",     "映像をシャープにする"),
    ("vignette",   "ビネット",       "フィルター",     "映像の周囲を暗くする"),
    ("vhs",        "VHS加工",        "フィルター",     "クロマアバレーション・スキャンライン・ノイズ"),
    ("glitch",     "グリッチ加工",   "フィルター",     "ランダムなブロックずれとRGB分離"),
    ("lofi",       "Lofi加工",       "フィルター",     "ウォームトーン・脱彩度・フィルムグレイン"),
    ("oldfilm",    "オールドフィルム", "フィルター",   "垂直ジッター・ダスト・スクラッチ・褪色"),
    ("instant",    "インスタントカメラ", "フィルター", "ブラックリフト・ウォームトーン・光漏れ"),
    ("nightbokeh", "夜景ボケ",          "フィルター", "デフォーカスブラー・ハイライトボケ・青みトーン"),
    ("flip_h",     "左右反転",       "変形",           "映像を水平に反転"),
    ("flip_v",     "上下反転",       "変形",           "映像を垂直に反転"),
    ("zoom_in",    "ズームイン",     "変形",           "クリップをズームインするアニメーション"),
    ("zoom_out",   "ズームアウト",   "変形",           "クリップをズームアウトするアニメーション"),
    ("strobe",               "ストロボ",           "トランジション", "ビートに合わせて画面をフラッシュ"),
    ("bloom",                "ブルーム",           "フィルター",     "明るい部分をにじませて発光感を演出"),
    ("chromatic_aberration", "色収差",             "フィルター",     "RGBチャンネルをずらして色収差を再現"),
    ("pixelate",             "モザイク",           "フィルター",     "モザイク（ブロックピクセル化）"),
    ("neon_edge",            "ネオンエッジ",       "フィルター",     "輪郭を検出して発光させる"),
    ("color_overlay",        "カラーオーバーレイ", "色調補正",       "単色を指定ブレンドモードで重ねる"),
    ("mirror",               "ミラー",             "変形",           "上下または左右を反転コピー"),
    ("zoom_blur",            "ズームブラー",       "変形",           "中心から放射状にブラー"),
    ("radial_blur",          "周辺ぼかし",         "フィルター",     "中央クリア・周辺に向かうほどぼける（レンズボケ風）"),
    ("tilt_shift",           "チルトシフト",       "フィルター",     "水平帯のみ鮮明・上下がぼける（ミニチュア風）"),
    ("edge_blur",            "輪郭ぼかし",         "フィルター",     "物体の輪郭部分だけソフトにぼかす"),
    ("outer_glow",          "アウターグロー",     "フィルター",     "対象はそのままに周囲を光らせてぼかす（テキスト・ビジュアライザ向け）"),
]

_EFFECTS = EFFECTS_LIST  # backward-compat alias used internally

EFFECT_LABELS: dict[str, str] = {eid: lbl for eid, lbl, _, _ in EFFECTS_LIST}


class _EffectTree(QTreeWidget):
    def startDrag(self, supported_actions: Qt.DropActions) -> None:
        item = self.currentItem()
        if item is None or item.parent() is None:
            return
        effect_id: str = item.data(0, Qt.ItemDataRole.UserRole)
        if not effect_id:
            return
        mime = QMimeData()
        mime.setData(MIME_EFFECT, effect_id.encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)


class EffectsPanel(QGroupBox):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("エフェクト", parent)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 16, 12, 12)
        root.setSpacing(8)

        hint = QLabel("エフェクトをタイムラインのクリップにドロップ")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #888; font-size: 11px;")
        root.addWidget(hint)

        self._tree = _EffectTree()
        self._tree.setHeaderHidden(True)
        self._tree.setDragEnabled(True)
        self._tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tree.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)

        categories: dict[str, QTreeWidgetItem] = {}
        for effect_id, label, category, tooltip in _EFFECTS:
            if category not in categories:
                cat_item = QTreeWidgetItem(self._tree, [category])
                cat_item.setFlags(cat_item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
                font = cat_item.font(0)
                font.setBold(True)
                cat_item.setFont(0, font)
                categories[category] = cat_item
            child = QTreeWidgetItem(categories[category], [label])
            child.setData(0, Qt.ItemDataRole.UserRole, effect_id)
            child.setToolTip(0, tooltip)

        self._tree.expandAll()
        root.addWidget(self._tree)
