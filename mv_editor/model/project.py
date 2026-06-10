from __future__ import annotations

import json
from pathlib import Path

from mv_editor.model.clip import ClipItem

_VERSION = 1


def _clip_to_dict(clip: ClipItem) -> dict:
    return {
        "path":               clip.path,
        "clip_type":          clip.clip_type,
        "timeline_ms":        clip.timeline_ms,
        "duration_ms":        clip.duration_ms,
        "source_in_ms":       clip.source_in_ms,
        "source_duration_ms": clip.source_duration_ms,
        "pos_x":              clip.pos_x,
        "pos_y":              clip.pos_y,
        "scale_x":            clip.scale_x,
        "scale_y":            clip.scale_y,
        "speed":              clip.speed,
        "rotation":           clip.rotation,
        "opacity":            clip.opacity,
        "track":              clip.track,
        "muted":              clip.muted,
        "effects":            clip.effects,
        "effect_params":      clip.effect_params,
        "effect_keyframes":   clip.effect_keyframes,
        "clip_keyframes":     clip.clip_keyframes,
        "text_content":       clip.text_content,
        "font_family":        clip.font_family,
        "font_size":          clip.font_size,
        "text_color":         list(clip.text_color),
        "text_bg_color":      list(clip.text_bg_color),
        "text_bold":          clip.text_bold,
        "text_italic":        clip.text_italic,
        "text_underline":     clip.text_underline,
        "text_gradient":      clip.text_gradient,
        "text_color2":        list(clip.text_color2),
        "text_color3":        list(clip.text_color3),
        "text_color_count":   clip.text_color_count,
        "text_color1_pos":    clip.text_color1_pos,
        "text_color2_pos":    clip.text_color2_pos,
        "text_color3_pos":    clip.text_color3_pos,
        "text_bg_gradient":   clip.text_bg_gradient,
        "text_bg_color2":     list(clip.text_bg_color2),
        "text_bg_color3":     list(clip.text_bg_color3),
        "text_bg_color_count":   clip.text_bg_color_count,
        "text_bg_color1_pos":    clip.text_bg_color1_pos,
        "text_bg_color2_pos":    clip.text_bg_color2_pos,
        "text_bg_color3_pos":    clip.text_bg_color3_pos,
        "text_diagonal_angle":   clip.text_diagonal_angle,
        "text_bg_diagonal_angle":clip.text_bg_diagonal_angle,
    }


def _clip_from_dict(d: dict) -> ClipItem:
    tc = tuple(d.get("text_color",    [255, 255, 255, 255]))
    bg = tuple(d.get("text_bg_color", [0, 0, 0, 0]))
    return ClipItem(
        path=d["path"],
        clip_type=d.get("clip_type", "media"),
        timeline_ms=d["timeline_ms"],
        duration_ms=d["duration_ms"],
        source_in_ms=d.get("source_in_ms", 0),
        source_duration_ms=d.get("source_duration_ms", 0),
        pos_x=d.get("pos_x", 0.0),
        pos_y=d.get("pos_y", 0.0),
        scale_x=d.get("scale_x", 1.0),
        scale_y=d.get("scale_y", 1.0),
        speed=d.get("speed", 1.0),
        rotation=d.get("rotation", 0.0),
        opacity=d.get("opacity", 1.0),
        track=d.get("track", 0),
        muted=d.get("muted", False),
        effects=d.get("effects", []),
        effect_params=d.get("effect_params", {}),
        effect_keyframes=d.get("effect_keyframes", {}),
        clip_keyframes=d.get("clip_keyframes", {}),
        text_content=d.get("text_content", ""),
        font_family=d.get("font_family", "Helvetica Neue"),
        font_size=d.get("font_size", 64.0),
        text_color=tc,
        text_bg_color=bg,
        text_bold=d.get("text_bold", False),
        text_italic=d.get("text_italic", False),
        text_underline=d.get("text_underline", False),
        text_gradient=d.get("text_gradient", "none"),
        text_color2=tuple(d.get("text_color2", [255, 255, 255, 255])),
        text_color3=tuple(d.get("text_color3", [255, 255, 255, 255])),
        text_color_count=d.get("text_color_count", 2),
        text_color1_pos=d.get("text_color1_pos", 0.0),
        text_color2_pos=d.get("text_color2_pos", 1.0),
        text_color3_pos=d.get("text_color3_pos", 1.0),
        text_bg_gradient=d.get("text_bg_gradient", "none"),
        text_bg_color2=tuple(d.get("text_bg_color2", [0, 0, 0, 255])),
        text_bg_color3=tuple(d.get("text_bg_color3", [0, 0, 0, 255])),
        text_bg_color_count=d.get("text_bg_color_count", 2),
        text_bg_color1_pos=d.get("text_bg_color1_pos", 0.0),
        text_bg_color2_pos=d.get("text_bg_color2_pos", 1.0),
        text_bg_color3_pos=d.get("text_bg_color3_pos", 1.0),
        text_diagonal_angle=d.get("text_diagonal_angle", 45.0),
        text_bg_diagonal_angle=d.get("text_bg_diagonal_angle", 45.0),
    )


def save_project(
    project_path: str,
    audio_path: str | None,
    output_width: int,
    output_height: int,
    assets: list[str],
    clips: list[ClipItem],
) -> None:
    data = {
        "version":       _VERSION,
        "audio_path":    audio_path or "",
        "output_width":  output_width,
        "output_height": output_height,
        "assets":        assets,
        "clips":         [_clip_to_dict(c) for c in clips],
    }
    Path(project_path).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def load_project(project_path: str) -> dict:
    """Return dict with keys: audio_path, output_width, output_height, assets, clips."""
    data = json.loads(Path(project_path).read_text(encoding="utf-8"))
    return {
        "audio_path":    data.get("audio_path", ""),
        "output_width":  data.get("output_width", 1920),
        "output_height": data.get("output_height", 1080),
        "assets":        data.get("assets", []),
        "clips":         [_clip_from_dict(d) for d in data.get("clips", [])],
    }
