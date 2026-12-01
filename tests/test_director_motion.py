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
    return replace(ProductionDirector().create_plan(source, profile).shots[0], intent=intent)


@pytest.mark.parametrize("intent", list(DirectorIntent))
def test_director_shot_motion_creates_bounded_three_phase_camera_tracks_for_each_intent(intent):
    shot = replace(_shot(), intent=intent)
    motion = build_director_shot_motion(
        shot, scene_id="scene-001", duration_frames=90,
    )

    assert {track.property_name for track in motion.tracks} == {"zoom", "pan_x", "pan_y"}
    assert motion.extra["director_intent"] == intent.value
    assert motion.extra["director_shot_id"] == shot.shot_id
    assert motion.extra["motion_phase_count"] == 3
    for track in motion.tracks:
        assert len(track.keyframes) == 3
        assert track.keyframes[0].frame == 0
        assert track.keyframes[-1].frame == 89
        assert track.keyframes[1].frame not in {0, 89}
    first = evaluate_scene_motion(motion, 0)
    middle = evaluate_scene_motion(motion, motion.tracks[0].keyframes[1].frame)
    last = evaluate_scene_motion(motion, 89)
    for frame in (first, middle, last):
        assert 0.01 <= frame.value_for("camera", "camera", "zoom") <= 16
        assert -4 <= frame.value_for("camera", "camera", "pan_x") <= 4
        assert -4 <= frame.value_for("camera", "camera", "pan_y") <= 4


def test_director_shot_motion_is_deterministic_and_uses_eased_camera_paths():
    shot = _shot()
    first = build_director_shot_motion(shot, scene_id="scene-001", duration_frames=120)
    second = build_director_shot_motion(shot, scene_id="scene-001", duration_frames=120)

    assert first.to_dict() == second.to_dict()
    assert all(frame.interpolation == "ease_in_out" for track in first.tracks for frame in track.keyframes)
    assert first.extra["motion_source"] == "deterministic_director_choreography"


def test_director_action_cues_change_the_motivated_middle_camera_beat():
    shot = _shot(DirectorIntent.MAP)
    base = build_director_shot_motion(shot, scene_id="scene-map", duration_frames=90)
    route = build_director_shot_motion(
        replace(shot, action_cues=("map reveal", "route trace", "location highlight")),
        scene_id="scene-map",
        duration_frames=90,
    )

    base_pan = next(track for track in base.tracks if track.property_name == "pan_x")
    route_pan = next(track for track in route.tracks if track.property_name == "pan_x")
    assert base_pan.keyframes[1].value != route_pan.keyframes[1].value
    assert route.extra["motion_cue"] == "horizontal route/chronology pass"


def test_director_short_shot_uses_two_safe_keyframes():
    motion = build_director_shot_motion(_shot(), scene_id="scene-short", duration_frames=2)

    assert motion.extra["motion_phase_count"] == 2
    assert all(len(track.keyframes) == 2 for track in motion.tracks)


def test_director_shot_motion_rejects_invalid_inputs():
    shot = _shot()
    with pytest.raises(DirectorMotionError, match="DirectorShot"):
        build_director_shot_motion(None, scene_id="scene-001", duration_frames=30)
    with pytest.raises(DirectorMotionError, match="at least 2"):
        build_director_shot_motion(shot, scene_id="scene-001", duration_frames=1)
