"""VXP-10.13 builder routing: lines with their own content become script scenes.

Uses the fake engine, so it runs in CI without the Skia runtime. Real rendering
of the layouts is covered in test_cinematic_skill_script_scene_render.py.
"""
from __future__ import annotations

import pytest

from app.universal.cinematic_skill_builder import (
    SCENE_SPACING, CinematicSkillFilmBuilder, CinematicSkillShot,
)
from app.universal.cinematic_skill_timing import (
    CinematicLineCue, CinematicSkillNarrationDoc, CinematicWordCue,
)
from tests.test_cinematic_skill_builder import FakeItem, fake_engine

FPS = 30


def engine_with_script_scene():
    engine = fake_engine()
    engine.ScriptScene = type("FakeScriptScene", (FakeItem,), {})
    return engine


def words(text, start, end):
    """Evenly spread word cues (test fixture only, standing in for measured cues)."""
    tokens = text.split()
    step = (end - start) / len(tokens)
    return tuple(CinematicWordCue(w, start + i * step, start + (i + 1) * step)
                 for i, w in enumerate(tokens))


def doc_for(tmp_path, texts, *, aligned=True, lead_in=0.5, pause=1.0, speech=4.0):
    cues, t = [], lead_in
    for i, text in enumerate(texts, 1):
        cues.append(CinematicLineCue(
            i, t, t + speech, text, words(text, t, t + speech) if aligned else ()))
        t += speech + pause
    return CinematicSkillNarrationDoc(tmp_path, cues, duration_seconds=t)


def build(tmp_path, texts, shots=None, *, engine=None, aligned=True, **builder_kwargs):
    doc = doc_for(tmp_path, texts, aligned=aligned)
    film = CinematicSkillFilmBuilder(
        engine_module=engine or engine_with_script_scene(), **builder_kwargs,
    ).build(doc, shots, fps=FPS)
    return doc, film


def kinds(film):
    return [type(item).__name__ for item in film.items]


STATS_LINE = "Its orbit takes one hundred sixty five years."
PLAIN_LINE = "Imagine standing on its cloud tops."


def test_a_line_with_its_own_number_becomes_a_script_scene_not_an_abstract_motif(tmp_path):
    _doc, film = build(tmp_path, [STATS_LINE, PLAIN_LINE])
    assert kinds(film) == ["FakeScriptScene", "FakeItem"]
    scene = film.items[0].kwargs
    assert scene["layout"] == "stats"
    assert [i["text"] for i in scene["items"]] == ["165"]
    assert scene["items"][0]["label"] == "years"
    assert "motif" not in scene  # not an abstract-motif scene
    assert "motif" in film.items[1].kwargs  # unstructured line keeps the abstract fallback


def test_script_scene_keeps_the_same_coverage_position_and_camera_as_the_fallback(tmp_path):
    doc, film = build(tmp_path, [STATS_LINE, PLAIN_LINE])
    cues = list(doc.lines.values())
    first, second = (item.kwargs for item in film.items)
    assert first["t_in"] == 0.0                      # lead-in covered
    assert first["t_out"] == pytest.approx(cues[1].start_seconds)  # held through the pause
    assert second["t_out"] == pytest.approx(doc.duration)
    assert (first["x"], second["x"]) == (0.0, SCENE_SPACING)
    # Camera behaviour is identical to the abstract fallback for the same lines.
    (tmp_path / "abstract").mkdir()
    _d, fallback = build(tmp_path / "abstract", [STATS_LINE, PLAIN_LINE], script_scenes=False)
    assert film.cam_keys == fallback.cam_keys


def test_reveal_uses_the_measured_start_of_the_exact_spoken_word(tmp_path):
    doc, film = build(tmp_path, [STATS_LINE], aligned=True)
    cue = doc.lines[1]
    measured = doc.W(1, "one")  # the number's first spoken word
    item = film.items[0].kwargs["items"][0]
    assert item["reveal"] == pytest.approx(measured, abs=1e-3)
    assert cue.start_seconds <= item["reveal"] < cue.end_seconds


def test_without_word_alignment_reveals_use_an_explicit_schedule_not_guessed_word_times(tmp_path):
    doc, film = build(
        tmp_path, ["In 1846 Neptune was found, and in 1989 Voyager 2 flew past."], aligned=False)
    cue = doc.lines[1]
    reveals = [i["reveal"] for i in film.items[0].kwargs["items"]]
    assert reveals[0] == pytest.approx(cue.start_seconds + 0.3, abs=1e-3)
    assert reveals == sorted(reveals) and len(set(reveals)) == 2
    assert all(cue.start_seconds <= r < cue.end_seconds for r in reveals)


def test_timeline_items_are_chronological_but_revealed_when_each_year_is_spoken(tmp_path):
    text = "In 1989 Voyager 2 flew past, and in 1846 Neptune was found."
    doc, film = build(tmp_path, [text])
    items = film.items[0].kwargs["items"]
    assert film.items[0].kwargs["layout"] == "timeline"
    assert [i["text"] for i in items] == ["1846", "1989"]
    assert items[0]["reveal"] > items[1]["reveal"]       # 1846 is spoken after 1989
    assert items[1]["reveal"] == pytest.approx(doc.W(1, "1989"), abs=1e-3)
    assert items[0]["reveal"] == pytest.approx(doc.W(1, "1846"), abs=1e-3)


def test_item_payload_carries_values_for_proportional_bars_and_count_up(tmp_path):
    _doc, film = build(tmp_path, ["Triton is 2,700 kilometers wide and Pluto is 2,376 kilometers wide."],
                       [CinematicSkillShot(1, kind="diagram")])
    scene = film.items[0].kwargs
    assert scene["layout"] == "compare"
    assert [i["value"] for i in scene["items"]] == [2700.0, 2376.0]
    assert [i["label"] for i in scene["items"]] == ["Triton", "Pluto"]
    assert all(i["animate"] is True for i in scene["items"])


def test_director_intent_gates_which_layouts_a_shot_may_use(tmp_path):
    text = "Neptune and Triton orbit the Sun."
    for name in ("atmospheric", "diagram", "route", "explicit-route"):
        (tmp_path / name).mkdir()
    _d, atmospheric = build(tmp_path / "atmospheric", [text])
    assert kinds(atmospheric) == ["FakeItem"]  # default illustrative intent: no concept diagram
    _d, diagram = build(tmp_path / "diagram", [text], [CinematicSkillShot(1, kind="diagram")])
    assert diagram.items[0].kwargs["layout"] == "terms"
    _d, route = build(tmp_path / "route", [text], [CinematicSkillShot(1, kind="map")])
    assert kinds(route) == ["FakeItem"]  # names alone do not prove a geographic route

    explicit = "Voyager 2 travelled from Earth to Jupiter, then Saturn, then Neptune."
    _d, route = build(
        tmp_path / "explicit-route", [explicit], [CinematicSkillShot(1, kind="map")],
    )
    pins = [item for item in route.items if "label" in item.kwargs]
    segments = [item for item in route.items if "a" in item.kwargs and "b" in item.kwargs]
    assert [item.kwargs["label"] for item in pins] == [
        "Voyager 2", "Earth", "Jupiter", "Saturn", "Neptune",
    ]
    assert len(segments) == 4
    assert all(item.kwargs["t_in"] < item.kwargs["t_out"] for item in segments)


def test_visual_subject_becomes_the_hub_only_when_spoken_in_the_line(tmp_path):
    shot = CinematicSkillShot(1, kind="diagram", visual_subject="Neptune")
    _d, film = build(tmp_path, ["Neptune and Triton circle the Sun."], [shot])
    assert [i["label"] for i in film.items[0].kwargs["items"]][0] == "Neptune"
    (tmp_path / "x").mkdir()
    absent = CinematicSkillShot(1, kind="diagram", visual_subject="Pluto")
    _d, film = build(tmp_path / "x", ["Triton circles the Sun with Earth."], [absent])
    assert "Pluto" not in [i["label"] for i in film.items[0].kwargs["items"]]


def test_director_visual_subject_reaches_the_extractor_as_the_hub(tmp_path):
    shot = CinematicSkillShot(1, kind="diagram", visual_subject="ocean")
    _d, film = build(tmp_path, ["Why the Sun heats the ocean and Triton."], [shot])
    labels = [i["label"] for i in film.items[0].kwargs["items"]]
    assert film.items[0].kwargs["layout"] == "terms" and labels[0] == "ocean"


def test_engines_without_script_scene_and_the_disable_switch_keep_the_abstract_fallback(tmp_path):
    (tmp_path / "old").mkdir()
    _d, film = build(tmp_path / "old", [STATS_LINE], engine=fake_engine())  # no ScriptScene attribute
    assert kinds(film) == ["FakeItem"] and "motif" in film.items[0].kwargs
    (tmp_path / "off").mkdir()
    _d, film = build(tmp_path / "off", [STATS_LINE], script_scenes=False)
    assert kinds(film) == ["FakeItem"] and "motif" in film.items[0].kwargs


def test_verified_stills_still_win_over_script_scenes(tmp_path):
    image = tmp_path / "still.png"
    from PIL import Image
    Image.new("RGB", (64, 36), (120, 140, 160)).save(image)
    shot = CinematicSkillShot(1, kind="image", image_path=str(image))
    _d, film = build(tmp_path, [STATS_LINE], [shot])
    assert "FakeScriptScene" not in kinds(film)


def test_scenes_that_follow_a_script_scene_do_not_inherit_an_abstract_motif_repeat_block(tmp_path):
    texts = [STATS_LINE, "Why does it look so blue?", "Imagine standing on its cloud tops."]
    _d, film = build(tmp_path, texts)
    motifs = [i.kwargs["motif"] for i in film.items if "motif" in i.kwargs]
    assert len(motifs) == 2 and motifs[0] != motifs[1]
