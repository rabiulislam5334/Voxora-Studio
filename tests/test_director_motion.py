from dataclasses import replace

import pytest

from app.universal.director_motion import (
    DirectorMotionError,
    build_director_shot_motion,
)
from app.universal.motion import evaluate_scene_motion
from app.universal.production_director import DirectorIntent, ProductionDirector
from app.universal.profiles.models import ChannelProfile
from app.universal.narration_segmentation import segment_narration


def _shot(intent=DirectorIntent.ENVIRONMENT):
    profile = ChannelProfile.from_dict({
        "schema_version": 1,
        "profile_id": "quasivanta",
        "display_name": "Quasivanta",
        "visual_defaults": {
            "style_family": "cinematic_3d",
            "style_tags": ["space", "scientific"],
            "mood": ["wonder"],
            "composition_guidance": ["keep scientific visuals grounded"],
        },
    })
    source = segment_narration(
        "A spacecraft approaches the distant planet.",
        source_id="director-motion",
        total_duration_ms=5000,
    )
    return ProductionDirector().create_plan(source, profile).shots[0]


@pytest.mark.parametrize("intent", list(DirectorIntent))
def test_director_shot_motion_creates_bounded_camera_tracks_for_each_intent(intent):
    shot = replace(_shot(), intent=intent)
    motion = build_director_shot_motion(
        shot, scene_id="scene-001", duration_frames=90,
    )

    assert {track.property_name for track in motion.tracks} == {"zoom", "pan_x", "pan_y"}
    assert motion.extra["director_intent"] == intent.value
    assert motion.extra["director_shot_id"] == shot.shot_id
    first = evaluate_scene_motion(motion, 0)
    last = evaluate_scene_motion(motion, 89)
    assert 0.01 <= first.value_for("camera", "camera", "zoom") <= 16
    assert 0.01 <= last.value_for("camera", "camera", "zoom") <= 16
    assert -4 <= last.value_for("camera", "camera", "pan_x") <= 4
    assert -4 <= last.value_for("camera", "camera", "pan_y") <= 4


def test_director_shot_motion_is_deterministic_and_uses_eased_camera_paths():
    shot = _shot()
    first = build_director_shot_motion(shot, scene_id="scene-001", duration_frames=120)
    second = build_director_shot_motion(shot, scene_id="scene-001", duration_frames=120)

    assert first.to_dict() == second.to_dict()
    assert all(frame.interpolation == "ease_in_out" for track in first.tracks for frame in track.keyframes)


def test_director_shot_motion_rejects_invalid_inputs():
    shot = _shot()
    with pytest.raises(DirectorMotionError, match="DirectorShot"):
        build_director_shot_motion(None, scene_id="scene-001", duration_frames=30)
    with pytest.raises(DirectorMotionError, match="at least 2"):
        build_director_shot_motion(shot, scene_id="scene-001", duration_frames=1)
