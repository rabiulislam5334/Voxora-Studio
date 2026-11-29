from pathlib import Path

import pytest
from PIL import Image

from app.universal.character_animation import (
    CharacterAnimationError,
    CharacterRig,
    CharacterRigPart,
    build_character_action_motion,
)
from app.universal.composition import (
    CompositionCanvas,
    CompositionElement,
    SceneComposition,
    VisualTransform,
)
from app.universal.motion import evaluate_scene_motion
from app.universal.motion_raster_renderer import MotionRasterRenderer


def _rig_parts():
    return tuple(
        CharacterRigPart(role, f"part-{role}")
        for role in (
            "torso", "head", "left_arm", "right_arm", "left_leg", "right_leg",
        )
    )


def _composition():
    elements = []
    for index, part in enumerate(_rig_parts()):
        elements.append(CompositionElement(
            element_id=part.element_id,
            asset_id=f"asset-{part.role}",
            transform=VisualTransform(
                x=0.15 + (index % 3) * 0.2,
                y=0.1 + (index // 3) * 0.35,
                width=0.12,
                height=0.28 if "arm" in part.role or "leg" in part.role else 0.2,
                anchor_x=0.5,
                anchor_y=0.5,
            ),
        ))
    return SceneComposition(
        composition_id="character-composition",
        scene_id="scene-character",
        canvas=CompositionCanvas(96, 96),
        elements=tuple(elements),
    )


def test_walk_cycle_generates_opposing_limb_tracks_and_looping_endpoints():
    composition = _composition()
    rig = CharacterRig("hero", composition.scene_id, _rig_parts())

    motion = build_character_action_motion(
        composition, rig, action="walk_cycle", duration_frames=17,
    )

    first = evaluate_scene_motion(motion, 0, composition=composition)
    quarter = evaluate_scene_motion(motion, 4, composition=composition)
    last = evaluate_scene_motion(motion, 16, composition=composition)

    assert quarter.value_for("element", "part-left_arm", "rotation_degrees") == pytest.approx(28)
    assert quarter.value_for("element", "part-right_arm", "rotation_degrees") == pytest.approx(-28)
    assert quarter.value_for("element", "part-left_leg", "rotation_degrees") == pytest.approx(-32)
    assert quarter.value_for("element", "part-right_leg", "rotation_degrees") == pytest.approx(32)
    assert first.value_for("element", "part-left_arm", "rotation_degrees") == pytest.approx(
        last.value_for("element", "part-left_arm", "rotation_degrees")
    )
    assert first.value_for("element", "part-torso", "y") == pytest.approx(
        last.value_for("element", "part-torso", "y")
    )
    assert motion.extra["loop"] is True


def test_walk_cycle_uses_existing_raster_renderer_to_change_real_frames(tmp_path):
    composition = _composition()
    rig = CharacterRig("hero", composition.scene_id, _rig_parts())
    motion = build_character_action_motion(
        composition, rig, duration_frames=17,
    )
    assets = {}
    for element in composition.elements:
        path = tmp_path / f"{element.asset_id}.png"
        Image.new("RGBA", (12, 28), (220, 40, 30, 255)).save(path)
        assets[element.asset_id] = path

    renderer = MotionRasterRenderer()
    first = renderer.render_frame(
        composition, motion, 0,
        asset_paths=assets,
        destination=tmp_path / "walk-start.png",
    )
    middle = renderer.render_frame(
        composition, motion, 4,
        asset_paths=assets,
        destination=tmp_path / "walk-middle.png",
    )

    assert first.output_sha256 != middle.output_sha256


def test_character_rig_rejects_missing_core_roles_and_duplicate_elements():
    with pytest.raises(CharacterAnimationError, match="missing required roles"):
        CharacterRig("hero", "scene-character", _rig_parts()[:-1])
    duplicate = _rig_parts()[:-1] + (
        CharacterRigPart("right_leg", "part-left_leg"),
    )
    with pytest.raises(CharacterAnimationError, match="element IDs must be unique"):
        CharacterRig("hero", "scene-character", duplicate)


def test_character_action_rejects_wrong_scene_missing_elements_and_short_duration():
    composition = _composition()
    rig = CharacterRig("hero", "another-scene", _rig_parts())
    with pytest.raises(CharacterAnimationError, match="scene IDs"):
        build_character_action_motion(composition, rig, duration_frames=17)

    missing_composition = SceneComposition(
        composition_id="empty", scene_id=composition.scene_id,
        canvas=composition.canvas, elements=(),
    )
    correct_rig = CharacterRig("hero", composition.scene_id, _rig_parts())
    with pytest.raises(CharacterAnimationError, match="missing composition elements"):
        build_character_action_motion(missing_composition, correct_rig, duration_frames=17)
    with pytest.raises(CharacterAnimationError, match="at least 9"):
        build_character_action_motion(composition, correct_rig, duration_frames=8)


def test_only_explicitly_supported_walk_action_is_accepted():
    composition = _composition()
    rig = CharacterRig("hero", composition.scene_id, _rig_parts())
    with pytest.raises(CharacterAnimationError, match="walk_cycle"):
        build_character_action_motion(
            composition, rig, action="run", duration_frames=17,
        )
