from __future__ import annotations

import dataclasses

from PySide6.QtCore import QThread, Signal

from mv_editor.lyrics.parser import _fill_end_times
from mv_editor.model.lyrics import LyricLine


class LyricsAligner(QThread):
    """Transcribe a vocal stem with stable-whisper and align timestamps to LyricLines."""

    aligned  = Signal(list)   # list[LyricLine]
    progress = Signal(str)
    failed   = Signal(str)

    def __init__(
        self,
        stem_path: str,
        lines: list[LyricLine],
        model_name: str = "base",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._stem_path = stem_path
        self._lines = lines
        self._model_name = model_name

    def run(self) -> None:
        try:
            self.progress.emit("モデルを読み込み中…")
            try:
                import stable_whisper
            except ImportError:
                self.failed.emit(
                    "stable-ts がインストールされていません。\n"
                    "pip install stable-ts を実行してください。"
                )
                return

            model = stable_whisper.load_model(self._model_name)
            self.progress.emit("ボーカルを解析中…")
            result = model.transcribe(self._stem_path, language="ja", verbose=False)
            self.progress.emit("歌詞をマッチング中…")
            updated = _align_lyrics(self._lines, result.segments)
            self.aligned.emit(updated)
        except Exception as exc:
            self.failed.emit(str(exc))


def _align_lyrics(lines: list[LyricLine], segments) -> list[LyricLine]:
    """Match each LyricLine to the best-fitting whisper segment (preserves order)."""
    try:
        from rapidfuzz import fuzz as _fuzz
        _score = lambda a, b: _fuzz.WRatio(a, b)
    except ImportError:
        _score = None

    result: list[LyricLine] = []
    seg_idx = 0
    n_segs = len(segments)

    for line in lines:
        if seg_idx >= n_segs:
            result.append(dataclasses.replace(line))
            continue

        if _score is not None:
            # Fuzzy-match within a look-ahead window of 8 segments
            window_end = min(seg_idx + 8, n_segs)
            best_s, best_i = -1.0, seg_idx
            for i in range(seg_idx, window_end):
                s = _score(line.text, segments[i].text)
                if s > best_s:
                    best_s, best_i = s, i
        else:
            best_i = seg_idx

        result.append(LyricLine(
            start_ms=int(segments[best_i].start * 1000),
            end_ms=-1,
            text=line.text,
        ))
        seg_idx = best_i + 1

    # Fill end_ms: timed lines are same objects in result, so in-place mutation propagates
    timed = sorted([l for l in result if l.timed], key=lambda l: l.start_ms)
    _fill_end_times(timed)
    return result
