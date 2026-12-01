"""Layer-aware parallax motion built on the shared SceneMotion contract.

The caller supplies an already separated, alpha-capable composition. This
module does not segment photographs or invent depth; it adds bounded relative
layer motion to an existing camera pan.
"""
from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping

from app.universal.composition import SceneComposition
from app.universal.motion import MotionKeyframe, MotionTrack, MotionValidationError, SceneMotion, evaluate_scene_motion


class ParallaxMotionError(ValueError):
    """Raised when a layered composition cannot produce safe parallax motion."""


def _stable_track_id(composition_id: str, element_id: str, axis: str) -> str:
    source = (composition_id + "|" + element_id + "|" + axis).encode("utf-8")
    return f"parallax:{hashlib.sha256(source).hexdigest()[:20]}:{axis}"


def add_layered_parallax_tracks(
    composition: SceneComposition,
    motion: SceneMotion,
    *,
    depth_by_element: Mapping[str, float],
) -> SceneMotion:
    """Return camera motion augmented with depth-scaled element translations.

    Depth is normalized from 0 (background) to 1 (foreground). The shared
    camera pan moves every layer; each layer additionally receives a fraction
    of that pan, so foreground layers move more than background layers.

    The composition must contain independently supplied visual layers
    (normally transparent PNGs). This function does not perform automatic
    foreground extraction, image segmentation, or depth estimation.
    """
    if not isinstance(composition, SceneComposition):
        raise ParallaxMotionError("composition must be a SceneComposition")
    if not isinstance(motion, SceneMotion):
        raise ParallaxMotionError("motion must be a SceneMotion")
    if composition.scene_id != motion.scene_id:
        raise ParallaxMotionError("composition and motion scene IDs must match")
    if not isinstance(depth_by_element, Mapping):
        raise ParallaxMotionError("depth_by_element must be a mapping")

    visible = {item.element_id: item for item in composition.elements if item.visible}
    if len(visible) < 2:
        raise ParallaxMotionError("parallax requires at least two visible separated layers")
    if set(depth_by_element) != set(visible):
        raise ParallaxMotionError("depth_by_element must define every visible layer exactly once")

    depths: dict[str, float] = {}
    for element_id, raw_depth in depth_by_element.items():
        if isinstance(raw_depth, bool) or not isinstance(raw_depth, (int, float)):
            raise ParallaxMotionError(f"depth for {element_id!r} must be a finite number")
        depth = float(raw_depth)
        if not math.isfinite(depth) or not 0.0 <= depth <= 1.0:
            raise ParallaxMotionError(f"depth for {element_id!r} must be between 0 and 1")
        depths[element_id] = depth
    if len(set(depths.values())) < 2:
        raise ParallaxMotionError("at least two distinct depth values are required")

    existing_targets = {
        (track.target_id, track.property_name)
        for track in motion.tracks
        if track.target_type == "element"
    }
    for element_id in visible:
        for property_name in ("x", "y"):
            if (element_id, property_name) in existing_targets:
                raise ParallaxMotionError(
                    f"layer {element_id!r} already has an element {property_name} motion track"
                )

    camera_tracks = {
        track.property_name: track for track in motion.tracks
        if track.target_type == "camera" and track.property_name in {"pan_x", "pan_y"}
    }
    if not camera_tracks:
        raise ParallaxMotionError("parallax requires a camera pan_x or pan_y track")

    axes = {}
    frames = {0, motion.duration_frames - 1}
    for axis, track in camera_tracks.items():
        if len({item.value for item in track.keyframes}) < 2:
            continue
        axes[axis] = track
        frames.update(item.frame for item in track.keyframes)
    if not axes:
        raise ParallaxMotionError("camera pan tracks must contain actual movement")

    ordered_frames = tuple(sorted(frames))
    baseline = evaluate_scene_motion(motion, 0)
    baseline_pan = {axis: baseline.value_for("camera", "camera", axis) or 0.0 for axis in axes}
    new_tracks = list(motion.tracks)

    for element_id, element in visible.items():
        depth = depths[element_id]
        for axis in axes:
            property_name = "x" if axis == "pan_x" else "y"
            origin = getattr(element.transform, property_name)
            extent = getattr(element.transform, "width" if property_name == "x" else "height")
            maximum = 1.0 - extent
            keyframes = []
            for frame in ordered_frames:
                evaluated = evaluate_scene_motion(motion, frame)
                pan = evaluated.value_for("camera", "camera", axis) or 0.0
                value = min(maximum, max(0.0, origin + (pan - baseline_pan[axis]) * depth))
                keyframes.append(MotionKeyframe(frame, value, "ease_in_out"))
            new_tracks.append(MotionTrack(
                track_id=_stable_track_id(composition.composition_id, element_id, property_name),
                target_type="element", target_id=element_id, property_name=property_name,
                keyframes=tuple(keyframes),
                extra={"parallax_depth": depth, "parallax_axis": axis, "motion_source": "layered_parallax"},
            ))

    try:
        return SceneMotion(
            scene_id=motion.scene_id, duration_frames=motion.duration_frames,
            tracks=tuple(new_tracks), motion_version=motion.motion_version,
            extra={
                **dict(motion.extra), "parallax_enabled": True,
                "parallax_layer_count": len(visible),
                "parallax_depth_model": "normalized_0_background_1_foreground",
                "parallax_source": "explicit_layer_depth",
            },
        )
    except MotionValidationError as exc:
        raise ParallaxMotionError(f"could not build a valid parallax motion: {exc}") from exc


__all__ = ["ParallaxMotionError", "add_layered_parallax_tracks"]