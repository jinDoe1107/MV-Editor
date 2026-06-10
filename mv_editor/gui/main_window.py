from __future__ import annotations

from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import (
    QMainWindow,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mv_editor.audio.analyzer import AnalyzerWorker
from mv_editor.gui.widgets.audio_panel import AudioPanel
from mv_editor.gui.widgets.effects_panel import EffectsPanel
from mv_editor.gui.widgets.export_dialog import ExportDialog
from mv_editor.gui.widgets.graphics_panel import GraphicsPanel
from mv_editor.gui.widgets.lyrics_panel import LyricsPanel
from mv_editor.gui.widgets.media_panel import MediaPanel
from mv_editor.gui.widgets.preview_panel import PreviewPanel
from mv_editor.gui.widgets.properties_panel import PropertiesPanel
from mv_editor.gui.widgets.settings_panel import SettingsPanel


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("MV Editor")
        self.setMinimumSize(800, 600)
        self.resize(2160, 1440)

        central = QWidget()
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(0)

        # ── outer vertical splitter: top area | timeline ─────────────
        v_splitter = QSplitter(Qt.Orientation.Vertical)
        v_splitter.setChildrenCollapsible(False)

        # ── top area: preview (left) | sub tabs (right) ───────────────
        h_splitter = QSplitter(Qt.Orientation.Horizontal)
        h_splitter.setChildrenCollapsible(False)

        self._preview_panel = PreviewPanel()
        self._preview_panel.setMinimumHeight(200)
        h_splitter.addWidget(self._preview_panel)

        # ── sub area (right): 素材 / 歌詞 tabs ───────────────────────
        self._sub_tabs = QTabWidget()
        self._sub_tabs.setMinimumWidth(260)

        self._media_panel = MediaPanel()
        self._lyrics_panel = LyricsPanel()
        self._effects_panel = EffectsPanel()
        self._graphics_panel = GraphicsPanel()
        self._properties_panel = PropertiesPanel()
        self._settings_panel = SettingsPanel()

        self._sub_tabs.addTab(self._media_panel, "素材")
        self._sub_tabs.addTab(self._lyrics_panel, "歌詞")
        self._sub_tabs.addTab(self._effects_panel, "エフェクト")
        self._sub_tabs.addTab(self._graphics_panel, "グラフィック")
        self._sub_tabs.addTab(self._properties_panel, "プロパティ")
        self._sub_tabs.addTab(self._settings_panel, "設定")

        h_splitter.addWidget(self._sub_tabs)
        h_splitter.setStretchFactor(0, 2)
        h_splitter.setStretchFactor(1, 1)

        v_splitter.addWidget(h_splitter)

        # ── timeline (bottom) ─────────────────────────────────────────
        self._audio_panel = AudioPanel()
        self._audio_panel.setMinimumHeight(120)
        v_splitter.addWidget(self._audio_panel)

        v_splitter.setStretchFactor(0, 3)
        v_splitter.setStretchFactor(1, 1)
        root.addWidget(v_splitter, stretch=1)

        # ── status bar ───────────────────────────────────────────────
        self._status = QStatusBar()
        self.setStatusBar(self._status)
        self._status.showMessage("音声ファイルと素材を選択し、素材をタイムラインにドロップしてください")

        # ── playback / export state ──────────────────────────────────
        self._is_playing    = False
        self._audio_pos_ms  = 0
        self._audio_path:   str | None = None
        self._clips:        list = []
        self._output_w:     int = 1920
        self._output_h:     int = 1080
        self._audio_analysis = None          # AudioAnalysisData | None
        self._analyzer_worker: AnalyzerWorker | None = None

        self._wire_signals()
        self._preview_panel.set_output_size(self._output_w, self._output_h)

    def _wire_signals(self) -> None:
        ap = self._audio_panel
        pp = self._preview_panel

        ap.audio_loaded.connect(self._on_audio_loaded)
        ap.clips_changed.connect(self._on_clips_changed)
        ap.position_changed.connect(self._on_position_changed)
        ap.playback_state_changed.connect(self._on_playback_state)

        ap.position_changed.connect(self._lyrics_panel.update_position)
        ap.position_changed.connect(self._properties_panel.set_audio_position)
        self._lyrics_panel.lyrics_loaded.connect(self._on_lyrics_loaded)
        self._lyrics_panel.stem_loaded.connect(ap.load_vocal_stem)

        pp.play_pause_requested.connect(self._on_play_clicked)
        pp.stop_requested.connect(self._on_stop_clicked)
        self._settings_panel.export_requested.connect(self._on_export_clicked)
        ap.duration_changed.connect(pp.set_audio_duration)

        self._media_panel.assets_changed.connect(self._on_assets_changed)
        self._media_panel.asset_double_clicked.connect(pp.open_asset_tab)
        self._settings_panel.size_changed.connect(self._on_output_size_changed)
        self._settings_panel.project_save_requested.connect(self._on_project_save)
        self._settings_panel.project_load_requested.connect(self._on_project_load)

        pp.asset_playback_state_changed.connect(self._on_asset_playback_state)
        pp.tab_changed.connect(self._on_preview_tab_changed)
        pp.clip_position_dragged.connect(self._properties_panel.refresh)
        self._properties_panel.seek_requested.connect(ap._on_seek_requested)

        ap.clip_double_clicked.connect(self._on_clip_double_clicked)
        ap.clip_double_clicked.connect(pp.set_selected_clip)
        ap.clip_double_clicked.connect(ap._timeline.set_selected_clip)
        self._properties_panel.clip_changed.connect(pp.refresh_active_clip)
        self._properties_panel.align_requested.connect(pp.apply_alignment)
        ap.clips_changed.connect(lambda _: self._properties_panel.refresh())

        sc_play = QShortcut(QKeySequence(Qt.Key.Key_Space), self)
        sc_play.setContext(Qt.ShortcutContext.WindowShortcut)
        sc_play.activated.connect(self._on_play_clicked)

        sc_stop = QShortcut(QKeySequence(Qt.Key.Key_Return), self)
        sc_stop.setContext(Qt.ShortcutContext.WindowShortcut)
        sc_stop.activated.connect(self._on_stop_clicked)

    # ------------------------------------------------------------------
    # Play / stop routing
    # ------------------------------------------------------------------

    @Slot()
    def _on_play_clicked(self) -> None:
        if self._preview_panel.active_tab_is_asset():
            self._preview_panel.asset_play_pause()
        else:
            self._audio_panel.do_play_pause()

    @Slot()
    def _on_stop_clicked(self) -> None:
        if self._preview_panel.active_tab_is_asset():
            self._preview_panel.asset_stop()
        else:
            self._audio_panel.do_stop()

    # ------------------------------------------------------------------
    # Preview tab change
    # ------------------------------------------------------------------

    @Slot(int)
    def _on_preview_tab_changed(self, index: int) -> None:
        ap = self._audio_panel
        pp = self._preview_panel
        if index == 0:
            has = ap.has_audio()
            pp.set_play_enabled(has)
            pp.set_stop_enabled(has)
            state = ap.audio_playback_state()
            pp.set_playing(state == QMediaPlayer.PlaybackState.PlayingState)
        else:
            is_video = pp.active_asset_is_video()
            pp.set_play_enabled(is_video)
            pp.set_stop_enabled(is_video)
            pp.set_playing(pp.active_asset_is_playing())

    # ------------------------------------------------------------------
    # Asset playback state → update play button text
    # ------------------------------------------------------------------

    @Slot(QMediaPlayer.PlaybackState)
    def _on_asset_playback_state(self, state: QMediaPlayer.PlaybackState) -> None:
        self._preview_panel.set_playing(state == QMediaPlayer.PlaybackState.PlayingState)

    # ------------------------------------------------------------------
    # Audio panel signals
    # ------------------------------------------------------------------

    @Slot(int, int)
    def _on_output_size_changed(self, w: int, h: int) -> None:
        self._output_w = w
        self._output_h = h
        self._preview_panel.set_output_size(w, h)

    @Slot()
    def _on_export_clicked(self) -> None:
        if not self._audio_path:
            self._status.showMessage("音声ファイルを先に読み込んでください")
            return
        dlg = ExportDialog(
            self._audio_path,
            list(self._clips),
            self._audio_panel.duration_ms(),
            output_width=self._output_w,
            output_height=self._output_h,
            audio_analysis=self._audio_analysis,
            parent=self,
        )
        dlg.exec()

    @Slot(str)
    def _on_audio_loaded(self, path: str) -> None:
        self._audio_path = path
        self._audio_analysis = None
        self._status.showMessage(f"音声読み込み完了: {path}  —  ビジュアライザ解析中…")
        self._settings_panel.set_export_enabled(True)
        if not self._preview_panel.active_tab_is_asset():
            self._preview_panel.set_play_enabled(True)
            self._preview_panel.set_stop_enabled(True)
            self._preview_panel.set_playing(False)
        # Start background audio analysis for the visualizer effect
        if self._analyzer_worker and self._analyzer_worker.isRunning():
            self._analyzer_worker.quit()
        self._analyzer_worker = AnalyzerWorker(path, parent=self)
        self._analyzer_worker.finished.connect(self._on_analysis_done)
        self._analyzer_worker.error.connect(
            lambda e: self._status.showMessage(f"音声解析エラー: {e}")
        )
        self._analyzer_worker.start()

    @Slot(object)
    def _on_analysis_done(self, data) -> None:
        self._audio_analysis = data
        self._preview_panel.set_audio_analysis(data)
        self._status.showMessage("音声解析完了 — ビジュアライザが利用可能です")

    @Slot(list)
    def _on_clips_changed(self, clips: list) -> None:
        self._clips = list(clips)
        self._preview_panel.set_clips(clips)
        n = len(clips)
        self._status.showMessage(
            f"タイムライン: {n} 件のクリップ" if n else "タイムラインにクリップがありません"
        )

    @Slot(int)
    def _on_position_changed(self, ms: int) -> None:
        self._audio_pos_ms = ms
        self._preview_panel.update_position(ms, self._is_playing)

    @Slot(QMediaPlayer.PlaybackState)
    def _on_playback_state(self, state: QMediaPlayer.PlaybackState) -> None:
        self._is_playing = (state == QMediaPlayer.PlaybackState.PlayingState)
        self._preview_panel.set_playing(self._is_playing)
        self._preview_panel.update_position(self._audio_pos_ms, self._is_playing)

    @Slot(list)
    def _on_lyrics_loaded(self, lines: list) -> None:
        n = len(lines)
        timed = sum(1 for l in lines if l.timed)
        if n:
            self._status.showMessage(
                f"歌詞読み込み完了: {n} 行 (タイムスタンプあり: {timed} 行)"
            )
        else:
            self._status.showMessage("歌詞をクリアしました")

    @Slot(object)
    def _on_clip_double_clicked(self, clip) -> None:
        self._properties_panel.set_clip(clip)
        self._sub_tabs.setCurrentWidget(self._properties_panel)

    @Slot(str)
    def _on_project_save(self, path: str) -> None:
        from mv_editor.model.project import save_project
        try:
            save_project(
                path,
                self._audio_path,
                self._output_w,
                self._output_h,
                self._media_panel.paths,
                list(self._clips),
            )
            self._status.showMessage(f"プロジェクトを保存しました: {path}")
        except Exception as e:
            self._status.showMessage(f"保存エラー: {e}")

    @Slot(str)
    def _on_project_load(self, path: str) -> None:
        from mv_editor.model.project import load_project
        try:
            data = load_project(path)
        except Exception as e:
            self._status.showMessage(f"読み込みエラー: {e}")
            return

        # Restore output size
        w, h = data["output_width"], data["output_height"]
        self._output_w, self._output_h = w, h
        self._settings_panel.set_output_size(w, h)
        self._preview_panel.set_output_size(w, h)

        # Restore assets
        assets = [p for p in data["assets"] if p]
        if assets:
            self._media_panel.load_paths(assets)

        # Restore audio (triggers waveform load + audio analysis)
        audio_path = data["audio_path"]
        if audio_path:
            self._audio_panel.load_audio_path(audio_path)

        # Restore clips after a short delay so the audio player is ready
        # (clips_changed fires from restore_clips → preview updates)
        clips = data["clips"]
        self._audio_panel._timeline.restore_clips(clips)

        self._status.showMessage(f"プロジェクトを読み込みました: {path}")

    @Slot(list)
    def _on_assets_changed(self, paths: list) -> None:
        n = len(paths)
        if n:
            self._status.showMessage(f"素材: {n} 件  —  タイムラインへドラッグして配置")
        else:
            self._status.showMessage("素材がクリアされました")
