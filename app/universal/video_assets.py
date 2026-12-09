"""Validation of local video clips for the shared visual asset library.

A clip is accepted only after FFprobe reports a decodable video stream with
bounded duration, dimensions, frame rate and size, and FFmpeg decodes a frame.
Nothing here performs network access, rendering or rights clearance.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

VIDEO_EXTENSIONS = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".ogv": "video/ogg",
    ".mkv": "video/x-matroska",
}
_FORMAT_FAMILIES = {
    ".mp4": "mov", ".mov": "mov", ".webm": "matroska", ".ogv": "ogg", ".mkv": "matroska",
}


class VideoClipError(ValueError):
    """Raised when a clip is unsafe, unsupported, undecodable or out of bounds."""


@dataclass(frozen=True)
class VideoClipLimits:
    max_bytes: int = 500 * 1024 * 1024
    min_duration_s: float = 1.0
    max_duration_s: float = 600.0
    min_width: int = 320
    max_width: int = 3840
    max_height: int = 2160
    max_fps: float = 120.0


@dataclass(frozen=True)
class VideoClipInfo:
    media_type: str
    width: int
    height: int
    duration_s: float
    fps: float
    video_codec: str
    has_audio: bool


def _fps(value: Optional[str]) -> Optional[float]:
    if not value or value in {"0/0", "N/A"}:
        return None
    try:
        if "/" in value:
            numerator, denominator = value.split("/", 1)
            result = float(numerator) / float(denominator)
        else:
            result = float(value)
    except (ValueError, ZeroDivisionError):
        return None
    return result if math.isfinite(result) and result > 0 else None


def make_video_validator(
    ffmpeg, *, limits: Optional[VideoClipLimits] = None, cancel=None,
) -> Callable[[Path, str], VideoClipInfo]:
    """Return a validator(path, suffix) bound to an FFmpegTool-like object."""
    limits = limits or VideoClipLimits()

    def validate(path: Path, suffix: str) -> VideoClipInfo:
        suffix = suffix.lower()
        if suffix not in VIDEO_EXTENSIONS:
            raise VideoClipError("unsupported video extension (mp4, mov, webm, mkv)")
        path = Path(path)
        size = path.stat().st_size
        if size <= 0:
            raise VideoClipError("video file is empty")
        if size > limits.max_bytes:
            raise VideoClipError("video exceeds the configured maximum file size")
        try:
            media = ffmpeg.probe_structured(path, cancel=cancel)
        except Exception as exc:  # FFprobe/MediaError wording is not stable
            raise VideoClipError(f"video could not be inspected: {exc}") from exc
        if _FORMAT_FAMILIES[suffix] not in (media.format_name or ""):
            raise VideoClipError("video container does not match its file extension")
        video = next((s for s in media.streams if s.codec_type == "video"), None)
        if video is None or not video.codec_name:
            raise VideoClipError("file has no video stream")
        width, height = video.width, video.height
        if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
            raise VideoClipError("video dimensions are missing or invalid")
        if width < limits.min_width or width > limits.max_width or height > limits.max_height:
            raise VideoClipError("video dimensions are outside the supported range")
        duration = video.duration_s if video.duration_s is not None else media.format_duration_s
        if duration is None or not math.isfinite(duration) or not (
            limits.min_duration_s <= duration <= limits.max_duration_s
        ):
            raise VideoClipError("video duration is missing or outside the supported range")
        fps = _fps(video.avg_frame_rate) or _fps(video.real_frame_rate)
        if fps is None or fps > limits.max_fps:
            raise VideoClipError("video frame rate is missing or outside the supported range")
        try:
            ffmpeg.run_args([
                str(ffmpeg.require()), "-hide_banner", "-loglevel", "error", "-nostdin",
                "-i", str(path), "-map", "0:v:0", "-frames:v", "1", "-f", "null", "-",
            ], cancel=cancel, timeout=120.0)
        except Exception as exc:
            raise VideoClipError(f"video could not be decoded: {exc}") from exc
        return VideoClipInfo(
            media_type=VIDEO_EXTENSIONS[suffix], width=width, height=height,
            duration_s=float(duration), fps=float(fps), video_codec=video.codec_name,
            has_audio=any(s.codec_type == "audio" for s in media.streams),
        )

    return validate


__all__ = [
    "VIDEO_EXTENSIONS", "VideoClipError", "VideoClipInfo", "VideoClipLimits",
    "make_video_validator",
]
