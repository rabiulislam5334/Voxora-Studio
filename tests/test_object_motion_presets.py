from types import SimpleNamespace

import pytest

from app.universal.cinematic_skill_auto_produce import _attach_resolved_visual
from app.universal.cinematic_skill_builder import CinematicSkillShot
from app.universal.motion import MotionKeyframe, MotionTrack, SceneMotion
from app.universal.object_motion_presets import (
    ObjectMotionPresetError,
    build_object_motion_preset,
    object_motion_preset_for_intent,
)


@pytest.mark.parametrize(
    ("intent", "expected"),
    [
        ("question_reveal", "focus_push"),
        ("map", "horizontal_drift"),
        ("diagram", "focus_push"),
        ("evidence", "document_reveal"),
        ("timeline", "horizontal_drift"),
        ("character_action", "gentle_reveal"),
        ("environment", "gentle_float"),
        ("illustrative", "gentle_reveal"),
    ],
)
def test_director_intents_select_reusable_object_presets(intent, expected):
    assert object_motion_preset_for_intent(intent) == expected


def _camera_motion(duration_frames=90):
    return SceneMotion(
        scene_id="director-object-preset",
        duration_frames=duration_frames,
        tracks=(
            MotionTrack(
                "camera-zoom", "camera", "camera", "zoom",
                (MotionKeyframe(0, 1.0), MotionKeyframe(duration_frames - 1, 1.1)),
            ),
            MotionTrack(
                "camera-pan-x", "camera", "camera", "pan_x",
                (MotionKeyframe(0, -0.02), MotionKeyframe(duration_frames - 1, 0.02)),
            ),
            MotionTrack(
                "camera-pan-y", "camera", "camera", "pan_y",
                (MotionKeyframe(0, 0.0), MotionKeyframe(duration_frames - 1, 0.01)),
            ),
        ),
        extra={"director_intent": "environment", "director_shot_id": "shot-1"},
    )


def test_object_preset_preserves_camera_tracks_and_adds_deterministic_visual_tracks():
    source = _camera_motion()
    first = build_object_motion_preset(source, preset="gentle_float")
    second = build_object_motion_preset(source, preset="gentle_float")

    assert first.to_dict() == second.to_dict()
    assert len(first.tracks) == 7
    assert {track.property_name for track in first.tracks[:3]} == {
        "zoom", "pan_x", "pan_y",
    }
    visual = [track for track in first.tracks if track.target_type == "element"]
    assert {track.target_id for track in visual} == {"visual"}
    assert {track.property_name for track in visual} == {
        "width", "x", "opacity", "rotation_degrees",
    }
    assert first.extra["director_shot_id"] == "shot-1"
    assert first.extra["object_motion_preset"] == "gentle_float"
    assert all(
        keyframe.frame < first.duration_frames
        for track in visual for keyframe in track.keyframes
    )


def test_short_object_preset_uses_two_safe_keyframes():
    motion = build_object_motion_preset(
        _camera_motion(duration_frames=2),
        preset="focus_push",
    )
    visual = [track for track in motion.tracks if track.target_type == "element"]
    assert all(len(track.keyframes) == 2 for track in visual)
    assert all(
        [key.frame for key in track.keyframes] == [0, 1]
        for track in visual
    )


@pytest.mark.parametrize(
    ("motion", "preset", "target_id", "message"),
    [
        (None, "gentle_reveal", "visual", "SceneMotion"),
        (_camera_motion(), "unknown", "visual", "unsupported"),
        (_camera_motion(), "gentle_reveal", "", "target_id"),
    ],
)
def test_object_preset_rejects_invalid_inputs(motion, preset, target_id, message):
    with pytest.raises(ObjectMotionPresetError, match=message):
        build_object_motion_preset(motion, preset=preset, target_id=target_id)


def test_object_preset_rejects_duplicate_target_properties():
    motion = _camera_motion()
    existing = MotionTrack(
        "existing-visual-opacity", "element", "visual", "opacity",
        (MotionKeyframe(0, 0.5), MotionKeyframe(89, 1.0)),
    )
    with pytest.raises(ObjectMotionPresetError, match="already contains"):
        build_object_motion_preset(
            SceneMotion(
                motion.scene_id, motion.duration_frames,
                (*motion.tracks, existing), extra=motion.extra,
            ),
            preset="gentle_reveal",
        )


def test_auto_produce_applies_intent_selected_preset_after_single_asset_resolution():
    shot = CinematicSkillShot(
        line_id=1,
        kind="image",
        director_shot_id="shot-1",
        scene_motion=_camera_motion(),
    )
    resolution = SimpleNamespace(
        status="selected",
        asset_id="asset-1",
        asset_path="C:/assets/planet.png",
        visual_layers=(),
    )

    resolved = _attach_resolved_visual(shot, resolution)

    assert resolved.image_path == "C:/assets/planet.png"
    assert resolved.scene_motion.extra["object_motion_preset"] == "gentle_float"
    assert any(
        track.target_type == "element" and track.target_id == "visual"
        for track in resolved.scene_motion.tracks
    )


def test_auto_produce_keeps_layered_parallax_tracks_separate_from_object_presets():
    shot = CinematicSkillShot(
        line_id=1,
        kind="image",
        director_shot_id="shot-1",
        scene_motion=_camera_motion(),
    )
    layer = SimpleNamespace(
        asset_id="foreground",
        asset_path="C:/assets/foreground.png",
        depth=1.0,
        x=0.1,
        y=0.1,
        width=0.8,
        height=0.8,
        layer_order=1,
    )
    background = SimpleNamespace(
        asset_id="background",
        asset_path="C:/assets/background.png",
        depth=0.0,
        x=0.0,
        y=0.0,
        width=1.0,
        height=1.0,
        layer_order=0,
    )
    resolution = SimpleNamespace(
        status="selected",
        asset_id="background",
        asset_path="C:/assets/background.png",
        visual_layers=(background, layer),
    )

    resolved = _attach_resolved_visual(shot, resolution)

    assert resolved.visual_layers
    assert resolved.scene_motion.to_dict() == shot.scene_motion.to_dict()
