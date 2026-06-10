from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QThread, Signal

_N_BANDS = 32
_HOP_LENGTH = 512
_N_FFT = 2048


@dataclass
class AudioAnalysisData:
    fps: float              # analysis frames per second (sr / hop_length)
    n_bands: int
    amplitude: np.ndarray  # (n_frames,) float32, normalized 0-1
    spectrum: np.ndarray   # (n_frames, n_bands) float32, normalized 0-1
    raw_y: np.ndarray      # (n_samples,) float32 waveform (-1 to 1)
    sr: int                # sample rate

    def frame_at(self, ms: int) -> int:
        idx = int(ms / 1000.0 * self.fps)
        return max(0, min(idx, len(self.amplitude) - 1))

    def get_amplitude(self, ms: int) -> float:
        return float(self.amplitude[self.frame_at(ms)])

    def get_spectrum(self, ms: int) -> np.ndarray:
        return self.spectrum[self.frame_at(ms)]

    def get_waveform_slice(self, ms: int, n_samples: int = 512) -> np.ndarray:
        center = int(ms / 1000.0 * self.sr)
        half = n_samples // 2
        start = max(0, center - half)
        end = start + n_samples
        if end > len(self.raw_y):
            end = len(self.raw_y)
            start = max(0, end - n_samples)
        chunk = self.raw_y[start:end]
        if len(chunk) < n_samples:
            chunk = np.pad(chunk, (0, n_samples - len(chunk)))
        return chunk


def analyze_audio(path: str, n_bands: int = _N_BANDS) -> AudioAnalysisData:
    import librosa
    y, sr = librosa.load(path, mono=True, sr=None)
    D = np.abs(librosa.stft(y, n_fft=_N_FFT, hop_length=_HOP_LENGTH))
    mel_fb = librosa.filters.mel(sr=sr, n_fft=_N_FFT, n_mels=n_bands)
    mel_spec = (mel_fb @ D).astype(np.float32)  # (n_bands, n_frames)
    band_max = mel_spec.max(axis=1, keepdims=True)
    band_max = np.where(band_max < 1e-8, 1.0, band_max)
    mel_spec /= band_max
    rms = librosa.feature.rms(y=y, hop_length=_HOP_LENGTH)[0].astype(np.float32)
    rms_max = rms.max()
    if rms_max > 1e-8:
        rms /= rms_max
    return AudioAnalysisData(
        fps=float(sr) / _HOP_LENGTH,
        n_bands=n_bands,
        amplitude=rms,
        spectrum=mel_spec.T,
        raw_y=y.astype(np.float32),
        sr=sr,
    )


class AnalyzerWorker(QThread):
    """Background thread that analyzes an audio file and emits the result."""

    finished = Signal(object)  # AudioAnalysisData
    error    = Signal(str)

    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self._path = path

    def run(self) -> None:
        try:
            data = analyze_audio(self._path)
            self.finished.emit(data)
        except Exception as exc:  # noqa: BLE001
            self.error.emit(str(exc))
