from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QThread, Signal
import math

from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QTransform

from mv_editor.model.clip import ClipItem
from mv_editor.video.effects import interpolate_keyframes

_EXT_IMAGE = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"}
_FMT = QImage.Format.Format_ARGB32_Premultiplied


def _make_text_gradient(
    w: int, h: int, direction: str,
    c1: tuple, c2: tuple, c3: tuple,
    count: int, p1: float, p2: float, p3: float,
    angle: float = 45.0,
):
    if direction == "diagonal":
        theta = math.radians(angle)
        cx, cy = w / 2, h / 2
        cos_t, sin_t = math.cos(theta), math.sin(theta)
        length = abs(w * cos_t) + abs(h * sin_t)
        x1, y1 = cx - cos_t * length / 2, cy - sin_t * length / 2
        x2, y2 = cx + cos_t * length / 2, cy + sin_t * length / 2
        g = QLinearGradient(x1, y1, x2, y2)
    elif direction == "horizontal":
        g = QLinearGradient(0, 0, w, 0)
    else:  # vertical
        g = QLinearGradient(0, 0, 0, h)
    g.setColorAt(p1, QColor(*c1))
    g.setColorAt(p2, QColor(*c2))
    if count >= 3:
        g.setColorAt(p3, QColor(*c3))
    return g


class ExportWorker(QThread):
    progress = Signal(int)    # 0–100
    finished = Signal(str)    # output path
    error    = Signal(str)

    def __init__(
        self,
        audio_path: str,
        clips: list[ClipItem],
        output_path: str,
        width: int = 1920,
        height: int = 1080,
        fps: int = 30,
        audio_duration_ms: int = 0,
        audio_analysis=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._audio_path        = audio_path
        self._clips             = [c for c in clips if not c.muted]
        self._output_path       = output_path
        self._width             = width
        self._height            = height
        self._fps               = fps
        self._audio_duration_ms = audio_duration_ms
        self._audio_analysis    = audio_analysis
        self._cancelled         = False
        self._tmp_dir: str | None = None

    def cancel(self) -> None:
        self._cancelled = True

    # ── Thread entry ──────────────────────────────────────────────────

    def run(self) -> None:
        try:
            self._tmp_dir = tempfile.mkdtemp(prefix="mv_export_")
            self._run_export()
        except Exception:
            import traceback
            self.error.emit(traceback.format_exc())
        finally:
            if self._tmp_dir and os.path.exists(self._tmp_dir):
                shutil.rmtree(self._tmp_dir, ignore_errors=True)

    # ── Main export pipeline ──────────────────────────────────────────

    def _run_export(self) -> None:
        self.progress.emit(2)
        video_frame_dirs = self._preextract_video_frames()
        if self._cancelled:
            return

        total_ms = self._audio_duration_ms
        if total_ms <= 0:
            total_ms = max((c.end_ms for c in self._clips), default=0) + 1000
        total_frames = max(1, int(total_ms / 1000.0 * self._fps))

        cmd = [
            "ffmpeg", "-y",
            "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{self._width}x{self._height}",
            "-r", str(self._fps),
            "-i", "pipe:0",
            "-i", self._audio_path,
            "-c:v", "libx264", "-preset", "medium", "-crf", "18",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k",
            "-shortest",
            "-movflags", "+faststart",
            self._output_path,
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

        frame_step_ms = 1000.0 / self._fps
        try:
            for fi in range(total_frames):
                if self._cancelled:
                    proc.stdin.close()
                    proc.wait()
                    return
                t_ms = int(fi * frame_step_ms)
                img  = self._render_frame(t_ms, video_frame_dirs)
                rgb  = img.convertToFormat(QImage.Format.Format_RGB888)
                stride = rgb.bytesPerLine()
                ptr    = rgb.constBits()
                if stride == self._width * 3:
                    data = np.frombuffer(ptr, dtype=np.uint8).tobytes()
                else:
                    raw  = np.frombuffer(ptr, dtype=np.uint8,
                                         count=self._height * stride).reshape(self._height, stride)
                    data = raw[:, : self._width * 3].tobytes()
                proc.stdin.write(data)
                if fi % 15 == 0:
                    self.progress.emit(5 + int(fi / total_frames * 90))
        except (BrokenPipeError, OSError):
            pass
        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass

        ret = proc.wait()
        if ret != 0 and not self._cancelled:
            err = proc.stderr.read().decode(errors="replace")
            self.error.emit(f"ffmpegエラー (code {ret}):\n{err[-600:]}")
            return

        if not self._cancelled:
            self.progress.emit(100)
            self.finished.emit(self._output_path)

    # ── Video pre-extraction ─────────────────────────────────────────

    def _preextract_video_frames(self) -> dict[str, tuple[str, int]]:
        """Decode needed frames for each video clip to JPEG files.

        Returns: {video_path: (frame_dir, extraction_start_ms)}
        """
        # Determine the source range needed per video file
        video_ranges: dict[str, tuple[int, int]] = {}
        for c in self._clips:
            if c.clip_type != "media" or Path(c.path).suffix.lower() in _EXT_IMAGE:
                continue
            spd      = max(0.1, c.speed)
            src_start = c.source_in_ms
            src_end   = c.source_in_ms + int(c.duration_ms * spd) + 2000
            if c.path in video_ranges:
                s, e = video_ranges[c.path]
                video_ranges[c.path] = (min(s, src_start), max(e, src_end))
            else:
                video_ranges[c.path] = (src_start, src_end)

        result: dict[str, tuple[str, int]] = {}
        for i, (vpath, (start_ms, end_ms)) in enumerate(video_ranges.items()):
            if self._cancelled:
                break
            frame_dir = os.path.join(self._tmp_dir, f"vid_{i}")
            os.makedirs(frame_dir, exist_ok=True)
            cmd = [
                "ffmpeg", "-y",
                "-ss", f"{start_ms / 1000.0:.3f}",
                "-i", vpath,
                "-t",  f"{(end_ms - start_ms) / 1000.0:.3f}",
                "-r", str(self._fps),
                "-start_number", "0",
                "-q:v", "3",
                os.path.join(frame_dir, "%06d.jpg"),
            ]
            subprocess.run(cmd, capture_output=True, timeout=600)
            result[vpath] = (frame_dir, start_ms)
        return result

    # ── Frame rendering ───────────────────────────────────────────────

    def _render_frame(self, t_ms: int, video_frame_dirs: dict) -> QImage:
        img = QImage(self._width, self._height, _FMT)
        img.fill(QColor(0, 0, 0))

        active = sorted(
            [c for c in self._clips if c.timeline_ms <= t_ms < c.end_ms],
            key=lambda c: c.track,
        )

        painter = QPainter(img)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        for clip in active:
            progress = (t_ms - clip.timeline_ms) / max(1, clip.duration_ms)
            clip_img = self._get_clip_image(clip, t_ms, progress, video_frame_dirs)
            if clip_img is None or clip_img.isNull():
                continue

            if clip.effects:
                clip_img = self._apply_effects(clip_img, clip, progress)

            pos_x, pos_y, sx, sy, rot, op = self._get_effective_props(clip, progress)
            pw, ph = float(clip_img.width()), float(clip_img.height())
            cx = self._width / 2.0 + pos_x
            cy = self._height / 2.0 - pos_y   # Y-up: positive = up in canvas
            tr = QTransform()
            tr.translate(cx, cy)
            tr.rotate(rot)
            tr.scale(sx, sy)
            tr.translate(-pw / 2.0, -ph / 2.0)

            painter.save()
            painter.setTransform(tr)
            painter.setOpacity(op)
            painter.drawImage(0, 0, clip_img)
            painter.restore()

        painter.end()
        return img

    # ── Clip image providers ──────────────────────────────────────────

    def _get_clip_image(self, clip: ClipItem, t_ms: int, progress: float,
                         video_frame_dirs: dict) -> QImage | None:
        if clip.clip_type == "text":
            return self._render_text_image(clip, progress)
        if clip.clip_type == "visualizer":
            return self._render_visualizer_image(clip, progress)

        ext = Path(clip.path).suffix.lower()
        if ext in _EXT_IMAGE:
            img = QImage(clip.path)
            if img.isNull():
                return None
            return img.scaled(self._width, self._height,
                              Qt.AspectRatioMode.KeepAspectRatio,
                              Qt.TransformationMode.SmoothTransformation)

        # Video clip
        entry = video_frame_dirs.get(clip.path)
        if entry is None:
            return None
        frame_dir, start_ms = entry
        spd = max(0.1, clip.speed)
        video_offset_ms = clip.source_in_ms + int((t_ms - clip.timeline_ms) * spd)
        relative_ms     = video_offset_ms - start_ms
        frame_idx       = max(0, int(relative_ms / 1000.0 * self._fps))

        frame_path = os.path.join(frame_dir, f"{frame_idx:06d}.jpg")
        if not os.path.exists(frame_path):
            # Fall back to nearest available frame
            for delta in range(1, 10):
                for d in (frame_idx - delta, frame_idx + delta):
                    p = os.path.join(frame_dir, f"{max(0, d):06d}.jpg")
                    if os.path.exists(p):
                        frame_path = p
                        break
                else:
                    continue
                break
            else:
                return None

        img = QImage(frame_path)
        if img.isNull():
            return None
        return img.scaled(self._width, self._height,
                          Qt.AspectRatioMode.KeepAspectRatio,
                          Qt.TransformationMode.SmoothTransformation)

    def _render_visualizer_image(self, clip: ClipItem, progress: float) -> QImage:
        from mv_editor.video.effects import render_visualizer_clip
        viz_params = clip.effect_params.get("visualizer", {})
        px = render_visualizer_clip(
            self._width, self._height, progress,
            viz_params,
            clip_duration_ms=clip.duration_ms,
            clip_timeline_ms=clip.timeline_ms,
            audio_data=self._audio_analysis,
        )
        return px.toImage()

    def _render_text_image(self, clip: ClipItem, progress: float) -> QImage:
        kf        = clip.clip_keyframes.get("font_size", [])
        font_size = interpolate_keyframes(kf, progress) if kf else clip.font_size
        text      = clip.text_content.strip() or "テキスト"
        font = QFont(clip.font_family)
        font.setPixelSize(max(8, int(font_size)))
        font.setBold(clip.text_bold)
        font.setItalic(clip.text_italic)
        font.setUnderline(clip.text_underline)
        tc  = clip.text_color
        bgc = clip.text_bg_color
        fm = QFontMetrics(font)
        br = fm.boundingRect(text)
        w  = max(4, br.width() + 12)
        h  = max(4, fm.height() + 8)
        img = QImage(w, h, _FMT)
        img.fill(QColor(0, 0, 0, 0))
        p = QPainter(img)

        # Background
        bg_grad = getattr(clip, "text_bg_gradient", "none")
        if bg_grad != "none":
            lg = _make_text_gradient(
                w, h, bg_grad, bgc,
                getattr(clip, "text_bg_color2", (0, 0, 0, 255)),
                getattr(clip, "text_bg_color3", (0, 0, 0, 255)),
                int(getattr(clip, "text_bg_color_count", 2)),
                float(getattr(clip, "text_bg_color1_pos", 0.0)),
                float(getattr(clip, "text_bg_color2_pos", 1.0)),
                float(getattr(clip, "text_bg_color3_pos", 1.0)),
                angle=float(getattr(clip, "text_bg_diagonal_angle", 45.0)),
            )
            p.fillRect(img.rect(), QBrush(lg))
        elif bgc[3] > 0:
            p.fillRect(img.rect(), QColor(bgc[0], bgc[1], bgc[2], bgc[3]))

        p.setFont(font)

        # Text color
        tc_grad = getattr(clip, "text_gradient", "none")
        if tc_grad == "none":
            p.setPen(QColor(tc[0], tc[1], tc[2], tc[3]))
            p.drawText(img.rect(), Qt.AlignmentFlag.AlignCenter, text)
        else:
            # Draw white text as alpha mask, fill with gradient, mask back
            tmp = QImage(w, h, _FMT)
            tmp.fill(QColor(0, 0, 0, 0))
            ptmp = QPainter(tmp)
            ptmp.setFont(font)
            ptmp.setPen(QColor(255, 255, 255, 255))
            ptmp.drawText(tmp.rect(), Qt.AlignmentFlag.AlignCenter, text)
            ptmp.end()

            grad_img = QImage(w, h, _FMT)
            grad_img.fill(QColor(0, 0, 0, 0))
            pg = QPainter(grad_img)
            lg = _make_text_gradient(
                w, h, tc_grad, tc,
                getattr(clip, "text_color2", (255, 255, 255, 255)),
                getattr(clip, "text_color3", (255, 255, 255, 255)),
                int(getattr(clip, "text_color_count", 2)),
                float(getattr(clip, "text_color1_pos", 0.0)),
                float(getattr(clip, "text_color2_pos", 1.0)),
                float(getattr(clip, "text_color3_pos", 1.0)),
                angle=float(getattr(clip, "text_diagonal_angle", 45.0)),
            )
            pg.fillRect(grad_img.rect(), QBrush(lg))
            pg.end()

            pm = QPainter(grad_img)
            pm.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            pm.drawImage(0, 0, tmp)
            pm.end()

            p.drawImage(0, 0, grad_img)

        p.end()
        return img

    # ── Effects on QImage (numpy path — thread-safe) ──────────────────

    def _apply_effects(self, img: QImage, clip: ClipItem, progress: float) -> QImage:
        """Apply clip.effects to img using the numpy-based effect pipeline."""
        from mv_editor.video.effects import apply_effects
        from PySide6.QtGui import QPixmap
        # Convert QImage → QPixmap, apply effects, convert back.
        # QPixmap usage in threads is officially unsupported but works in practice
        # on both macOS and Linux with Qt 6 when QApplication is initialized.
        px = QPixmap.fromImage(img)
        px = apply_effects(px, clip.effects, progress,
                           clip.effect_params, clip.effect_keyframes,
                           clip_duration_ms=clip.duration_ms,
                           clip_timeline_ms=clip.timeline_ms,
                           audio_data=self._audio_analysis)
        return px.toImage()

    # ── Keyframe helpers ──────────────────────────────────────────────

    def _get_effective_props(self, clip: ClipItem, progress: float):
        if not clip.clip_keyframes:
            return clip.pos_x, clip.pos_y, clip.scale_x, clip.scale_y, clip.rotation, clip.opacity
        kf = clip.clip_keyframes
        def _kf(key, default):
            lst = kf.get(key, [])
            return interpolate_keyframes(lst, progress) if lst else default
        return (
            _kf("pos_x",    clip.pos_x),
            _kf("pos_y",    clip.pos_y),
            _kf("scale_x",  clip.scale_x),
            _kf("scale_y",  clip.scale_y),
            _kf("rotation", clip.rotation),
            _kf("opacity",  clip.opacity),
        )
