"""Deterministic per-shot camera direction for the existing motion renderer.

This adapter converts reviewed Production Director shot intent into bounded,
renderer-independent SceneMotion tracks. It does not fabricate scene geometry,
assets, maps, or factual coordinates.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Mapping

from app.universal.motion import MotionKeyframe, MotionTrack, SceneMotion
from app.universal.production_director import DirectorIntent, DirectorShot


class DirectorMotionError(ValueError):
    """Raised when a Director shot cannot produce a safe camera motion."""


@dataclass(frozen=True)
class _MotionPreset:
    start_zoom: float
    end_zoom: float
    start_pan_x: float
    end_pan_x: float
    start_pan_y: float
    end_pan_y: float
    rationale: str


_PRESETS: Mapping[DirectorIntent, _MotionPreset] = {
    DirectorIntent.QUESTION_REVEAL: _MotionPreset(0.96, 1.10, 0.0, 0.0, 0.0, -0.025, "slow reveal push"),
    DirectorIntent.MAP: _MotionPreset(0.90, 1.00, -0.035, 0.035, 0.0, 0.0, "wide geographic drift; no route coordinates inferred"),
    DirectorIntent.DIAGRAM: _MotionPreset(1.00, 1.10, 0.0, 0.018, 0.0, 0.0, "measured detail push"),
    DirectorIntent.EVIDENCE: _MotionPreset(1.04, 1.18, 0.0, 0.0, 0.015, -0.015, "document detail inspection"),
    DirectorIntent.TIMELINE: _MotionPreset(0.92, 1.00, -0.025, 0.025, 0.0, 0.0, "wide chronological drift"),
    DirectorIntent.CHARACTER_ACTION: _MotionPreset(1.00, 1.035, -0.012, 0.012, 0.0, 0.0, "subtle action-follow camera"),
    DirectorIntent.ENVIRONMENT: _MotionPreset(0.92, 1.04, -0.018, 0.018, 0.012, -0.012, "slow establishing push"),
    DirectorIntent.ILLUSTRATIVE: _MotionPreset(1.00, 1.045, 0.0, 0.012, 0.0, -0.008, "restrained illustrative drift"),
}


def _track_id(shot_id: str, property_name: str) -> str:
    digest = hashlib.sha256(shot_id.encode("utf-8")).hexdigest()[:12]
    return f"director:{digest}:camera:{property_name}"


def build_director_shot_motion(
    shot: DirectorShot,
    *,
    scene_id: str,
    duration_frames: int,
) -> SceneMotion:
    """Create a deterministic camera move for one approved Director shot.

    Motion is deliberately subtle and normalized. It is evaluated by Voxora's
    existing SceneMotion renderer; character limb animation remains a separate
    layered-rig capability and is never guessed from a flattened image.
    """
    if not isinstance(shot, DirectorShot):
        raise DirectorMotionError("shot must be a DirectorShot")
    if not isinstance(scene_id, str) or not scene_id.strip() or len(scene_id) > 128:
        raise DirectorMotionError("scene_id must be a non-empty identifier")
    if isinstance(duration_frames, bool) or not isinstance(duration_frames, int) or duration_frames < 2:
        raise DirectorMotionError("duration_frames must be an integer of at least 2")
    try:
        preset = _PRESETS[shot.intent]
    except (KeyError, TypeError):
        raise DirectorMotionError(f"unsupported Director intent: {shot.intent!r}") from None

    last = duration_frames - 1
    def track(property_name: str, start: float, end: float) -> MotionTrack:
        return MotionTrack(
            track_id=_track_id(shot.shot_id, property_name),
            target_type="camera",
            target_id="camera",
            property_name=property_name,
            keyframes=(
                MotionKeyframe(0, start, "ease_in_out"),
                MotionKeyframe(last, end, "ease_in_out"),
            ),
        )

    return SceneMotion(
        scene_id=scene_id,
        duration_frames=duration_frames,
        tracks=(
            track("zoom", preset.start_zoom, preset.end_zoom),
            track("pan_x", preset.start_pan_x, preset.end_pan_x),
            track("pan_y", preset.start_pan_y, preset.end_pan_y),
        ),
        extra={
            "director_shot_id": shot.shot_id,
            "director_intent": shot.intent.value,
            "style_family": shot.style_family,
            "motion_rationale": preset.rationale,
            "motion_source": "deterministic_director_preset",
        },
    )


__all__ = ["DirectorMotionError", "build_director_shot_motion"]
