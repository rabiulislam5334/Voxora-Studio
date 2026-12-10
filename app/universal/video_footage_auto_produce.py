"""Composite real video clips into an Auto Produce base video at exact shot spans.

The Film (Skia) render stays the base; FFmpeg replaces only the frames of shots whose
Director visual resolved to a licensed clip. Clip audio is dropped (supplied narration
remains the timing master), clips are cover-scaled and cropped to the output size, and
they are trimmed to the shot's frame count - never looped, slowed or frozen.
"""
from __future__ import annotations

import math
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional, Sequence


MIN_VIDEO_FOOTAGE_SECONDS = 2.0


class VideoFootageError(RuntimeError):
    """Raised when a video clip cannot be composited into the film."""


@dataclass(frozen=True)
class VideoFootageClip:
    director_shot_id: str
    path: str


def director_shot_spans(director_shots, doc) -> dict[str, tuple[float, float]]:
    """Return each Director shot's film span using the Film builder's own line rule.

    A line spans from its start (0 for the first line) to the later of its end and the
    next line's start (or the narration duration for the last line).
    """
    ordered = tuple(doc.lines.items())  # same order the Film builder iterates
    position = {line_id: index for index, (line_id, _) in enumerate(ordered)}
    spans: dict[str, tuple[float, float]] = {}
    last_position: dict[str, int] = {}
    for shot in director_shots:
        shot_id = getattr(shot, "director_shot_id", None)
        if not shot_id:
            continue
        index = position.get(shot.line_id)
        if index is None:
            raise VideoFootageError(f"Director shot {shot_id} references an unknown narration line")
        line = ordered[index][1]
        next_start = ordered[index + 1][1].start_seconds if index + 1 < len(ordered) else doc.duration
        start = 0.0 if index == 0 else line.start_seconds
        end = max(line.end_seconds, next_start)
        if shot_id in spans:
            if index != last_position[shot_id] + 1:
                raise VideoFootageError(f"Director shot {shot_id} does not cover contiguous narration lines")
            start = spans[shot_id][0]
        spans[shot_id] = (start, end)
        last_position[shot_id] = index
    return spans


def frame_span(span: tuple[float, float], fps: int, total_frames: int) -> tuple[int, int]:
    start = max(0, round(span[0] * fps))
    end = min(total_frames, round(span[1] * fps))
    return start, end


def composite_video_footage(
    base_video: os.PathLike[str] | str,
    clips: Sequence[VideoFootageClip],
    *,
    spans: Mapping[str, tuple[float, float]],
    workspace: os.PathLike[str] | str,
    ffmpeg,
    fps: int,
    width: int,
    height: int,
    total_frames: int,
    cancel=None,
    on_progress=None,
) -> Path:
    """Replace the frames of each clip's shot span with that clip; return the new silent MP4."""
    if not isinstance(clips, (tuple, list)) or not clips:
        raise VideoFootageError("at least one video clip is required")
    if isinstance(fps, bool) or not isinstance(fps, int) or not 1 <= fps <= 60:
        raise VideoFootageError("fps must be an integer from 1 to 60")
    for name, value in (("width", width), ("height", height), ("total_frames", total_frames)):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise VideoFootageError(f"{name} must be a positive integer")
    base = Path(base_video).expanduser().resolve(strict=True)
    root = Path(workspace).expanduser()
    if root.is_symlink():
        raise VideoFootageError("footage workspace must not be a symbolic link")
    root.mkdir(parents=True, exist_ok=True)
    target = root / "video-footage.mp4"
    if target.exists() or target.is_symlink():
        raise VideoFootageError("video footage output already exists")

    seen, inputs, filters, occupied = set(), [], [], []
    current = "0:v"
    for index, clip in enumerate(clips):
        if not isinstance(clip, VideoFootageClip):
            raise VideoFootageError("clips must contain VideoFootageClip values")
        if clip.director_shot_id in seen:
            raise VideoFootageError("video clip shot IDs must be unique")
        seen.add(clip.director_shot_id)
        span = spans.get(clip.director_shot_id)
        if span is None:
            raise VideoFootageError(f"no measured span exists for Director shot {clip.director_shot_id}")
        start_frame, end_frame = frame_span(span, fps, total_frames)
        count = end_frame - start_frame
        if count < 1:
            raise VideoFootageError(f"Director shot {clip.director_shot_id} has no frames to replace")
        if any(start_frame < b and a < end_frame for a, b in occupied):
            raise VideoFootageError("video clip shot spans must not overlap")
        occupied.append((start_frame, end_frame))
        path = Path(clip.path)
        if path.is_symlink() or not path.is_file():
            raise VideoFootageError("video clip must be a regular local file")
        if callable(getattr(ffmpeg, "probe_structured", None)):
            media = ffmpeg.probe_structured(path, cancel=cancel)
            video = next((s for s in media.streams if s.codec_type == "video"), None)
            length = None if video is None else (
                video.duration_s if video.duration_s is not None else media.format_duration_s
            )
            required_length = min(count / fps, MIN_VIDEO_FOOTAGE_SECONDS)
            if length is None or length + 1.0 / fps < required_length:
                raise VideoFootageError(
                    f"video clip for {clip.director_shot_id} is shorter than the "
                    f"{required_length:.2f}s minimum useful footage span"
                )
        inputs.extend(["-i", str(path)])
        start_s, end_s = start_frame / fps, end_frame / fps
        half = 0.5 / fps
        filters.append(
            f"[{index + 1}:v]fps={fps},scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},setsar=1,format=yuv420p,trim=end_frame={count},"
            f"setpts=PTS-STARTPTS+{start_s:.9f}/TB[clip{index}]"
        )
        filters.append(
            f"[{current}][clip{index}]overlay=0:0:eof_action=pass:format=auto:"
            f"enable='between(t,{start_s - half:.9f},{end_s - half:.9f})'[v{index}]"
        )
        current = f"v{index}"

    fd, name = tempfile.mkstemp(prefix=".voxora-footage-", suffix=".mp4", dir=str(root))
    os.close(fd)
    temporary = Path(name)
    temporary.unlink()
    args = [
        str(ffmpeg.require()), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-i", str(base), *inputs, "-filter_complex", ";".join(filters),
        "-map", f"[{current}]", "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "18",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(temporary),
    ]
    try:
        if cancel is not None:
            cancel.raise_if_cancelled()
        if on_progress:
            on_progress(0.05, "Compositing licensed video footage")
        ffmpeg.run_args(args, cancel=cancel, timeout=max(900.0, total_frames / fps * 20))
        if not temporary.is_file() or temporary.stat().st_size <= 0:
            raise VideoFootageError("FFmpeg did not create the footage-composited video")
        if callable(getattr(ffmpeg, "probe_structured", None)):
            media = ffmpeg.probe_structured(temporary, cancel=cancel)
            video = next((s for s in media.streams if s.codec_type == "video"), None)
            if video is None or video.codec_name != "h264" or video.width != width or video.height != height:
                raise VideoFootageError("footage-composited video failed H.264/dimension validation")
            if video.duration_s is not None and abs(video.duration_s - total_frames / fps) > 2.0 / fps + 0.04:
                raise VideoFootageError("footage-composited video duration does not match the film")
        os.replace(temporary, target)
        if on_progress:
            on_progress(1.0, "Video footage composited")
        return target
    finally:
        temporary.unlink(missing_ok=True)


__all__ = [
    "VideoFootageClip", "VideoFootageError", "composite_video_footage",
    "director_shot_spans", "frame_span",
]
