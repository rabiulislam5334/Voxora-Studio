"""Reusable, deterministic object-motion presets for resolved single visuals.

The presets extend the existing renderer-neutral SceneMotion contract. They
are applied only after Auto Produce resolves a single visual asset; layered
2.5D groups keep their dedicated per-layer parallax tracks.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Mapping

from app.universal.motion import MotionKeyframe, MotionTrack, SceneMotion


class ObjectMotionPresetError(ValueError):
    """Raised when an object motion preset cannot be applied safely."""


@dataclass(frozen=True)
class _ObjectPreset:
    start_opacity: float
    middle_opacity: float
    end_opacity: float
    start_width_scale: float
    middle_width_scale: float
    end_width_scale: float
    start_x_offset: float
    middle_x_offset: float
    end_x_offset: float
    start_rotation: float
    middle_rotation: float
    end_rotation: float
    rationale: str


# The Film builder's single-image Print is 2500/3200 of its world canvas.
# Keep this adapter explicit; a future renderer can supply its own geometry.
_BASE_WIDTH_FRACTION = 2500.0 / 3200.0
_PRESETS: Mapping[str, _ObjectPreset] = {
    "gentle_reveal": _ObjectPreset(
        0.0, 0.88, 1.0, 0.96, 0.985, 1.0,
        0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
        "fade in with a restrained scale settle",
    ),
    "focus_push": _ObjectPreset(
        0.86, 0.96, 1.0, 0.96, 1.02, 1.04,
        0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
        "focal push with a short settle",
    ),
    "horizontal_drift": _ObjectPreset(
        0.92, 1.0, 1.0, 1.0, 1.0, 1.0,
        0.028, 0.0, -0.028, 0.0, 0.0, 0.0,
        "slow horizontal object drift",
    ),
    "document_reveal": _ObjectPreset(
        0.0, 0.92, 1.0, 0.985, 1.0, 1.0,
        0.0, 0.0, 0.0, -0.8, 0.0, 0.0,
        "document reveal with a subtle straighten",
    ),
    "gentle_float": _ObjectPreset(
        0.90, 0.98, 1.0, 1.0, 1.012, 1.008,
        -0.008, 0.006, 0.0, -0.35, 0.35, 0.0,
        "subtle illustrative float and settle",
    ),
}

_INTENT_PRESET = {
    "question_reveal": "focus_push",
    "map": "horizontal_drift",
    "diagram": "focus_push",
    "evidence": "document_reveal",
    "timeline": "horizontal_drift",
    "character_action": "gentle_reveal",
    "environment": "gentle_float",
    "illustrative": "gentle_reveal",
}


def object_motion_preset_for_intent(intent: str) -> str:
    """Return the conservative single-visual preset for a Director intent."""
    if not isinstance(intent, str) or not intent.strip():
        raise ObjectMotionPresetError("Director intent must be a non-empty string")
    try:
        return _INTENT_PRESET[intent]
    except KeyError:
        raise ObjectMotionPresetError(f"unsupported Director intent: {intent!r}") from None


def build_object_motion_preset(
    scene_motion: SceneMotion,
    *,
    preset: str,
    target_id: str = "visual",
) -> SceneMotion:
    """Append a reusable object animation to an existing Director camera move.

    All positions are normalized to the Film builder's single-visual adapter.
    Camera tracks, provenance and unknown SceneMotion metadata are preserved.
    """
    if not isinstance(scene_motion, SceneMotion):
        raise ObjectMotionPresetError("scene_motion must be a validated SceneMotion")
    if not isinstance(preset, str) or preset not in _PRESETS:
        raise ObjectMotionPresetError(f"unsupported object motion preset: {preset!r}")
    if not isinstance(target_id, str) or not target_id.strip() or len(target_id) > 128:
        raise ObjectMotionPresetError("target_id must be a non-empty identifier no longer than 128 characters")
    if scene_motion.duration_frames < 2:
        raise ObjectMotionPresetError("object motion requires at least two frames")
    if any(track.target_type == "element" and track.target_id == target_id
           for track in scene_motion.tracks):
        raise ObjectMotionPresetError(f"scene motion already contains element tracks for {target_id!r}")

    spec = _PRESETS[preset]
    last = scene_motion.duration_frames - 1
    middle = max(1, min(last - 1, int(round(last * 0.58))))
    frames = (0, middle, last) if last > 1 else (0, last)

    def values(start: float, mid: float, end: float) -> tuple[float, ...]:
        return (start, mid, end) if len(frames) == 3 else (start, end)

    def track(prop: str, raw: tuple[float, ...]) -> MotionTrack:
        digest = hashlib.sha256(
            f"{scene_motion.scene_id}:{target_id}:{preset}:{prop}".encode("utf-8")
        ).hexdigest()[:12]
        return MotionTrack(
            track_id=f"object:{digest}:{prop}",
            target_type="element",
            target_id=target_id,
            property_name=prop,
            keyframes=tuple(
                MotionKeyframe(frame, value, "ease_in_out")
                for frame, value in zip(frames, raw)
            ),
        )

    width_values = tuple(
        _BASE_WIDTH_FRACTION * scale
        for scale in values(
            spec.start_width_scale, spec.middle_width_scale, spec.end_width_scale,
        )
    )
    opacity_values = values(
        spec.start_opacity, spec.middle_opacity, spec.end_opacity,
    )
    x_values = tuple((1.0 - width) / 2.0 + offset for width, offset in zip(
        width_values,
        values(spec.start_x_offset, spec.middle_x_offset, spec.end_x_offset),
    ))
    rotation_values = values(
        spec.start_rotation, spec.middle_rotation, spec.end_rotation,
    )
    added = (
        track("width", width_values),
        track("x", x_values),
        track("opacity", opacity_values),
        track("rotation_degrees", rotation_values),
    )
    metadata = dict(scene_motion.extra)
    metadata["object_motion_preset"] = preset
    metadata["object_motion_target"] = target_id
    metadata["object_motion_rationale"] = spec.rationale
    return SceneMotion(
        scene_id=scene_motion.scene_id,
        duration_frames=scene_motion.duration_frames,
        tracks=(*scene_motion.tracks, *added),
        motion_version=scene_motion.motion_version,
        extra=metadata,
    )


__all__ = [
    "ObjectMotionPresetError",
    "build_object_motion_preset",
    "object_motion_preset_for_intent",
]
