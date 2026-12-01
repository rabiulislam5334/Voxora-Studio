from PIL import Image
import pytest

from app.universal.composition import CompositionCanvas, CompositionElement, SceneComposition, VisualTransform
from app.universal.motion import MotionKeyframe, MotionTrack, SceneMotion, evaluate_scene_motion
from app.universal.motion_raster_renderer import MotionRasterRenderer
from app.universal.parallax_motion import ParallaxMotionError, add_layered_parallax_tracks


def _composition():
    return SceneComposition(
        composition_id="parallax-composition", scene_id="parallax-scene",
        canvas=CompositionCanvas(40, 20),
        elements=(
            CompositionElement("background", "background-asset", VisualTransform(), layer_order=0, fit_mode="stretch"),
            CompositionElement("midground", "midground-asset", VisualTransform(x=0.15, y=0.25, width=0.2, height=0.5), layer_order=1, fit_mode="stretch"),
            CompositionElement("foreground", "foreground-asset", VisualTransform(x=0.40, y=0.25, width=0.2, height=0.5), layer_order=2, fit_mode="stretch"),
        ),
    )


def _motion():
    return SceneMotion("parallax-scene", 11, (
        MotionTrack("camera-pan-x", "camera", "camera", "pan_x", (
            MotionKeyframe(0, 0.0), MotionKeyframe(10, 0.2, "ease_in_out"),
        )),
    ))


def test_parallax_adds_depth_scaled_element_tracks_and_preserves_camera_tracks():
    composition = _composition()
    original = _motion()
    result = add_layered_parallax_tracks(composition, original, depth_by_element={
        "background": 0.0, "midground": 0.5, "foreground": 1.0,
    })
    assert result.extra["parallax_enabled"] is True
    assert result.extra["parallax_layer_count"] == 3
    assert any(track.track_id == "camera-pan-x" for track in result.tracks)
    values = {
        element_id: evaluate_scene_motion(result, 10).value_for("element", element_id, "x")
        for element_id in ("background", "midground", "foreground")
    }
    assert values["background"] == pytest.approx(0.0)
    assert values["midground"] == pytest.approx(0.25)
    assert values["foreground"] == pytest.approx(0.60)
    assert original.to_dict() == _motion().to_dict()
    assert composition.elements[1].transform.x == pytest.approx(0.15)


def test_parallax_changes_real_rendered_layer_positions(tmp_path):
    composition = _composition()
    motion = add_layered_parallax_tracks(composition, _motion(), depth_by_element={
        "background": 0.0, "midground": 0.5, "foreground": 1.0,
    })
    assets = {}
    for asset_id, color in (
        ("background-asset", (0, 0, 255, 255)),
        ("midground-asset", (0, 255, 0, 255)),
        ("foreground-asset", (255, 0, 0, 255)),
    ):
        path = tmp_path / f"{asset_id}.png"
        Image.new("RGBA", (40, 20), color).save(path)
        assets[asset_id] = path
    renderer = MotionRasterRenderer()
    first = renderer.render_frame(composition, motion, 0, asset_paths=assets, destination=tmp_path / "frame-0.png")
    last = renderer.render_frame(composition, motion, 10, asset_paths=assets, destination=tmp_path / "frame-10.png")
    with Image.open(first.destination) as frame0, Image.open(last.destination) as frame10:
        frame0, frame10 = frame0.convert("RGBA"), frame10.convert("RGBA")
        assert frame0.getpixel((7, 10)) == (0, 255, 0, 255)
        assert frame10.getpixel((7, 10))[3] == 0
        assert frame10.getpixel((11, 10)) == (0, 0, 255, 255)
        assert frame0.getpixel((8, 10)) == (0, 255, 0, 255)
        assert frame10.getpixel((20, 10)) == (0, 255, 0, 255)
        assert frame0.getpixel((17, 10)) == (255, 0, 0, 255)
        assert frame10.getpixel((35, 10)) == (255, 0, 0, 255)


@pytest.mark.parametrize("depths", [
    {"background": 0.0, "midground": 0.0, "foreground": 0.0},
    {"background": -0.1, "midground": 0.5, "foreground": 1.0},
    {"background": 0.0, "midground": 0.5},
    {"background": 0.0, "midground": float("nan"), "foreground": 1.0},
])
def test_parallax_rejects_invalid_depth_maps(depths):
    with pytest.raises(ParallaxMotionError):
        add_layered_parallax_tracks(_composition(), _motion(), depth_by_element=depths)


def test_parallax_requires_two_visible_layers_and_camera_motion():
    composition = _composition()
    one_layer = SceneComposition("one-layer", "parallax-scene", composition.canvas, (composition.elements[0],))
    with pytest.raises(ParallaxMotionError, match="two visible"):
        add_layered_parallax_tracks(one_layer, _motion(), depth_by_element={"background": 0.0})
    static = SceneMotion("parallax-scene", 11, ())
    with pytest.raises(ParallaxMotionError, match="camera pan"):
        add_layered_parallax_tracks(_composition(), static, depth_by_element={
            "background": 0.0, "midground": 0.5, "foreground": 1.0,
        })

def test_parallax_rejects_conflicting_existing_element_position_tracks():
    composition = _composition()
    original = _motion()
    conflicting = SceneMotion(
        scene_id=original.scene_id,
        duration_frames=original.duration_frames,
        tracks=original.tracks + (
            MotionTrack(
                "existing-midground-x", "element", "midground", "x",
                (MotionKeyframe(0, 0.15), MotionKeyframe(10, 0.20)),
            ),
        ),
    )
    with pytest.raises(ParallaxMotionError, match="already has"):
        add_layered_parallax_tracks(
            composition, conflicting,
            depth_by_element={"background": 0.0, "midground": 0.5, "foreground": 1.0},
        )
