"""Render verified 2D character rigs as transparent Auto Produce overlays."""
from __future__ import annotations

import math
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional, Sequence

from app.universal.character_animation import CharacterRig, build_character_action_motion
from app.universal.composition import SceneComposition
from app.universal.motion_raster_renderer import MotionRasterRenderer


class CharacterActionAutoProduceError(RuntimeError):
    """Raised when a character action cannot be rendered into the film."""


@dataclass(frozen=True)
class CharacterActionOverlay:
    """Explicit layered-art input for one Director CHARACTER_ACTION shot."""

    director_shot_id: str
    composition: SceneComposition
    rig: CharacterRig
    asset_paths: Mapping[str, os.PathLike[str] | str]

    def __post_init__(self) -> None:
        if not isinstance(self.director_shot_id, str) or not self.director_shot_id.strip():
            raise CharacterActionAutoProduceError("director_shot_id is required")
        if not isinstance(self.composition, SceneComposition):
            raise CharacterActionAutoProduceError("composition must be a SceneComposition")
        if not isinstance(self.rig, CharacterRig):
            raise CharacterActionAutoProduceError("rig must be a CharacterRig")
        if self.rig.scene_id != self.composition.scene_id:
            raise CharacterActionAutoProduceError("character rig and composition scene IDs do not match")
        if not isinstance(self.asset_paths, Mapping) or not self.asset_paths:
            raise CharacterActionAutoProduceError("asset_paths must map every rig layer to a local image")
        visible = {item.asset_id for item in self.composition.elements if item.visible}
        if set(self.asset_paths) != visible:
            raise CharacterActionAutoProduceError(
                "asset_paths must contain exactly the visible composition asset IDs"
            )


def render_character_action_overlays(
    base_video: os.PathLike[str] | str,
    actions: Sequence[CharacterActionOverlay],
    *,
    shot_intervals: Mapping[str, Sequence[tuple[float, float]]],
    workspace: os.PathLike[str] | str,
    ffmpeg,
    fps: int,
    width: int,
    height: int,
    cancel=None,
    on_progress=None,
    motion_renderer: Optional[MotionRasterRenderer] = None,
) -> Path:
    """Overlay transparent walk-cycle PNG sequences at measured narration intervals."""
    if not isinstance(actions, (tuple, list)) or not actions:
        raise CharacterActionAutoProduceError("at least one character action input is required")
    if not isinstance(shot_intervals, Mapping):
        raise CharacterActionAutoProduceError("shot_intervals must be a mapping")
    if isinstance(fps, bool) or not isinstance(fps, int) or not 1 <= fps <= 60:
        raise CharacterActionAutoProduceError("fps must be an integer from 1 to 60")
    if any(isinstance(v, bool) or not isinstance(v, int) or v <= 0 for v in (width, height)):
        raise CharacterActionAutoProduceError("output width and height must be positive integers")
    base = Path(base_video).expanduser().resolve(strict=True)
    if not base.is_file():
        raise CharacterActionAutoProduceError("base video must be a regular file")
    root = Path(workspace).expanduser()
    if root.is_symlink():
        raise CharacterActionAutoProduceError("character overlay workspace must not be a symbolic link")
    root.mkdir(parents=True, exist_ok=True)
    renderer = motion_renderer or MotionRasterRenderer()
    render_cancel = cancel
    if cancel is not None and not isinstance(cancel, bool):
        if callable(getattr(cancel, "is_set", None)) or callable(cancel):
            render_cancel = cancel
        elif hasattr(cancel, "cancelled"):
            render_cancel = lambda: bool(cancel.cancelled)
        else:
            raise CharacterActionAutoProduceError(
                "cancel must be a boolean, callable, event-like object, or CancelToken"
            )
    if not callable(getattr(renderer, "render_sequence", None)):
        raise CharacterActionAutoProduceError("motion_renderer must provide render_sequence(...)")
    if not callable(getattr(ffmpeg, "require", None)) or not callable(getattr(ffmpeg, "run_args", None)):
        raise CharacterActionAutoProduceError("ffmpeg must provide require(...) and run_args(...)")

    seen, inputs, filters = set(), [], []
    current_label = "0:v"
    interval_count = 0
    for action in actions:
        if not isinstance(action, CharacterActionOverlay):
            raise CharacterActionAutoProduceError("actions must contain CharacterActionOverlay values")
        if action.director_shot_id in seen:
            raise CharacterActionAutoProduceError("character action shot IDs must be unique")
        seen.add(action.director_shot_id)
        if (action.composition.canvas.width, action.composition.canvas.height) != (width, height):
            raise CharacterActionAutoProduceError(
                "character composition canvas must exactly match the final video dimensions"
            )
        intervals = tuple(shot_intervals.get(action.director_shot_id, ()))
        if not intervals:
            raise CharacterActionAutoProduceError(
                f"no measured narration interval was found for character shot {action.director_shot_id}"
            )
        for interval in intervals:
            if not isinstance(interval, (tuple, list)) or len(interval) != 2:
                raise CharacterActionAutoProduceError("each shot interval must be a (start, end) pair")
            start, end = interval
            if (isinstance(start, bool) or isinstance(end, bool)
                    or not isinstance(start, (int, float)) or not isinstance(end, (int, float))
                    or not math.isfinite(float(start)) or not math.isfinite(float(end))
                    or start < 0 or end <= start):
                raise CharacterActionAutoProduceError("character action interval must have finite positive duration")
            start_frame = round(float(start) * fps)
            frame_count = round((float(end) - float(start)) * fps)
            if frame_count < 9:
                raise CharacterActionAutoProduceError("character action needs at least 9 frames")
            if frame_count > 900:
                raise CharacterActionAutoProduceError("character action exceeds the 900-frame/30-second CPU limit")
            motion = build_character_action_motion(
                action.composition, action.rig, duration_frames=frame_count,
            )
            sequence_dir = root / f"character-{interval_count:03d}"
            if sequence_dir.exists() or sequence_dir.is_symlink():
                raise CharacterActionAutoProduceError("character sequence workspace already exists")
            if cancel is not None:
                cancel.raise_if_cancelled()
            def report(fraction, message):
                if on_progress:
                    on_progress(
                        (interval_count + max(0.0, min(1.0, float(fraction)))) / max(1, len(actions)),
                        message or "Rendering character action",
                    )
            rendered = renderer.render_sequence(
                action.composition, motion,
                asset_paths=action.asset_paths,
                destination_dir=sequence_dir,
                on_progress=report if on_progress else None,
                cancel=render_cancel,
            )
            if rendered.frame_count != frame_count or len(rendered.frame_paths) != frame_count:
                raise CharacterActionAutoProduceError("motion renderer returned an incomplete frame sequence")
            input_index = len(inputs) // 5 + 1
            inputs.extend([
                "-framerate", str(fps), "-start_number", "0",
                "-i", str(sequence_dir / "frame_%06d.png"),
            ])
            shifted, output = f"char{interval_count}", f"v{interval_count}"
            filters.append(f"[{input_index}:v]setpts=PTS+{start_frame / fps:.9f}/TB[{shifted}]")
            filters.append(
                f"[{current_label}][{shifted}]overlay=0:0:format=auto:eof_action=pass:shortest=0[{output}]"
            )
            current_label = output
            interval_count += 1

    if interval_count == 0:
        raise CharacterActionAutoProduceError("no character action intervals were rendered")
    target = root / "character-overlay.mp4"
    if target.exists() or target.is_symlink():
        raise CharacterActionAutoProduceError("character overlay output already exists")
    fd, name = tempfile.mkstemp(prefix=".voxora-character-overlay-", suffix=".mp4", dir=str(root))
    os.close(fd)
    temporary = Path(name)
    temporary.unlink()
    args = [
        str(ffmpeg.require()), "-hide_banner", "-loglevel", "error", "-nostdin",
        "-y", "-i", str(base), *inputs,
        "-filter_complex", ";".join(filters),
        "-map", f"[{current_label}]", "-an",
        "-c:v", "libx264", "-preset", "fast", "-crf", "18",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(temporary),
    ]
    try:
        if cancel is not None:
            cancel.raise_if_cancelled()
        ffmpeg.run_args(args, cancel=cancel, timeout=900.0)
        if not temporary.is_file() or temporary.stat().st_size <= 0:
            raise CharacterActionAutoProduceError("FFmpeg did not create the character-composited video")
        if callable(getattr(ffmpeg, "probe_structured", None)):
            media = ffmpeg.probe_structured(temporary, cancel=cancel)
            video = next((item for item in media.streams if item.codec_type == "video"), None)
            if (video is None or video.codec_name != "h264"
                    or video.width != width or video.height != height):
                raise CharacterActionAutoProduceError("character-composited video failed H.264/dimension validation")
        os.replace(temporary, target)
        if on_progress:
            on_progress(1.0, "Character action overlays composited")
        return target
    finally:
        temporary.unlink(missing_ok=True)


__all__ = ["CharacterActionAutoProduceError", "CharacterActionOverlay", "render_character_action_overlays"]
