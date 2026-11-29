"""Deterministic 2D cutout-character action planning on the existing motion pipeline.

This module animates caller-supplied, separately layered character artwork. It
does not slice flattened images, generate artwork, or render frames itself.
Each part's VisualTransform anchor must be placed at its anatomical joint.
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from typing import Tuple

from app.universal.composition import SceneComposition
from app.universal.motion import MotionKeyframe, MotionTrack, SceneMotion


class CharacterAnimationError(ValueError):
    """Raised when a character rig cannot safely produce an action motion."""


_ALLOWED_ROLES = frozenset({
    "torso", "head",
    "left_arm", "right_arm", "left_forearm", "right_forearm",
    "left_hand", "right_hand",
    "left_leg", "right_leg", "left_lower_leg", "right_lower_leg",
    "left_foot", "right_foot",
})
_REQUIRED_ROLES = frozenset({
    "torso", "head", "left_arm", "right_arm", "left_leg", "right_leg",
})


def _identifier(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise CharacterAnimationError(
            f"{name} must be a non-empty identifier no longer than 128 characters"
        )
    return value


@dataclass(frozen=True)
class CharacterRigPart:
    """Bind one named cutout part to an existing composition element."""

    role: str
    element_id: str

    def __post_init__(self) -> None:
        if self.role not in _ALLOWED_ROLES:
            raise CharacterAnimationError(f"unsupported character part role: {self.role!r}")
        _identifier(self.element_id, "part.element_id")


@dataclass(frozen=True)
class CharacterRig:
    """A validated set of separately supplied body-part composition elements.

    The six core roles are required. Forearms, hands, lower legs and feet are
    optional. Joint pivots are taken from each element's VisualTransform
    anchor_x/anchor_y, which the existing raster renderer already honors.
    """

    character_id: str
    scene_id: str
    parts: Tuple[CharacterRigPart, ...]

    def __post_init__(self) -> None:
        _identifier(self.character_id, "character_id")
        _identifier(self.scene_id, "scene_id")
        parts = tuple(self.parts)
        if not parts or not all(isinstance(item, CharacterRigPart) for item in parts):
            raise CharacterAnimationError("parts must contain CharacterRigPart values")
        roles = [item.role for item in parts]
        element_ids = [item.element_id for item in parts]
        if len(roles) != len(set(roles)):
            raise CharacterAnimationError("character rig part roles must be unique")
        if len(element_ids) != len(set(element_ids)):
            raise CharacterAnimationError("character rig element IDs must be unique")
        missing = sorted(_REQUIRED_ROLES - set(roles))
        if missing:
            raise CharacterAnimationError(
                "character rig is missing required roles: " + ", ".join(missing)
            )
        object.__setattr__(self, "parts", parts)


def _track_id(character_id: str, role: str, property_name: str) -> str:
    identity = hashlib.sha256(character_id.encode("utf-8")).hexdigest()[:12]
    return f"character:{identity}:{role}:{property_name}"


def _keyframes(values: list[float], duration_frames: int) -> tuple[MotionKeyframe, ...]:
    last_frame = duration_frames - 1
    result = []
    for index, value in enumerate(values):
        frame = round(index * last_frame / 8)
        result.append(MotionKeyframe(frame, value, "linear"))
    return tuple(result)


def build_character_action_motion(
    composition: SceneComposition,
    rig: CharacterRig,
    *,
    action: str = "walk_cycle",
    duration_frames: int,
) -> SceneMotion:
    """Build a seamless deterministic walk cycle for a layered 2D cutout rig.

    The action is a one-cycle gait: opposite arms and legs swing in opposition,
    optional forearms/lower legs add secondary motion, the torso gently bobs,
    and the head counterbalances. The first and final keyframes match.

    This returns motion data only. Pass it with the same composition and its
    verified asset paths to MotionRasterRenderer or MotionVideoRenderCoordinator.
    """
    if not isinstance(composition, SceneComposition):
        raise CharacterAnimationError("composition must be a SceneComposition")
    if not isinstance(rig, CharacterRig):
        raise CharacterAnimationError("rig must be a CharacterRig")
    if composition.scene_id != rig.scene_id:
        raise CharacterAnimationError("character rig and composition scene IDs do not match")
    if action != "walk_cycle":
        raise CharacterAnimationError("supported character action is 'walk_cycle' only")
    if (
        isinstance(duration_frames, bool)
        or not isinstance(duration_frames, int)
        or duration_frames < 9
    ):
        raise CharacterAnimationError("duration_frames must be an integer of at least 9")

    elements = {item.element_id: item for item in composition.elements}
    missing = sorted({part.element_id for part in rig.parts} - set(elements))
    if missing:
        raise CharacterAnimationError(
            "character rig references missing composition elements: " + ", ".join(missing)
        )

    angles = {
        "left_arm": (28.0, 0.0),
        "right_arm": (-28.0, 0.0),
        "left_leg": (-32.0, 0.0),
        "right_leg": (32.0, 0.0),
        "left_forearm": (12.0, 0.65),
        "right_forearm": (-12.0, 0.65),
        "left_hand": (5.0, 0.9),
        "right_hand": (-5.0, 0.9),
        "left_lower_leg": (15.0, 0.9),
        "right_lower_leg": (-15.0, 0.9),
        "left_foot": (7.0, 1.2),
        "right_foot": (-7.0, 1.2),
        "head": (2.5, math.pi),
        "torso": (1.8, math.pi),
    }
    tracks: list[MotionTrack] = []
    for part in rig.parts:
        element = elements[part.element_id]
        base_rotation = element.transform.rotation_degrees
        amplitude, phase_offset = angles.get(part.role, (0.0, 0.0))
        values = [
            base_rotation + amplitude * math.sin((index / 8) * math.tau + phase_offset)
            for index in range(9)
        ]
        tracks.append(MotionTrack(
            track_id=_track_id(rig.character_id, part.role, "rotation_degrees"),
            target_type="element",
            target_id=part.element_id,
            property_name="rotation_degrees",
            keyframes=_keyframes(values, duration_frames),
        ))

        if part.role == "torso":
            base_y = element.transform.y
            max_y = 1.0 - element.transform.height
            bob_values = [
                min(max(base_y + 0.006 * (1.0 - math.cos(2 * (index / 8) * math.tau)) / 2, 0.0), max_y)
                for index in range(9)
            ]
            tracks.append(MotionTrack(
                track_id=_track_id(rig.character_id, part.role, "y"),
                target_type="element",
                target_id=part.element_id,
                property_name="y",
                keyframes=_keyframes(bob_values, duration_frames),
            ))

    return SceneMotion(
        scene_id=composition.scene_id,
        duration_frames=duration_frames,
        tracks=tuple(tracks),
        extra={
            "character_action": action,
            "character_id": rig.character_id,
            "rig_roles": [part.role for part in rig.parts],
            "loop": True,
        },
    )


__all__ = [
    "CharacterAnimationError",
    "CharacterRig",
    "CharacterRigPart",
    "build_character_action_motion",
]
