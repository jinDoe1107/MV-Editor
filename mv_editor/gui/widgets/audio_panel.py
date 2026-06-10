from __future__ import annotations

from PySide6.QtCore import QUrl, Signal, Slot
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtWidgets import (
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from mv_editor.gui.last_dir import get_last_dir, save_last_dir
from mv_editor.gui.widgets.timeline_widget import TimelineWidget


class AudioPanel(QGroupBox):
    audio_loaded             = Signal(str)
    clips_changed            = Signal(list)                        # list[ClipItem]
    position_changed         = Signal(int)                         # ms
    duration_changed         = Signal(int)                         # ms
    playback_state_changed   = Signal(QMediaPlayer.PlaybackState)
    clip_double_clicked      = Signal(object)                      # ClipItem

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("音声ファイル", parent)

        self._player = QMediaPlayer(self)
        self._audio_out = QAudioOutput(self)
        self._player.setAudioOutput(self._audio_out)
        self._audio_out.setVolume(1.0)

        self._build_ui()
        self._connect_signals()

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 16, 12, 12)
        root.setSpacing(8)

        # file picker row
        file_row = QHBoxLayout()
        self._path_edit = QLineEdit()
        self._path_edit.setReadOnly(True)
        self._path_edit.setPlaceholderText("音声ファイルを選択してください (mp3 / wav)")
        self._browse_btn = QPushButton("参照…")
        self._browse_btn.setFixedWidth(72)
        file_row.addWidget(self._path_edit)
        file_row.addWidget(self._browse_btn)
        root.addLayout(file_row)

        # timeline (waveform + clip blocks)
        self._timeline = TimelineWidget()
        root.addWidget(self._timeline)

    # ------------------------------------------------------------------
    # Signals
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        self._browse_btn.clicked.connect(self._on_browse)
        self._timeline.seek_requested.connect(self._on_seek_requested)
        self._timeline.clips_changed.connect(self.clips_changed)
        self._timeline.clip_double_clicked.connect(self.clip_double_clicked)

        self._player.durationChanged.connect(self._on_duration_changed)
        self._player.positionChanged.connect(self._on_position_changed)
        self._player.playbackStateChanged.connect(self._on_playback_state_changed)

    # ------------------------------------------------------------------
    # Public API for MainWindow routing
    # ------------------------------------------------------------------

    def load_audio_path(self, path: str) -> None:
        """Programmatically load an audio file (called from project load)."""
        if path:
            self._load(path)

    def do_play_pause(self) -> None:
        if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._player.pause()
        else:
            self._player.play()

    def do_stop(self) -> None:
        self._player.stop()

    def load_vocal_stem(self, path: str) -> None:
        self._timeline.load_vocal_stem(path)

    def has_audio(self) -> bool:
        return self._player.source().isValid()

    def audio_playback_state(self) -> QMediaPlayer.PlaybackState:
        return self._player.playbackState()

    def duration_ms(self) -> int:
        return self._player.duration()

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot()
    def _on_browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "音声ファイルを開く",
            get_last_dir("audio"),
            "音声ファイル (*.mp3 *.wav *.aac *.flac *.ogg);;すべてのファイル (*)",
        )
        if path:
            save_last_dir("audio", path)
            self._load(path)

    def _load(self, path: str) -> None:
        self._player.stop()
        self._player.setSource(QUrl.fromLocalFile(path))
        self._path_edit.setText(path)
        self._timeline.load_file(path)
        self.audio_loaded.emit(path)

    @Slot(int)
    def _on_seek_requested(self, ms: int) -> None:
        self._player.setPosition(ms)
        self._timeline.set_position(ms)

    @Slot(int)
    def _on_duration_changed(self, duration_ms: int) -> None:
        self._timeline.set_duration(duration_ms)
        self.duration_changed.emit(duration_ms)

    @Slot(int)
    def _on_position_changed(self, position_ms: int) -> None:
        if not self._timeline._pressing:
            self._timeline.set_position(position_ms)
        self.position_changed.emit(position_ms)

    @Slot(QMediaPlayer.PlaybackState)
    def _on_playback_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        self.playback_state_changed.emit(state)
