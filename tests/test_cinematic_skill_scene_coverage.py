"""VXP-10 regression: Film scenes and camera must cover every narration instant.

Real aligned narration has pauses between lines and lead-in silence. The old
builder showed each scene only from line start to line end and let the camera
glide toward a scene that had not started, exposing the bare light board
(test3.mp4: 12 s of washed-out frames). These tests pin the timeline contract
without needing the Skia runtime.
"""
from __future__ import annotations

import pytest

from app.universal.cinematic_skill_builder import (
    SCENE_SPACING,
    CinematicSkillFilmBuilder,
    CinematicSkillShot,
    derive_scene_label,
    select_procedural_motif,
)
from app.universal.cinematic_skill_timing import CinematicLineCue, CinematicSkillNarrationDoc
from tests.test_cinematic_skill_builder import fake_engine

FPS = 30
LINES = [
    "Neptune is the farthest planet from the Sun.",
    "Why does it look so blue?",
    "Its orbit takes one hundred sixty five years.",
    "A map of the outer solar system shows the distance.",
    "In 1846 astronomers found it using mathematics.",
    "The data shows winds faster than any other planet.",
    "Its moon Triton orbits backwards.",
    "Scientists compare the timeline of every flyby.",
]
# (lead-in seconds, [(speech seconds, pause after seconds), ...]); pauses up to 2 s.
SPEECH = [3.0, 2.4, 3.1, 3.6, 2.8, 3.3, 2.9, 3.0]
PAUSES = [0.9, 2.0, 0.5, 1.7, 0.8, 1.2, 1.9, 0.6]
LEAD_IN = 0.45


def paused_doc(tmp_path, lead_in=LEAD_IN):
    cues, t = [], lead_in
    for i, (text, speech, pause) in enumerate(zip(LINES, SPEECH, PAUSES), 1):
        cues.append(CinematicLineCue(i, t, t + speech, text))
        t += speech + pause
    # The narration file continues past the final line's pause (trailing silence).
    return CinematicSkillNarrationDoc(tmp_path, cues, duration_seconds=t)


def build(tmp_path, shots=None, lead_in=LEAD_IN):
    doc = paused_doc(tmp_path, lead_in)
    film = CinematicSkillFilmBuilder(engine_module=fake_engine()).build(doc, shots, fps=FPS)
    return doc, film


def scenes(film):
    return [item for item in film.items if "motif" in item.kwargs]


def test_scene_windows_cover_every_instant_including_pauses_and_lead_in(tmp_path):
    doc, film = build(tmp_path)
    items = scenes(film)
    assert len(items) == len(LINES)
    assert items[0].kwargs["t_in"] == 0.0  # lead-in silence is covered
    for t in (k / FPS for k in range(int(film.duration * FPS))):
        assert any(
            item.kwargs["t_in"] - 0.01 <= t < item.kwargs["t_out"] for item in items
        ), f"no scene visible at t={t:.2f}s"
    # Each scene runs through its pause, right up to the next scene's start.
    for current, following in zip(items, items[1:]):
        assert current.kwargs["t_out"] == following.kwargs["t_in"]
    assert items[-1].kwargs["t_out"] == pytest.approx(film.duration)


def test_pauses_longer_than_the_old_fade_do_not_leave_gaps(tmp_path):
    # The longest pause (2.0 s) exceeded the old 0.6 s fade, which exposed the board.
    doc, film = build(tmp_path)
    assert max(PAUSES) > 0.6
    cues = list(doc.lines.values())
    for cue, item, pause in zip(cues[:-1], scenes(film)[:-1], PAUSES):
        assert item.kwargs["t_out"] == pytest.approx(cue.end_seconds + pause)


def test_camera_holds_each_scene_framing_through_speech_and_pause(tmp_path):
    doc, film = build(tmp_path)
    cues = list(doc.lines.values())
    for index, cue in enumerate(cues):
        next_start = cues[index + 1].start_seconds if index + 1 < len(cues) else doc.duration
        scene_x = index * SCENE_SPACING
        inside = [k for k in film.cam_keys if cue.start_seconds <= k[0] < next_start]
        assert inside, f"line {index + 1} has no camera key"
        # Every key inside the scene's span stays on that scene, so the (monotone,
        # held) camera cannot drift onto empty board before the next scene starts.
        assert all(k[1] == scene_x for k in inside)
        assert max(k[0] for k in inside) == pytest.approx(next_start - 1.0 / FPS)


def test_camera_is_keyed_at_time_zero_over_lead_in_silence(tmp_path):
    _doc, film = build(tmp_path)
    first = min(film.cam_keys, key=lambda k: k[0])
    assert first[0] == 0.0 and first[1] == 0.0


def test_no_lead_in_means_no_extra_zero_key(tmp_path):
    _doc, film = build(tmp_path, lead_in=0.0)
    assert [k[0] for k in film.cam_keys].count(0.0) == 1


def test_director_scene_motion_is_also_held_through_the_pause(tmp_path):
    from app.universal.motion import MotionKeyframe, MotionTrack, SceneMotion
    import hashlib

    shot_id = "pause-motion"
    scene_id = "director-" + hashlib.sha256(shot_id.encode("utf-8")).hexdigest()[:16]
    motion = SceneMotion(
        scene_id=scene_id, duration_frames=int(SPEECH[0] * FPS) + 1,
        tracks=(MotionTrack("zoom", "camera", "camera", "zoom",
                            (MotionKeyframe(0, 0.92), MotionKeyframe(int(SPEECH[0] * FPS), 1.1))),),
    )
    doc, film = build(tmp_path, [CinematicSkillShot(1, director_shot_id=shot_id, scene_motion=motion)])
    cues = list(doc.lines.values())
    inside = sorted(k for k in film.cam_keys if cues[0].start_seconds <= k[0] < cues[1].start_seconds)
    end_pose = inside[-1]
    assert end_pose[0] == pytest.approx(cues[1].start_seconds - 1.0 / FPS)
    assert end_pose[3] == pytest.approx(1.1)  # held at the motion's final framing
    assert {k[1] for k in inside[-2:]} == {inside[-1][1]}  # no drift during the pause


def test_scene_spacing_prevents_enlarged_scenes_bleeding_into_the_next_frame():
    half_box = 2700            # ProceduralScene backdrop half-width (engine)
    widest_view = 3840 / 2 / 0.70   # half-width at the lowest supported zoom
    pan_and_shake_margin = 150
    assert SCENE_SPACING >= half_box + widest_view + pan_and_shake_margin


def test_scenes_are_placed_exactly_one_spacing_apart(tmp_path):
    _doc, film = build(tmp_path)
    xs = [item.kwargs["x"] for item in scenes(film)]
    assert xs == [i * SCENE_SPACING for i in range(len(LINES))]


def test_adjacent_scenes_never_repeat_a_motif_and_variety_is_real(tmp_path):
    _doc, film = build(tmp_path)
    motifs = [item.kwargs["motif"] for item in scenes(film)]
    assert all(a != b for a, b in zip(motifs, motifs[1:])), motifs
    assert len(set(motifs)) >= 4, motifs


def test_motif_selection_is_deterministic(tmp_path):
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
    one = [(i.kwargs["motif"], i.kwargs["accent"]) for i in scenes(build(tmp_path / "a")[1])]
    two = [(i.kwargs["motif"], i.kwargs["accent"]) for i in scenes(build(tmp_path / "b")[1])]
    assert one == two


@pytest.mark.parametrize(("text", "expected"), [
    ("Growth hit 40 percent last year", "bars"),
    ("The planet orbits the Sun in deep space", "orbit"),
    ("The signal travels along a wave of light", "wave"),
])
def test_script_meaning_steers_the_motif_within_the_themes_candidates(text, expected):
    assert select_procedural_motif("illustrative", text, 0, None)[0] == expected


def test_director_intent_bounds_the_motif_even_when_keywords_disagree():
    motif, _accent = select_procedural_motif("diagram", "the planet orbits the sun", 0, None)
    assert motif in {"network", "bars", "rings"}

@pytest.mark.parametrize("subject", ["Voyager 1", "Voyager 2", "NASA's Voyager 1 spacecraft"])
def test_exact_spacecraft_subject_selects_dedicated_illustrative_motif(subject):
    motif, accent = select_procedural_motif(
        "illustrative", "The spacecraft travels beyond the heliosphere.",
        2, "orbit", subject=subject,
    )
    assert motif == "spacecraft"
    assert 0 <= accent < 3


def test_previous_motif_is_avoided_even_when_keywords_prefer_it():
    text = "The planet orbits the Sun"
    assert select_procedural_motif("illustrative", text, 0, None)[0] == "orbit"
    assert select_procedural_motif("illustrative", text, 1, "orbit")[0] != "orbit"


def test_blank_text_still_gets_a_valid_motif_and_accent():
    motif, accent = select_procedural_motif("illustrative", "", 3, "orbit")
    assert motif != "orbit" and 0 <= accent < 3
    assert select_procedural_motif("unknown-theme", "x", 0, None)[0] in {
        "orbit", "route", "network", "bars", "rings", "wave"}


def test_scene_label_is_a_script_excerpt_not_a_generic_placeholder():
    assert derive_scene_label("The Voyager crossed the heliopause.") == "VOYAGER CROSSED THE HELIOPAUSE"
    assert derive_scene_label("It's 1846!") == "IT'S 1846"
    long = derive_scene_label("Extraordinarily " * 10)
    assert 0 < len(long) <= 38
    assert derive_scene_label("") == "" and derive_scene_label("...") == ""


def test_non_latin_script_gets_no_label_rather_than_missing_glyph_boxes():
    assert derive_scene_label("নেপচুন সূর্য থেকে সবচেয়ে দূরের গ্রহ।") == ""


def test_explicit_shot_subject_wins_over_the_derived_label(tmp_path):
    _doc, film = build(tmp_path, [CinematicSkillShot(1, kind="motion", subject="Custom subject")])
    assert scenes(film)[0].kwargs["subject"] == "Custom subject"
    assert scenes(film)[1].kwargs["subject"] == "WHY DOES IT LOOK SO BLUE"


def test_non_procedural_items_also_hold_through_the_pause(tmp_path):
    doc, film = build(tmp_path, [CinematicSkillShot(1, kind="counter", counter_value=1846)])
    counter = next(i for i in film.items if "value" in i.kwargs)
    cue = list(doc.lines.values())[0]
    assert counter.kwargs["t_out"] == pytest.approx(list(doc.lines.values())[1].start_seconds)
    assert counter.kwargs["t_out"] > cue.end_seconds
