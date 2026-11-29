from pathlib import Path
from types import SimpleNamespace

import pytest

from app.universal.character_action_auto_produce import (
    CharacterActionAutoProduceError,
    CharacterActionOverlay,
    render_character_action_overlays,
)
from app.universal.character_animation import CharacterRig, CharacterRigPart
from app.universal.composition import CompositionCanvas, CompositionElement, SceneComposition, VisualTransform


def _fixture(tmp_path):
    roles = ("torso", "head", "left_arm", "right_arm", "left_leg", "right_leg")
    parts = tuple(CharacterRigPart(role, f"element-{role}") for role in roles)
    elements = tuple(
        CompositionElement(
            element_id=part.element_id, asset_id=f"asset-{part.role}",
            transform=VisualTransform(
                x=0.1 + index * 0.1, y=0.2, width=0.08, height=0.18,
                anchor_x=0.5, anchor_y=0.5,
            ),
        )
        for index, part in enumerate(parts)
    )
    composition = SceneComposition(
        composition_id="hero-comp", scene_id="hero-scene",
        canvas=CompositionCanvas(128, 72), elements=elements,
    )
    rig = CharacterRig("hero", composition.scene_id, parts)
    assets = {}
    for element in elements:
        path = tmp_path / f"{element.asset_id}.png"
        path.write_bytes(b"layer")
        assets[element.asset_id] = path
    return composition, rig, assets


class _MotionRenderer:
    def render_sequence(self, composition, motion, *, asset_paths, destination_dir, on_progress=None, cancel=None):
        destination_dir = Path(destination_dir)
        destination_dir.mkdir(parents=True)
        paths = []
        for index in range(motion.duration_frames):
            path = destination_dir / f"frame_{index:06d}.png"
            path.write_bytes(b"png")
            paths.append(path)
        return SimpleNamespace(frame_count=len(paths), frame_paths=tuple(paths))


class _FFmpeg:
    def __init__(self):
        self.args = None

    def require(self):
        return "ffmpeg"

    def run_args(self, args, cancel=None, timeout=900.0):
        self.args = args
        Path(args[-1]).write_bytes(b"mp4")

    def probe_structured(self, path, cancel=None):
        return SimpleNamespace(streams=(
            SimpleNamespace(codec_type="video", codec_name="h264", width=128, height=72),
        ))


def test_character_overlay_uses_transparent_frame_sequence_and_measured_offset(tmp_path):
    composition, rig, assets = _fixture(tmp_path)
    base = tmp_path / "base.mp4"
    base.write_bytes(b"base")
    action = CharacterActionOverlay("shot-1", composition, rig, assets)
    second = CharacterActionOverlay("shot-2", composition, rig, assets)
    ffmpeg = _FFmpeg()

    result = render_character_action_overlays(
        base, (action, second),
        shot_intervals={
            "shot-1": ((2.0, 3.0),),
            "shot-2": ((4.0, 5.0),),
        },
        workspace=tmp_path / "work", ffmpeg=ffmpeg, fps=12,
        width=128, height=72, motion_renderer=_MotionRenderer(),
    )

    assert result.is_file()
    command = " ".join(ffmpeg.args)
    assert "setpts=PTS+2.000000000/TB" in command
    assert "[2:v]setpts=PTS+4.000000000/TB" in command
    assert "overlay=0:0:format=auto:eof_action=pass:shortest=0" in command
    assert "-an" in ffmpeg.args


def test_character_overlay_rejects_short_intervals_and_wrong_canvas(tmp_path):
    composition, rig, assets = _fixture(tmp_path)
    base = tmp_path / "base.mp4"
    base.write_bytes(b"base")
    action = CharacterActionOverlay("shot-1", composition, rig, assets)
    common = dict(
        workspace=tmp_path / "work", ffmpeg=_FFmpeg(), fps=12,
        width=128, height=72, motion_renderer=_MotionRenderer(),
    )
    with pytest.raises(CharacterActionAutoProduceError, match="at least 9 frames"):
        render_character_action_overlays(
            base, (action,), shot_intervals={"shot-1": ((0.0, 0.5),)}, **common,
        )
    with pytest.raises(CharacterActionAutoProduceError, match="canvas"):
        render_character_action_overlays(
            base, (action,), shot_intervals={"shot-1": ((0.0, 1.0),)},
            **{**common, "width": 256},
        )
