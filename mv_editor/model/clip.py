from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field


@dataclass
class ClipItem:
    path: str
    timeline_ms: int        # start position on the audio timeline
    duration_ms: int        # how long this clip occupies on the timeline
    source_in_ms: int = 0
    source_duration_ms: int = 0
    effects: list[str] = field(default_factory=list)
    pos_x: float = 0.0      # canvas center-x in output pixels; 0 = horizontal center, right = positive
    pos_y: float = 0.0      # canvas center-y in output pixels; 0 = vertical center, up = positive
    scale_x: float = 1.0    # horizontal display scale (1.0 = canvas-fit width)
    scale_y: float = 1.0    # vertical display scale
    speed: float = 1.0      # playback speed (video only; 1.0 = normal)
    rotation: float = 0.0   # rotation in degrees
    opacity: float = 1.0    # opacity [0.0, 1.0]; 1.0 = fully opaque
    effect_params: dict = field(default_factory=dict)       # {effect_id: {param_key: value}}
    effect_keyframes: dict = field(default_factory=dict)  # {effect_id: {param_key: [(t, value), ...]}}
    clip_keyframes: dict = field(default_factory=dict)    # {prop_key: [(t, value), ...]}
    track: int = 0                               # track index (0 = bottom/V1)
    muted: bool = False                          # True = not rendered in preview
    # text-clip fields (clip_type == "text")
    clip_type: str = "media"
    text_content: str = ""
    font_family: str = "Helvetica Neue"
    font_size: float = 64.0
    text_color: tuple[int, int, int, int] = (255, 255, 255, 255)  # RGBA
    text_bg_color: tuple[int, int, int, int] = (0, 0, 0, 0)       # RGBA transparent
    text_bold: bool = False
    text_italic: bool = False
    text_underline: bool = False
    # text/bg gradient fields
    text_gradient: str = "none"
    text_color2: tuple[int, int, int, int] = (255, 255, 255, 255)
    text_color3: tuple[int, int, int, int] = (255, 255, 255, 255)
    text_color_count: int = 2
    text_color1_pos: float = 0.0
    text_color2_pos: float = 1.0
    text_color3_pos: float = 1.0
    text_bg_gradient: str = "none"
    text_bg_color2: tuple[int, int, int, int] = (0, 0, 0, 255)
    text_bg_color3: tuple[int, int, int, int] = (0, 0, 0, 255)
    text_bg_color_count: int = 2
    text_bg_color1_pos: float = 0.0
    text_bg_color2_pos: float = 1.0
    text_bg_color3_pos: float = 1.0
    text_diagonal_angle: float = 45.0
    text_bg_diagonal_angle: float = 45.0
    # border (境界線) fields — applies to all clip types
    border_enabled: bool = False
    border_width: float = 4.0
    border_color: tuple[int, int, int, int] = (255, 255, 255, 255)
    border_gradient: str = "none"
    border_color2: tuple[int, int, int, int] = (255, 255, 255, 255)
    border_color3: tuple[int, int, int, int] = (255, 255, 255, 255)
    border_color_count: int = 2
    border_color1_pos: float = 0.0
    border_color2_pos: float = 1.0
    border_color3_pos: float = 1.0
    border_diagonal_angle: float = 45.0
    # second border layer (activated via + button in properties panel)
    border2_active: bool = False
    border2_enabled: bool = False
    border2_width: float = 4.0
    border2_color: tuple[int, int, int, int] = (255, 255, 255, 255)
    border2_gradient: str = "none"
    border2_color2: tuple[int, int, int, int] = (255, 255, 255, 255)
    border2_color3: tuple[int, int, int, int] = (255, 255, 255, 255)
    border2_color_count: int = 2
    border2_color1_pos: float = 0.0
    border2_color2_pos: float = 1.0
    border2_color3_pos: float = 1.0
    border2_diagonal_angle: float = 45.0

    @property
    def end_ms(self) -> int:
        return self.timeline_ms + self.duration_ms

    @property
    def max_duration_ms(self) -> int:
        """Maximum playable duration from the current in-point."""
        if self.source_duration_ms <= 0:
            return self.duration_ms
        return self.source_duration_ms - self.source_in_ms


def get_media_duration_ms(path: str) -> int:
    """Return the duration of a media file in milliseconds via ffprobe."""
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json",
             "-show_format", path],
            capture_output=True, text=True, timeout=5,
        )
        data = json.loads(result.stdout)
        dur = float(data["format"]["duration"])
        return int(dur * 1000)
    except Exception:
        return 5_000  # fallback
