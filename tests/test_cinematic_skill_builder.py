import hashlib
import json
from types import SimpleNamespace

import pytest
from PIL import Image

from app.universal.cinematic_skill_builder import (
    CinematicSkillFilmBuildError,
    CinematicSkillFilmBuilder,
    CinematicSkillShot,
    CinematicSkillVisualLayer,
    SCENE_SPACING,
    select_procedural_motif,
)
from app.universal.motion import MotionKeyframe, MotionTrack, SceneMotion
from app.universal.cinematic_skill_timing import (
    CinematicLineCue,
    CinematicSkillNarrationDoc,
    CinematicWordCue,
)


class FakeFilm:
    def __init__(self, duration, fps, look):
        self.duration, self.fps, self.look = duration, fps, look
        self.items, self.cam_keys, self.plates = [], [], []
        self.auto_cues = self.auto_whoosh = False

    def add(self, item):
        # Backing plates are tracked separately so tests that index scene items by
        # position keep describing the scene visuals only.
        (self.plates if isinstance(item, FakePlate) else self.items).append(item)
        return item

    def shot(self, t, x, y, zoom, **kwargs):
        self.cam_keys.append((t, x, y, zoom, kwargs))


class FakeItem:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs


class FakePlate(FakeItem):
    """Backing plate: recorded on the film but not a scene visual."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.t_in = kwargs.get("t_in", 0.0)
        self.t_out = kwargs.get("t_out", 0.0)


class FakePrint(FakeItem):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.x = kwargs.get("x", 0.0)
        self.y = kwargs.get("y", 0.0)
        self.w = kwargs.get("w", 0.0)
        self.rot = 0.0
        self.z = 0
        self.t_in = kwargs.get("t_in", 0.0)
        self.t_out = kwargs.get("t_out", 0.0)
        self.sfx = ()

    def size(self, _res):
        return self.w, self.w / self.kwargs["aspect"]


def fake_engine():
    return SimpleNamespace(
        Film=FakeFilm,
        Card=FakeItem,
        BigText=FakeItem,
        Counter=FakeItem,
        Print=FakePrint,
        FilmFrame=FakeItem,
        ProceduralScene=FakeItem,
        MapPin=FakeItem,
        Route=FakeItem,
        ScenePlate=FakePlate,
    )


def make_doc(tmp_path):
    return CinematicSkillNarrationDoc(
        tmp_path,
        [
            CinematicLineCue(
                1, 0.0, 2.0, "The Voyager crossed the heliopause.",
                (
                    CinematicWordCue("The", 0.05, 0.2),
                    CinematicWordCue("Voyager", 0.25, 0.7),
                    CinematicWordCue("crossed", 0.75, 1.0),
                    CinematicWordCue("the", 1.05, 1.2),
                    CinematicWordCue("heliopause.", 1.25, 1.9),
                ),
            ),
            CinematicLineCue(2, 2.0, 4.0, "It entered interstellar space."),
        ],
    )


def test_builds_one_animated_procedural_scene_per_narration_line_by_default(tmp_path):
    doc = make_doc(tmp_path)
    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(doc)

    assert film.duration == 4.0
    assert film.fps == 30
    # Each scene is keyed on arrival and held until just before the next scene,
    # so the camera never glides across empty board mid-line.
    assert len(film.cam_keys) == 4
    assert len(film.items) == 2
    assert all(item.kwargs["theme"] == "illustrative" for item in film.items)
    # Subjects are excerpts of the spoken line, not a generic placeholder.
    assert film.items[0].kwargs["subject"] == "VOYAGER CROSSED THE HELIOPAUSE"
    assert film.items[1].kwargs["subject"] == "ENTERED INTERSTELLAR SPACE"
    assert film.items[0].kwargs["t_in"] == 0.0
    assert film.items[0].kwargs["t_out"] == 2.0
    assert film.items[0].kwargs["x"] == 0.0
    assert film.items[1].kwargs["x"] == SCENE_SPACING == 6000.0


def test_satellite_subject_selects_satellite_without_changing_voyager_routing():
    satellite, _ = select_procedural_motif(
        "illustrative", "Its solar arrays unfold.", 0, subject="Communications satellite",
    )
    voyager, _ = select_procedural_motif(
        "illustrative", "It travels beyond the planets.", 0, subject="Voyager 1",
    )
    assert satellite == "satellite"
    assert voyager == "spacecraft"


def test_single_integer_stat_uses_cinematic_skill_counter_with_spoken_reveal(tmp_path):
    doc = CinematicSkillNarrationDoc(
        tmp_path,
        [CinematicLineCue(
            1, 0.0, 2.0, "The signal reached 40 percent.",
            (
                CinematicWordCue("The", 0.05, 0.15),
                CinematicWordCue("signal", 0.2, 0.5),
                CinematicWordCue("reached", 0.55, 0.8),
                CinematicWordCue("40", 0.85, 1.05),
                CinematicWordCue("percent.", 1.1, 1.5),
            ),
        )],
    )
    engine = fake_engine()
    engine.ScriptScene = FakeItem
    film = CinematicSkillFilmBuilder(engine_module=engine).build(
        doc,
        [CinematicSkillShot(1, kind="motion", procedural_theme="illustrative")],
    )

    counter = next(item for item in film.items if isinstance(item, FakeItem))
    assert counter.kwargs["value"] == 40
    assert counter.kwargs["suffix"] == "%"
    assert counter.kwargs["t_in"] == pytest.approx(0.85)
    assert counter.kwargs["caption"]


def test_explicit_counter_shot_requires_and_uses_integer_value(tmp_path):
    doc = make_doc(tmp_path)
    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
        doc,
        [CinematicSkillShot(1, kind="counter", counter_value=1977)],
    )
    assert film.items[0].kwargs["value"] == 1977
    assert film.items[0].kwargs["t_in"] == 0.0


def test_emphasis_uses_exact_measured_word_timestamp(tmp_path):
    doc = make_doc(tmp_path)
    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
        doc,
        [CinematicSkillShot(1, emphasis_word="Voyager")],
    )
    emphasis = film.items[1]
    assert emphasis.kwargs["text"] == "Voyager"
    assert emphasis.kwargs["t_in"] == 0.25


def test_missing_word_timestamp_is_not_estimated(tmp_path):
    doc = make_doc(tmp_path)
    with pytest.raises(ValueError, match="no measured timestamp"):
        CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
            doc,
            [CinematicSkillShot(1, emphasis_word="NASA")],
        )


def test_long_body_is_rejected_instead_of_silently_truncated(tmp_path):
    doc = make_doc(tmp_path)
    long_line = " ".join(["word"] * 250)
    with pytest.raises(CinematicSkillFilmBuildError, match="Split the narration"):
        CinematicSkillFilmBuilder._wrap_lines(long_line)


def test_invalid_shot_reference_is_rejected(tmp_path):
    doc = make_doc(tmp_path)
    with pytest.raises(CinematicSkillFilmBuildError, match="unknown narration line"):
        CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
            doc, [CinematicSkillShot(99)]
        )


def test_counter_rejects_non_integer_values(tmp_path):
    doc = make_doc(tmp_path)
    with pytest.raises(CinematicSkillFilmBuildError, match="requires an integer"):
        CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
            doc, [CinematicSkillShot(1, kind="counter", counter_value=3.5)]
        )

def test_unsupported_visual_kind_is_rejected(tmp_path):
    doc = make_doc(tmp_path)
    with pytest.raises(CinematicSkillFilmBuildError, match="unsupported visual kind"):
        CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
            doc, [CinematicSkillShot(1, kind="unverified_magic")]
        )



def test_image_shot_stages_local_asset_and_adds_print_item(tmp_path):
    source = tmp_path / "voyager.png"
    Image.new("RGB", (640, 320), (30, 90, 150)).save(source)
    doc = make_doc(tmp_path)

    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
        doc,
        [CinematicSkillShot(
            1, kind="image", title="Voyager", image_path=str(source),
        )],
    )

    item = film.items[0]
    key = item.args[0]
    assert key.startswith("voxora_")
    assert item.kwargs["t_in"] == 0.0
    assert item.kwargs["t_out"] == 2.0
    assert item.kwargs["label"] == "Voyager"
    staged = doc.prep / "photos" / f"{key}.jpg"
    assert staged.is_file()
    metadata = json.loads((doc.prep / "photos" / "meta.json").read_text())
    assert metadata[key] == {"w": 640, "h": 320, "kind": "photo"}
    assert doc.meta[key] == metadata[key]


def test_image_shot_rejects_missing_or_invalid_local_asset(tmp_path):
    doc = make_doc(tmp_path)
    builder = CinematicSkillFilmBuilder(engine_module=fake_engine())
    fallback = builder.build(doc, [CinematicSkillShot(1, kind="image")])
    assert fallback.items[0].kwargs["theme"] == "illustrative"
    with pytest.raises(CinematicSkillFilmBuildError, match="unavailable"):
        builder.build(
            doc,
            [CinematicSkillShot(
                1, kind="image", image_path=str(tmp_path / "missing.png"),
            )],
        )



def test_map_without_verified_still_uses_abstract_map_motion(tmp_path):
    doc = make_doc(tmp_path)
    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
        doc,
        [CinematicSkillShot(1, kind="map", subject="Route overview")],
    )

    scene = film.items[0]
    assert scene.kwargs["theme"] == "map"
    assert scene.kwargs["subject"] == "Route overview"
    assert scene.kwargs["t_in"] == 0.0
    assert scene.kwargs["t_out"] == 2.0


def test_director_camera_presets_change_camera_zoom_deterministically(tmp_path):
    doc = make_doc(tmp_path)
    shots = [
        CinematicSkillShot(1, camera_preset="evidence_detail"),
        CinematicSkillShot(2, camera_preset="map_wide"),
    ]
    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(doc, shots)
    # Each preset is keyed on arrival and held through its line.
    assert [key[3] for key in film.cam_keys] == [1.22, 1.22, 0.86, 0.86]
    assert film.cam_keys[0][4] == {"radius": 1350, "strength": 0.56}
    assert film.cam_keys[2][4] == {"radius": 2050, "strength": 0.42}


def test_unknown_camera_preset_is_rejected(tmp_path):
    doc = make_doc(tmp_path)
    with pytest.raises(CinematicSkillFilmBuildError, match="unsupported camera preset"):
        CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
            doc, [CinematicSkillShot(1, camera_preset="arbitrary")],
        )


def test_evidence_shot_uses_native_print_and_film_frame_overlay(tmp_path):
    source = tmp_path / "archival-photo.png"
    Image.new("RGB", (640, 480), (80, 70, 60)).save(source)
    doc = make_doc(tmp_path)

    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
        doc,
        [CinematicSkillShot(1, kind="evidence", title="ARCHIVAL PHOTO", image_path=str(source))],
    )

    # The builder also emits an animated procedural fallback for the untouched second line.
    assert len(film.items) == 3
    print_item, frame_item = film.items[:2]
    assert print_item.kwargs["paper"] is True
    assert print_item.kwargs["pin"] is False
    assert print_item.kwargs["t_in"] == 0.0
    assert frame_item.args == (print_item,)
    assert frame_item.kwargs["t_in"] == 0.35
    assert frame_item.kwargs["t_out"] == 2.0


def test_evidence_without_verified_asset_uses_claim_review_card_not_generic_procedural_scene(tmp_path):
    doc = make_doc(tmp_path)
    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
        doc,
        [CinematicSkillShot(1, kind="evidence", title="Historical claim")],
    )

    claim_card = film.items[0]
    assert isinstance(claim_card, FakeItem)
    assert claim_card.kwargs["title"] == "CLAIM UNDER REVIEW"
    assert claim_card.kwargs["lines"] == ("The Voyager crossed the heliopause.",)
    assert claim_card.kwargs["t_in"] == 0.0
    assert claim_card.kwargs["t_out"] == 2.0
    # The following narration line remains independently rendered.
    assert film.items[1].kwargs["theme"] == "illustrative"


def test_map_shot_uses_unpinned_map_sheet_with_wide_camera(tmp_path):
    source = tmp_path / "verified-map.png"
    Image.new("RGB", (900, 600), (35, 85, 110)).save(source)
    doc = make_doc(tmp_path)

    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
        doc,
        [CinematicSkillShot(
            1, kind="map", title="Voyager route map", image_path=str(source),
            camera_preset="map_wide",
        )],
    )

    map_item = film.items[0]
    assert map_item.kwargs["pin"] is False
    assert map_item.kwargs["paper"] is False
    assert map_item.kwargs["label"] == "Voyager route map"
    assert film.cam_keys[0][3] == 0.86



def test_diagram_shot_uses_clean_unpinned_visual_sheet_and_focus_camera(tmp_path):
    source = tmp_path / "verified-diagram.png"
    Image.new("RGB", (900, 600), (230, 235, 240)).save(source)
    doc = make_doc(tmp_path)

    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
        doc,
        [CinematicSkillShot(
            1, kind="diagram", title="Orbital mechanics", image_path=str(source),
            camera_preset="diagram_focus",
        )],
    )

    diagram_item = film.items[0]
    assert diagram_item.kwargs["pin"] is False
    assert diagram_item.kwargs["paper"] is False
    assert diagram_item.kwargs["label"] == "Orbital mechanics"
    assert film.cam_keys[0][3] == 1.08


def test_diagram_shot_without_verified_asset_uses_abstract_diagram_motion(tmp_path):
    doc = make_doc(tmp_path)
    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
        doc, [CinematicSkillShot(1, kind="diagram")],
    )
    assert film.items[0].kwargs["theme"] == "diagram"


def test_timeline_shot_uses_verified_visual_sheet_and_wide_camera(tmp_path):
    source = tmp_path / "verified-timeline.png"
    Image.new("RGB", (1200, 500), (225, 220, 205)).save(source)
    doc = make_doc(tmp_path)

    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
        doc,
        [CinematicSkillShot(
            1, kind="timeline", title="Verified chronology", image_path=str(source),
            camera_preset="timeline_wide",
        )],
    )

    timeline_item = film.items[0]
    assert timeline_item.kwargs["pin"] is False
    assert timeline_item.kwargs["paper"] is False
    assert timeline_item.kwargs["label"] == "Verified chronology"
    assert film.cam_keys[0][3] == 0.92


def test_timeline_shot_without_verified_asset_uses_abstract_timeline_motion(tmp_path):
    doc = make_doc(tmp_path)
    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
        doc, [CinematicSkillShot(1, kind="timeline")],
    )
    assert film.items[0].kwargs["theme"] == "timeline"
def test_character_action_shot_uses_base_visual_sheet_and_action_camera(tmp_path):
    source = tmp_path / "layered-character-background.png"
    Image.new("RGBA", (640, 360), (20, 30, 40, 255)).save(source)
    doc = make_doc(tmp_path)

    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
        doc,
        [CinematicSkillShot(
            1, kind="character_action", title="Walking character",
            image_path=str(source), camera_preset="action",
        )],
    )

    # The fixture has a second narration line without an explicit shot, so
    # the builder correctly emits its default procedural scene after this base visual.
    assert len(film.items) == 2
    visual = film.items[0]
    assert visual.kwargs["pin"] is False
    assert visual.kwargs["paper"] is False
    assert visual.kwargs["label"] == "Walking character"
    assert visual.kwargs["t_in"] == 0.0
    assert visual.kwargs["t_out"] == 2.0
    assert film.cam_keys[0][3] == 1.05
    staged = doc.prep / "photos" / f"{visual.args[0]}.jpg"
    assert staged.is_file()


def test_character_action_without_base_visual_uses_abstract_motion_backdrop(tmp_path):
    doc = make_doc(tmp_path)
    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
        doc, [CinematicSkillShot(1, kind="character_action")],
    )
    assert film.items[0].kwargs["theme"] == "character_action"



def test_director_scene_motion_becomes_real_start_and_end_film_camera_keys(tmp_path):
    doc = make_doc(tmp_path)
    shot_id = "shot-motion-001"
    scene_id = "director-" + hashlib.sha256(shot_id.encode("utf-8")).hexdigest()[:16]
    motion = SceneMotion(
        scene_id=scene_id,
        duration_frames=61,
        tracks=(
            MotionTrack(
                "zoom", "camera", "camera", "zoom",
                (MotionKeyframe(0, 0.9, "ease_in_out"), MotionKeyframe(60, 1.1, "ease_in_out")),
            ),
            MotionTrack(
                "pan-x", "camera", "camera", "pan_x",
                (MotionKeyframe(0, -0.02, "ease_in_out"), MotionKeyframe(60, 0.02, "ease_in_out")),
            ),
            MotionTrack(
                "pan-y", "camera", "camera", "pan_y",
                (MotionKeyframe(0, 0.01, "ease_in_out"), MotionKeyframe(60, -0.01, "ease_in_out")),
            ),
        ),
    )

    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
        doc,
        [CinematicSkillShot(
            1, director_shot_id=shot_id, scene_motion=motion,
        )],
    )

    assert len(film.cam_keys) == 4  # Director start + end, plus next line arrival + hold
    start, end = film.cam_keys[:2]
    assert start[0] == 0.0
    assert end[0] == pytest.approx(2.0 - (1.0 / 30.0))
    assert start[3] == pytest.approx(0.9)
    assert end[3] == pytest.approx(1.1)
    assert start[1] > end[1]  # positive pan moves the visible image right
    assert start[2] < end[2]  # negative vertical pan moves the visible image up


def test_director_scene_motion_preserves_intermediate_camera_keyframes(tmp_path):
    doc = make_doc(tmp_path)
    shot_id = "shot-motion-multikey"
    scene_id = "director-" + hashlib.sha256(shot_id.encode("utf-8")).hexdigest()[:16]
    motion = SceneMotion(
        scene_id=scene_id,
        duration_frames=61,
        tracks=(
            MotionTrack(
                "zoom", "camera", "camera", "zoom",
                (
                    MotionKeyframe(0, 0.9, "ease_in"),
                    MotionKeyframe(30, 1.25, "ease_out"),
                    MotionKeyframe(60, 1.1, "linear"),
                ),
            ),
            MotionTrack(
                "pan-x", "camera", "camera", "pan_x",
                (
                    MotionKeyframe(0, -0.02),
                    MotionKeyframe(30, 0.04),
                    MotionKeyframe(60, 0.02),
                ),
            ),
            MotionTrack(
                "pan-y", "camera", "camera", "pan_y",
                (
                    MotionKeyframe(0, 0.01),
                    MotionKeyframe(30, -0.03),
                    MotionKeyframe(60, -0.01),
                ),
            ),
        ),
    )

    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
        doc,
        [CinematicSkillShot(1, director_shot_id=shot_id, scene_motion=motion)],
    )

    director_keys = film.cam_keys[:3]
    assert [key[0] for key in director_keys] == pytest.approx([
        0.0, 1.0, 2.0 - (1.0 / 30.0),
    ])
    assert [key[3] for key in director_keys] == pytest.approx([0.9, 1.25, 1.1])
    assert director_keys[0][1] > director_keys[1][1]
    assert director_keys[1][1] < director_keys[2][1]
    assert len(film.cam_keys) == 5  # three Director keys plus next line arrival + hold


def test_director_scene_motion_rejects_wrong_shot_provenance(tmp_path):
    doc = make_doc(tmp_path)
    motion = SceneMotion(
        scene_id="director-wrong-shot",
        duration_frames=2,
        tracks=(
            MotionTrack(
                "zoom", "camera", "camera", "zoom",
                (MotionKeyframe(0, 1.0), MotionKeyframe(1, 1.1)),
            ),
        ),
    )
    with pytest.raises(CinematicSkillFilmBuildError, match="provenance"):
        CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
            doc,
            [CinematicSkillShot(
                1, director_shot_id="shot-motion-002", scene_motion=motion,
            )],
        )



def _scene_motion_for_shot(shot_id, element_tracks):
    scene_id = "director-" + hashlib.sha256(shot_id.encode("utf-8")).hexdigest()[:16]
    camera_zoom = MotionTrack(
        "camera-zoom", "camera", "camera", "zoom",
        (MotionKeyframe(0, 1.0), MotionKeyframe(59, 1.0)),
    )
    return SceneMotion(
        scene_id, 60, (camera_zoom, *element_tracks),
        extra={"director_shot_id": shot_id},
    )


class _MotionCanvas:
    def __init__(self):
        self.layers = []
        self.restores = 0

    def saveLayerAlpha(self, bounds, alpha):
        self.layers.append(alpha)

    def restore(self):
        self.restores += 1


class _MotionPrint:
    z = 10

    def __init__(self, key, **kwargs):
        self.key = key
        self.x = kwargs["x"]
        self.y = kwargs["y"]
        self.w = kwargs["w"]
        self.rot = kwargs.get("rot", 0.0)
        self.t_in = kwargs["t_in"]
        self.t_out = kwargs["t_out"]
        self.sfx = True
        self.drawn = []

    def visible(self, t):
        return self.t_in <= t < self.t_out + 0.6

    def cues(self):
        return []

    def shakes(self):
        return []

    def draw(self, canvas, res, t):
        self.drawn.append((t, self.x, self.y, self.w, self.rot))


def _motion_engine():
    engine = fake_engine()
    engine.Print = _MotionPrint
    return engine


def test_director_element_tracks_animate_film_visual_and_restore_base_state(tmp_path):
    source = tmp_path / "moving-visual.png"
    Image.new("RGB", (640, 320), (30, 90, 150)).save(source)
    doc = make_doc(tmp_path)
    shot_id = "shot-motion-01"
    tracks = (
        MotionTrack(
            "visual-x", "element", "visual", "x",
            (MotionKeyframe(0, 0.109375), MotionKeyframe(30, 0.159375)),
        ),
        MotionTrack(
            "visual-width", "element", "visual", "width",
            (MotionKeyframe(0, 0.78125), MotionKeyframe(30, 0.625)),
        ),
        MotionTrack(
            "visual-rotation", "element", "visual", "rotation_degrees",
            (MotionKeyframe(0, 0.0), MotionKeyframe(30, 10.0)),
        ),
        MotionTrack(
            "visual-opacity", "element", "visual", "opacity",
            (MotionKeyframe(0, 0.5), MotionKeyframe(30, 1.0)),
        ),
    )
    motion = _scene_motion_for_shot(shot_id, tracks)
    film = CinematicSkillFilmBuilder(engine_module=_motion_engine()).build(
        doc,
        [CinematicSkillShot(
            1, kind="image", title="Moving visual", image_path=str(source),
            director_shot_id=shot_id, scene_motion=motion,
        )],
    )

    animated = film.items[0]
    base = animated.item
    original = (base.x, base.y, base.w, base.rot)
    canvas = _MotionCanvas()
    animated.draw(canvas, None, 0.5)

    drawn = base.drawn[-1]
    # x is the normalized top-left edge; width changes at the same frame,
    # so the visual center is -45 world units rather than a relative +80 shift.
    assert drawn[1] == pytest.approx(-45.0)
    assert drawn[2] == pytest.approx(original[1])
    assert drawn[3] == pytest.approx(2250.0)
    assert drawn[4] == pytest.approx(5.0)
    assert canvas.layers == [191]
    assert (base.x, base.y, base.w, base.rot) == original
    assert animated.bounds(None) is None


def test_director_element_motion_rejects_unknown_visual_target(tmp_path):
    source = tmp_path / "target-visual.png"
    Image.new("RGB", (640, 320), (30, 90, 150)).save(source)
    doc = make_doc(tmp_path)
    shot_id = "shot-motion-02"
    motion = _scene_motion_for_shot(shot_id, (
        MotionTrack(
            "unknown-x", "element", "background-layer", "x",
            (MotionKeyframe(0, 0.4), MotionKeyframe(59, 0.6)),
        ),
    ))
    with pytest.raises(CinematicSkillFilmBuildError, match="stable 'visual' ID"):
        CinematicSkillFilmBuilder(engine_module=_motion_engine()).build(
            doc,
            [CinematicSkillShot(
                1, kind="image", image_path=str(source),
                director_shot_id=shot_id, scene_motion=motion,
            )],
        )


def test_director_element_motion_rejects_unsupported_print_transform(tmp_path):
    source = tmp_path / "height-visual.png"
    Image.new("RGB", (640, 320), (30, 90, 150)).save(source)
    doc = make_doc(tmp_path)
    shot_id = "shot-motion-03"
    motion = _scene_motion_for_shot(shot_id, (
        MotionTrack(
            "visual-height", "element", "visual", "height",
            (MotionKeyframe(0, 0.5), MotionKeyframe(59, 0.7)),
        ),
    ))
    with pytest.raises(CinematicSkillFilmBuildError, match="cannot safely apply.*height"):
        CinematicSkillFilmBuilder(engine_module=_motion_engine()).build(
            doc,
            [CinematicSkillShot(
                1, kind="image", image_path=str(source),
                director_shot_id=shot_id, scene_motion=motion,
            )],
        )


def test_layered_parallax_shot_builds_depth_motion_and_preserves_png_alpha(tmp_path):
    doc = make_doc(tmp_path)
    shot_id = "layered-shot-001"
    scene_id = "director-" + hashlib.sha256(shot_id.encode("utf-8")).hexdigest()[:16]
    motion = SceneMotion(
        scene_id=scene_id,
        duration_frames=61,
        tracks=(
            MotionTrack("zoom", "camera", "camera", "zoom", (
                MotionKeyframe(0, 0.95), MotionKeyframe(60, 1.05, "ease_in_out"),
            )),
            MotionTrack("pan-x", "camera", "camera", "pan_x", (
                MotionKeyframe(0, 0.0), MotionKeyframe(60, 0.04, "ease_in_out"),
            )),
        ),
    )
    layers = []
    for element_id, depth, order, color in (
        ("background", 0.0, 0, (10, 20, 30, 255)),
        ("midground", 0.5, 1, (40, 50, 60, 128)),
        ("foreground", 1.0, 2, (70, 80, 90, 0)),
    ):
        source = tmp_path / f"{element_id}.png"
        Image.new("RGBA", (160, 90), color).save(source)
        layers.append(CinematicSkillVisualLayer(
            element_id=element_id, image_path=str(source), depth=depth,
            x=0.1, y=0.1, width=0.8, height=0.8, layer_order=order,
        ))

    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
        doc,
        [CinematicSkillShot(
            1, kind="image", director_shot_id=shot_id,
            scene_motion=motion, visual_layers=tuple(layers),
        )],
    )

    rendered_layers = film.items[:3]
    assert [item.target_id for item in rendered_layers] == [
        "background", "midground", "foreground",
    ]
    assert all(item.motion.extra["parallax_enabled"] is True for item in rendered_layers)
    assert all(item.motion.extra["parallax_layer_count"] == 3 for item in rendered_layers)
    for item in rendered_layers:
        staged = doc.prep / "photos" / f"{item.item.args[0]}.png"
        assert staged.is_file()
        with Image.open(staged) as image:
            assert image.mode == "RGBA"
    frame_motion = rendered_layers[0].motion
    positions = {
        element_id: next(
            track for track in frame_motion.tracks
            if track.target_type == "element"
            and track.target_id == element_id
            and track.property_name == "x"
        ).keyframes[-1].value
        for element_id in ("background", "midground", "foreground")
    }
    assert positions["background"] == pytest.approx(0.1)
    assert positions["midground"] == pytest.approx(0.12)
    assert positions["foreground"] == pytest.approx(0.14)


def test_layered_parallax_rejects_missing_camera_pan_and_flattened_input(tmp_path):
    doc = make_doc(tmp_path)
    shot_id = "layered-shot-no-pan"
    scene_id = "director-" + hashlib.sha256(shot_id.encode("utf-8")).hexdigest()[:16]
    motion = SceneMotion(
        scene_id=scene_id, duration_frames=61,
        tracks=(MotionTrack("zoom", "camera", "camera", "zoom", (
            MotionKeyframe(0, 1.0), MotionKeyframe(60, 1.1),
        )),),
    )
    layers = []
    for element_id, depth in (("back", 0.0), ("front", 1.0)):
        source = tmp_path / f"{element_id}.png"
        Image.new("RGBA", (160, 90), (1, 2, 3, 255)).save(source)
        layers.append(CinematicSkillVisualLayer(element_id, str(source), depth))
    with pytest.raises(CinematicSkillFilmBuildError, match="camera pan"):
        CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
            doc, [CinematicSkillShot(
                1, kind="image", director_shot_id=shot_id,
                scene_motion=motion, visual_layers=tuple(layers),
            )],
        )


def test_director_camera_rotation_track_reaches_film_camera_keys(tmp_path):
    doc = make_doc(tmp_path)
    shot_id = "camera-roll-shot"
    scene_id = "director-" + hashlib.sha256(shot_id.encode("utf-8")).hexdigest()[:16]
    motion = SceneMotion(
        scene_id=scene_id,
        duration_frames=61,
        tracks=(
            MotionTrack("zoom", "camera", "camera", "zoom", (
                MotionKeyframe(0, 1.0), MotionKeyframe(60, 1.08),
            )),
            MotionTrack("roll", "camera", "camera", "rotation_degrees", (
                MotionKeyframe(0, 0.0),
                MotionKeyframe(30, 0.8, "ease_in_out"),
                MotionKeyframe(60, -0.4, "ease_in_out"),
            )),
        ),
    )

    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
        doc,
        [CinematicSkillShot(
            1, director_shot_id=shot_id, scene_motion=motion,
        )],
    )

    rotations = [
        key[4].get("rot", 0.0)
        for key in film.cam_keys
        if key[0] < doc.lines[2].start_seconds
    ]
    assert rotations == pytest.approx([0.0, 0.8, -0.4])


# --- full-frame ("cover") still images ---------------------------------------

def _image_shot(tmp_path, size, **kwargs):
    source = tmp_path / "still.png"
    Image.new("RGB", size, (30, 90, 150)).save(source)
    return CinematicSkillShot(
        1, kind="image", title="Moon", image_path=str(source), **kwargs,
    )


def test_default_image_fit_keeps_pinned_bordered_print(tmp_path):
    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(
        make_doc(tmp_path), [_image_shot(tmp_path, (1280, 720))],
    )
    kwargs = film.items[0].kwargs
    assert kwargs["w"] == 2500
    assert kwargs["pin"] is True
    assert "border" not in kwargs
    assert kwargs["label"] == "Moon"


def test_cover_image_fit_fills_the_frame_without_border_pin_or_label(tmp_path):
    film = CinematicSkillFilmBuilder(
        engine_module=fake_engine(), image_fit="cover",
    ).build(make_doc(tmp_path), [_image_shot(tmp_path, (1280, 720))])
    kwargs = film.items[0].kwargs
    assert kwargs["border"] == 0.0
    assert kwargs["pin"] is False
    assert kwargs["paper"] is False
    assert kwargs["label"] is None
    assert kwargs["w"] >= 3840.0
    assert kwargs["w"] / kwargs["aspect"] >= 2160.0


def test_cover_image_fit_covers_the_lowest_authored_camera_zoom(tmp_path):
    shot_id = "shot-cover-zoom"
    scene_id = "director-" + hashlib.sha256(shot_id.encode("utf-8")).hexdigest()[:16]
    motion = SceneMotion(
        scene_id, 60,
        (MotionTrack(
            "camera-zoom", "camera", "camera", "zoom",
            (MotionKeyframe(0, 1.0), MotionKeyframe(59, 0.86)),
        ),),
        extra={"director_shot_id": shot_id},
    )
    film = CinematicSkillFilmBuilder(
        engine_module=fake_engine(), image_fit="cover",
    ).build(
        make_doc(tmp_path),
        [_image_shot(tmp_path, (1280, 720), director_shot_id=shot_id, scene_motion=motion)],
    )
    width = film.items[0].kwargs["w"]
    assert width >= 3840.0 / 0.86
    assert width <= CinematicSkillFilmBuilder.COVER_MAX_WIDTH


def test_cover_image_fit_keeps_print_for_portrait_and_non_image_shots(tmp_path):
    builder = CinematicSkillFilmBuilder(engine_module=fake_engine(), image_fit="cover")
    portrait = builder.build(make_doc(tmp_path), [_image_shot(tmp_path, (400, 800))])
    assert portrait.items[0].kwargs["w"] == 2500
    assert portrait.items[0].kwargs["pin"] is True

    source = tmp_path / "evidence.png"
    Image.new("RGB", (1280, 720), (30, 90, 150)).save(source)
    evidence = builder.build(
        make_doc(tmp_path),
        [CinematicSkillShot(1, kind="evidence", title="FILE", image_path=str(source))],
    )
    assert evidence.items[0].kwargs["w"] == 2500
    assert evidence.items[0].kwargs["paper"] is True


def test_cover_element_width_tracks_are_scaled_so_the_frame_stays_covered(tmp_path):
    shot_id = "shot-cover-width"
    motion = _scene_motion_for_shot(shot_id, (
        MotionTrack(
            "visual-width", "element", "visual", "width",
            (MotionKeyframe(0, 0.78125), MotionKeyframe(30, 0.625)),
        ),
    ))
    film = CinematicSkillFilmBuilder(
        engine_module=_motion_engine(), image_fit="cover",
    ).build(
        make_doc(tmp_path),
        [_image_shot(tmp_path, (1280, 720), director_shot_id=shot_id, scene_motion=motion)],
    )
    animated = film.items[0]
    assert animated.width_scale > 1.0
    canvas = _MotionCanvas()
    animated.draw(canvas, None, 1.0)
    drawn_width = animated.item.drawn[-1][3]
    assert drawn_width >= 3840.0


def test_invalid_image_fit_is_rejected():
    with pytest.raises(ValueError):
        CinematicSkillFilmBuilder(engine_module=fake_engine(), image_fit="stretch")


def test_cover_image_fit_accounts_for_wide_camera_presets(tmp_path):
    shot = _image_shot(tmp_path, (1280, 720), camera_preset="map_wide")
    film = CinematicSkillFilmBuilder(
        engine_module=fake_engine(), image_fit="cover",
    ).build(make_doc(tmp_path), [shot])
    assert film.items[0].kwargs["w"] >= 3840.0 / 0.86


def test_cover_image_fit_accounts_for_camera_pan_and_roll(tmp_path):
    shot_id = "shot-cover-pan-roll"
    scene_id = "director-" + hashlib.sha256(shot_id.encode("utf-8")).hexdigest()[:16]
    motion = SceneMotion(
        scene_id, 60,
        (
            MotionTrack("zoom", "camera", "camera", "zoom", (
                MotionKeyframe(0, 1.0), MotionKeyframe(59, 1.0),
            )),
            MotionTrack("pan", "camera", "camera", "pan_x", (
                MotionKeyframe(0, -0.03), MotionKeyframe(59, 0.03),
            )),
            MotionTrack("roll", "camera", "camera", "rotation_degrees", (
                MotionKeyframe(0, -8.0), MotionKeyframe(59, 8.0),
            )),
        ),
        extra={"director_shot_id": shot_id},
    )
    film = CinematicSkillFilmBuilder(
        engine_module=fake_engine(), image_fit="cover",
    ).build(
        make_doc(tmp_path),
        [_image_shot(tmp_path, (1280, 720), director_shot_id=shot_id, scene_motion=motion)],
    )
    assert film.items[0].kwargs["w"] > 3840.0


def test_cover_image_fit_is_bounded_for_scene_spacing(tmp_path):
    shot_id = "shot-cover-width-cap"
    scene_id = "director-" + hashlib.sha256(shot_id.encode("utf-8")).hexdigest()[:16]
    motion = SceneMotion(
        scene_id, 60,
        (
            MotionTrack("zoom", "camera", "camera", "zoom", (
                MotionKeyframe(0, 0.5), MotionKeyframe(59, 0.5),
            )),
            MotionTrack("pan", "camera", "camera", "pan_x", (
                MotionKeyframe(0, -0.2), MotionKeyframe(59, 0.2),
            )),
            MotionTrack("roll", "camera", "camera", "rotation_degrees", (
                MotionKeyframe(0, -20.0), MotionKeyframe(59, 20.0),
            )),
        ),
        extra={"director_shot_id": shot_id},
    )
    shot = _image_shot(
        tmp_path, (1280, 720), director_shot_id=shot_id, scene_motion=motion,
    )
    builder = CinematicSkillFilmBuilder(engine_module=fake_engine(), image_fit="cover")
    scale = builder._cover_width_scale(shot, 16 / 9)
    assert 2500.0 * scale == pytest.approx(builder.COVER_MAX_WIDTH)



def test_map_journey_uses_animated_route_and_pins_not_geographic_coordinates(tmp_path):
    doc = CinematicSkillNarrationDoc(
        tmp_path,
        [CinematicLineCue(
            1, 0.0, 4.0,
            "Voyager 2 travelled from Earth to Jupiter, then Saturn, then Neptune.",
            (
                CinematicWordCue("Voyager", 0.05, 0.3),
                CinematicWordCue("Earth", 0.6, 0.9),
                CinematicWordCue("Jupiter", 1.2, 1.5),
                CinematicWordCue("Saturn", 2.0, 2.3),
                CinematicWordCue("Neptune.", 3.0, 3.4),
            ),
        )],
    )
    engine = fake_engine()
    # ScriptScene availability enables the content extractor; the journey branch
    # then renders MapPin/Route primitives instead of a generic ScriptScene.
    engine.ScriptScene = FakeItem
    film = CinematicSkillFilmBuilder(engine_module=engine).build(
        doc,
        [CinematicSkillShot(1, kind="map", procedural_theme="map")],
    )

    pins = [item for item in film.items if isinstance(item, FakeItem) and "label" in item.kwargs]
    routes = [item for item in film.items if isinstance(item, FakeItem) and "a" in item.kwargs]
    assert [item.kwargs["label"] for item in pins] == [
        "Voyager 2", "Earth", "Jupiter", "Saturn", "Neptune",
    ]
    assert len(routes) == 4
    assert all(route.kwargs["t_in"] < route.kwargs["t_out"] for route in routes)
    assert all(route.kwargs["a"] != route.kwargs["b"] for route in routes)
    # The layout uses diagram-space coordinates, not invented geographic coordinates.
    assert all(abs(pin.kwargs["y"]) < 1 for pin in pins)



def test_diagram_intent_routes_narrated_named_terms_to_script_scene(tmp_path):
    doc = CinematicSkillNarrationDoc(
        tmp_path,
        [CinematicLineCue(1, 0.0, 2.0, "Neptune and Triton orbit the Sun at 40 degrees.")],
    )
    engine = fake_engine()
    engine.ScriptScene = FakeItem
    film = CinematicSkillFilmBuilder(engine_module=engine).build(
        doc, [CinematicSkillShot(1, kind="diagram")],
    )
    assert film.items[0].kwargs["layout"] == "terms"
    assert [item["label"] for item in film.items[0].kwargs["items"]] == [
        "Neptune", "Triton", "Sun",
    ]


def test_timeline_intent_routes_multiple_spoken_years_to_timeline_scene(tmp_path):
    doc = CinematicSkillNarrationDoc(
        tmp_path,
        [CinematicLineCue(
            1, 0.0, 2.0, "In 1977 Voyager launched, and in 2012 it entered interstellar space.",
        )],
    )
    engine = fake_engine()
    engine.ScriptScene = FakeItem
    film = CinematicSkillFilmBuilder(engine_module=engine).build(
        doc, [CinematicSkillShot(1, kind="timeline")],
    )
    assert film.items[0].kwargs["layout"] == "timeline"
    assert [item["text"] for item in film.items[0].kwargs["items"]] == ["1977", "2012"]


def test_diagram_with_one_incidental_integer_does_not_use_rolling_counter(tmp_path):
    doc = CinematicSkillNarrationDoc(
        tmp_path,
        [CinematicLineCue(1, 0.0, 2.0, "The signal reached 40 percent.")],
    )
    engine = fake_engine()
    engine.ScriptScene = FakeItem
    film = CinematicSkillFilmBuilder(engine_module=engine).build(
        doc, [CinematicSkillShot(1, kind="diagram")],
    )
    assert film.items[0].kwargs["layout"] == "stats"
    assert film.items[0].kwargs["items"][0]["text"] == "40%"
    assert film.items[0].kwargs["items"][0]["animate"] is False


def test_timeline_fallback_reveals_follow_spoken_order_not_chronological_display_order(tmp_path):
    line_text = "In 1989 Voyager 2 flew past, and in 1846 Neptune was found."
    doc = CinematicSkillNarrationDoc(
        tmp_path,
        [CinematicLineCue(1, 0.0, 4.0, line_text)],
    )
    engine = fake_engine()
    engine.ScriptScene = FakeItem

    film = CinematicSkillFilmBuilder(engine_module=engine).build(
        doc, [CinematicSkillShot(1, kind="timeline")],
    )

    scene = film.items[0]
    assert scene.kwargs["layout"] == "timeline"
    items = scene.kwargs["items"]
    # Display order remains chronological, while 1989 is revealed first because
    # it is the first date spoken in the supplied narration.
    assert [item["text"] for item in items] == ["1846", "1989"]
    assert items[1]["reveal"] < items[0]["reveal"]
