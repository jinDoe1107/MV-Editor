from __future__ import annotations

from dataclasses import dataclass


@dataclass
class LyricLine:
    start_ms: int   # -1 = no timestamp
    end_ms: int     # -1 = until next line / unknown
    text: str

    @property
    def timed(self) -> bool:
        return self.start_ms >= 0

    def timestamp_str(self) -> str:
        if not self.timed:
            return "--:--"
        mm = self.start_ms // 60000
        ss = (self.start_ms % 60000) // 1000
        return f"{mm:02d}:{ss:02d}"
