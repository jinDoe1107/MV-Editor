from __future__ import annotations

import re

from mv_editor.model.lyrics import LyricLine

# ── LRC ──────────────────────────────────────────────────────────────
# Matches [mm:ss.xx], [mm:ss.xxx], [mm:ss]
_LRC_TS = re.compile(r'\[(\d{1,2}):(\d{2})(?:\.(\d{2,3}))?\]')
# Metadata tags like [ar:...], [ti:...] — skip if no timestamp also present
_LRC_META = re.compile(r'^\[([a-zA-Z]{2,}):')


def _lrc_ts_to_ms(m: re.Match) -> int:
    mm, ss = int(m.group(1)), int(m.group(2))
    frac = m.group(3) or "0"
    ms = int(frac) * (10 if len(frac) == 2 else 1)
    return mm * 60_000 + ss * 1_000 + ms


def parse_lrc(text: str) -> list[LyricLine]:
    """Parse LRC-format lyrics.  Supports multi-timestamp lines."""
    raw_lines: list[tuple[int, str]] = []   # (start_ms, text)

    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        # Skip metadata-only tags
        if _LRC_META.match(line) and not _LRC_TS.search(line):
            continue
        timestamps = [_lrc_ts_to_ms(m) for m in _LRC_TS.finditer(line)]
        if not timestamps:
            continue
        lyric_text = _LRC_TS.sub("", line).strip()
        for ts in timestamps:
            raw_lines.append((ts, lyric_text))

    raw_lines.sort(key=lambda x: x[0])
    lines = [LyricLine(start_ms=ts, end_ms=-1, text=txt) for ts, txt in raw_lines]
    _fill_end_times(lines)
    return lines


# ── SRT ──────────────────────────────────────────────────────────────
_SRT_TS = re.compile(
    r'(\d{2}):(\d{2}):(\d{2}),(\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2}),(\d{3})'
)
_HTML_TAG = re.compile(r'<[^>]+>')


def _srt_to_ms(h: int, m: int, s: int, ms: int) -> int:
    return h * 3_600_000 + m * 60_000 + s * 1_000 + ms


def parse_srt(text: str) -> list[LyricLine]:
    """Parse SRT-format subtitles."""
    lines: list[LyricLine] = []
    for block in re.split(r'\n\s*\n', text.strip()):
        block_lines = block.strip().splitlines()
        if len(block_lines) < 3:
            continue
        m = _SRT_TS.search(block_lines[1])
        if not m:
            continue
        start_ms = _srt_to_ms(int(m.group(1)), int(m.group(2)),
                               int(m.group(3)), int(m.group(4)))
        end_ms   = _srt_to_ms(int(m.group(5)), int(m.group(6)),
                               int(m.group(7)), int(m.group(8)))
        lyric_text = " ".join(
            _HTML_TAG.sub("", l).strip() for l in block_lines[2:]
        ).strip()
        if lyric_text:
            lines.append(LyricLine(start_ms=start_ms, end_ms=end_ms, text=lyric_text))
    return sorted(lines, key=lambda l: l.start_ms)


# ── Manual / plain text ───────────────────────────────────────────────
# Accepts [mm:ss] or [mm:ss.xx] prefix, or no prefix at all
_MANUAL_TS = re.compile(r'^\[(\d{1,2}):(\d{2})(?:\.(\d{2,3}))?\]\s*')


def parse_text(text: str) -> list[LyricLine]:
    """Parse manually entered lyrics.

    Each non-empty line becomes one LyricLine.
    Lines may optionally start with a [mm:ss] or [mm:ss.xx] timestamp;
    lines without a timestamp get start_ms = -1.
    """
    lines: list[LyricLine] = []
    for raw in text.splitlines():
        raw = raw.strip()
        if not raw:
            continue
        m = _MANUAL_TS.match(raw)
        if m:
            mm, ss = int(m.group(1)), int(m.group(2))
            frac = m.group(3) or "0"
            ms = int(frac) * (10 if len(frac) == 2 else 1)
            start_ms = mm * 60_000 + ss * 1_000 + ms
            lyric_text = raw[m.end():]
        else:
            start_ms = -1
            lyric_text = raw
        if lyric_text:
            lines.append(LyricLine(start_ms=start_ms, end_ms=-1, text=lyric_text))

    timed = [l for l in lines if l.timed]
    timed.sort(key=lambda l: l.start_ms)
    _fill_end_times(timed)
    return lines


# ── Shared helpers ────────────────────────────────────────────────────

def _fill_end_times(lines: list[LyricLine]) -> None:
    """Set end_ms of each line to the start of the next (in-place)."""
    for i in range(len(lines) - 1):
        if lines[i].end_ms < 0:
            lines[i].end_ms = lines[i + 1].start_ms


def lines_to_lrc(lines: list[LyricLine]) -> str:
    """Serialise LyricLine list back to LRC text (for re-editing)."""
    parts = []
    for line in lines:
        if line.timed:
            mm = line.start_ms // 60_000
            ss = (line.start_ms % 60_000) // 1_000
            cs = (line.start_ms % 1_000) // 10
            parts.append(f"[{mm:02d}:{ss:02d}.{cs:02d}] {line.text}")
        else:
            parts.append(line.text)
    return "\n".join(parts)
