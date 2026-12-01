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
    middle_zoom: float
    end_zoom: float
    start_pan_x: float
    middle_pan_x: float
    end_pan_x: float
    start_pan_y: float
    middle_pan_y: float
    end_pan_y: float
    rationale: str


# Each intent has a distinct establish -> motivated move -> settle arc.
# Values are normalized camera coordinates, not inferred geographic positions.
_PRESETS: Mapping[DirectorIntent, _MotionPreset] = {
    DirectorIntent.QUESTION_REVEAL: _MotionPreset(
        0.96, 1.13, 1.10, 0.0, 0.0, 0.0, 0.0, -0.018, -0.025,
        "question reveal with a short push and settle",
    ),
    DirectorIntent.MAP: _MotionPreset(
        0.90, 0.96, 1.00, -0.035, 0.005, 0.035, 0.0, 0.0, 0.0,
        "wide geographic sweep; no route coordinates inferred",
    ),
    DirectorIntent.DIAGRAM: _MotionPreset(
        1.00, 1.13, 1.10, 0.0, 0.012, 0.018, 0.0, 0.0, 0.0,
        "measured detail push with a brief focal hold",
    ),
    DirectorIntent.EVIDENCE: _MotionPreset(
        1.04, 1.20, 1.18, 0.0, 0.0, 0.0, 0.015, 0.012, -0.015,
        "document inspection with a vertical detail pass",
    ),
    DirectorIntent.TIMELINE: _MotionPreset(
        0.92, 0.97, 1.00, -0.025, 0.0, 0.025, 0.0, 0.0, 0.0,
        "wide chronological sweep",
    ),
    DirectorIntent.CHARACTER_ACTION: _MotionPreset(
        1.00, 1.04, 1.035, -0.012, 0.005, 0.012, 0.0, 0.0, 0.0,
        "subtle action-follow move and settle",
    ),
    DirectorIntent.ENVIRONMENT: _MotionPreset(
        0.92, 1.06, 1.04, -0.018, 0.005, 0.018, 0.012, 0.0, -0.012,
        "establishing push with restrained diagonal drift",
    ),
    DirectorIntent.ILLUSTRATIVE: _MotionPreset(
        1.00, 1.055, 1.045, 0.0, 0.016, 0.012, 0.0, -0.008, -0.008,
        "restrained illustrative move and settle",
    ),
}


def _track_id(shot_id: str, property_name: str) -> str:
    digest = hashlib.sha256(shot_id.encode("utf-8")).hexdigest()[:12]
    return f"director:{digest}:camera:{property_name}"


def _cue_adjusted_midpoint(shot: DirectorShot, preset: _MotionPreset) -> tuple[float, float, float, str]:
    """Use explicit Director action cues to motivate the middle camera beat."""
    middle_zoom = preset.middle_zoom
    middle_x = preset.middle_pan_x
    middle_y = preset.middle_pan_y
    cues = {cue.casefold() for cue in shot.action_cues}

    if "route trace" in cues or "date emphasis" in cues:
        direction = 1.0 if preset.end_pan_x >= preset.start_pan_x else -1.0
        middle_x += 0.012 * direction
        cue = "horizontal route/chronology pass"
    elif "slow detail pan" in cues or "highlight evidence" in cues:
        direction = 1.0 if preset.end_pan_y >= preset.start_pan_y else -1.0
        middle_y += 0.012 * direction
        cue = "vertical evidence-detail pass"
    elif "establishing view" in cues or "atmospheric movement" in cues:
        middle_x += 0.006
        middle_y -= 0.006
        cue = "diagonal environment reveal"
    elif "push in" in cues or "measured detail push" in cues:
        middle_zoom += 0.015
        cue = "cue-led focal push"
    else:
        cue = "intent-specific camera arc"

    # Keep the authored middle beat inside the same conservative envelope as
    # the validated SceneMotion camera contract.
    middle_zoom = min(1.24, max(0.86, middle_zoom))
    middle_x = min(0.08, max(-0.08, middle_x))
    middle_y = min(0.08, max(-0.08, middle_y))
    return middle_zoom, middle_x, middle_y, cue


def build_director_shot_motion(
    shot: DirectorShot,
    *,
    scene_id: str,
    duration_frames: int,
) -> SceneMotion:
    """Create a deterministic, intent- and cue-aware camera move for one shot.

    For clips of at least three frames, each camera track has an establish,
    motivated middle beat, and settle keyframe. Two-frame clips retain a safe
    start/end path. This is 2D camera choreography over the source visual, not
    depth-aware 2.5D parallax or character-limb animation.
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

    middle_zoom, middle_x, middle_y, cue = _cue_adjusted_midpoint(shot, preset)
    last = duration_frames - 1
    middle_frame = max(1, min(last - 1, int(round(last * 0.58))))
    has_middle = last > 1

    def track(property_name: str, start: float, middle: float, end: float) -> MotionTrack:
        frames = (
            (
                MotionKeyframe(0, start, "ease_in_out"),
                MotionKeyframe(middle_frame, middle, "ease_in_out"),
                MotionKeyframe(last, end, "ease_in_out"),
            )
            if has_middle else (
                MotionKeyframe(0, start, "ease_in_out"),
                MotionKeyframe(last, end, "ease_in_out"),
            )
        )
        return MotionTrack(
            track_id=_track_id(shot.shot_id, property_name),
            target_type="camera",
            target_id="camera",
            property_name=property_name,
            keyframes=frames,
        )

    return SceneMotion(
        scene_id=scene_id,
        duration_frames=duration_frames,
        tracks=(
            track("zoom", preset.start_zoom, middle_zoom, preset.end_zoom),
            track("pan_x", preset.start_pan_x, middle_x, preset.end_pan_x),
            track("pan_y", preset.start_pan_y, middle_y, preset.end_pan_y),
        ),
        extra={
            "director_shot_id": shot.shot_id,
            "director_intent": shot.intent.value,
            "style_family": shot.style_family,
            "motion_rationale": preset.rationale,
            "motion_cue": cue,
            "motion_phase_count": 3 if has_middle else 2,
            "motion_source": "deterministic_director_choreography",
        },
    )


__all__ = ["DirectorMotionError", "build_director_shot_motion"]
