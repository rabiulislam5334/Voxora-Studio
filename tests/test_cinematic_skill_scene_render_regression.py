"""Real-engine VXP-10 regression (mirrors the test3.mp4 failure).

Renders low-resolution frames from the real Skia engine on the light ``studio``
board with realistic narration pauses, lead-in silence and the widest/narrowest
camera presets. Skipped where the optional Cinematic Skill runtime (skia-python,
numpy) is not installed; it runs on the target PC and in any environment with
``requirements-cinematic-skill.txt`` installed.
"""
from __future__ import annotations

import pytest

pytest.importorskip("skia")
np = pytest.importorskip("numpy")

from app.audio.visual_qc import WASHED_OUT_MIN_YLOW  # noqa: E402
from app.universal.cinematic_skill import engine  # noqa: E402
from app.universal.cinematic_skill.prep_assets import textures  # noqa: E402
from app.universal.cinematic_skill_builder import (  # noqa: E402
    SCENE_SPACING, CinematicSkillFilmBuilder, CinematicSkillShot,
)
from app.universal.cinematic_skill_timing import (  # noqa: E402
    CinematicLineCue, CinematicSkillNarrationDoc,
)

FPS = 30
W, H = 160, 90
THEMES = ("illustrative", "map", "timeline", "diagram", "evidence", "environment")
PRESETS = ("map_wide", "timeline_wide", "environment_wide", "standard", "diagram_focus", "evidence_detail")
SPEECH = [3.0, 2.4, 3.1, 3.6, 2.8, 3.3]
PAUSES = [0.9, 2.0, 0.5, 1.7, 0.8, 1.2]
LEAD_IN = 0.5
TEXT = [
    "Neptune is the farthest planet from the Sun.", "Why does it look so blue?",
    "Its orbit takes one hundred sixty five years.", "A map shows how far it is.",
    "In 1846 astronomers found it with mathematics.", "The data shows winds faster than any planet.",
]


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    root = tmp_path_factory.mktemp("film")
    cues, t = [], LEAD_IN
    for i, (text, speech, pause) in enumerate(zip(TEXT, SPEECH, PAUSES), 1):
        cues.append(CinematicLineCue(i, t, t + speech, text))
        t += speech + pause
    doc = CinematicSkillNarrationDoc(root, cues, duration_seconds=t)
    doc.prep.mkdir(parents=True, exist_ok=True)
    textures(doc.prep)
    shots = [
        CinematicSkillShot(i + 1, kind="motion", procedural_theme=THEMES[i], camera_preset=PRESETS[i])
        for i in range(len(TEXT))
    ]
    film = CinematicSkillFilmBuilder().build(doc, shots, look="studio", fps=FPS)
    renderer = engine.Renderer(film, width=W, height=H, doc=doc)
    return doc, film, renderer


def _luma(frame):
    rgb = frame[..., :3].astype(np.float32)
    return rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114


def test_no_sampled_frame_is_washed_out_on_the_light_studio_board(rendered):
    doc, film, renderer = rendered
    # Skip the engine's own 0.9 s fade-in and 2.2 s fade-out, which are intentional.
    worst = []
    for k in range(int(film.duration * 4)):
        t = k / 4
        frame = renderer.frame(int(t * FPS))
        p10 = float(np.percentile(_luma(frame), 10))
        worst.append((p10, t))
    assert max(worst)[0] < WASHED_OUT_MIN_YLOW, f"washed-out frame at t={max(worst)[1]:.2f}s"


def test_scene_edges_never_show_bare_board_at_the_widest_zoom(rendered):
    doc, film, renderer = rendered
    cues = list(doc.lines.values())
    for i, cue in enumerate(cues):
        nxt = cues[i + 1].start_seconds if i + 1 < len(cues) else doc.duration
        for t in (cue.start_seconds + 1.0, (cue.end_seconds + nxt) / 2):  # speech and pause
            luma = _luma(renderer.frame(int(t * FPS)))
            # Check each side separately: thin bare-board strips at one edge must
            # not be diluted by the other three dark sides.
            sides = {
                "top": luma[:2], "bottom": luma[-2:], "left": luma[:, :3], "right": luma[:, -3:],
            }
            for name, strip in sides.items():
                assert float(strip.mean()) < 70, (
                    f"bare board on {name} edge, scene {i + 1}, t={t:.2f}s"
                )


def test_consecutive_scenes_look_different(rendered):
    doc, film, renderer = rendered
    mids = [
        _luma(renderer.frame(int((c.start_seconds + 1.6) * FPS)))
        for c in doc.lines.values()
    ]
    diffs = [float(np.abs(a - b).mean()) for a, b in zip(mids, mids[1:])]
    assert min(diffs) > 1.0, diffs


def test_engine_contract_matches_builder_constants():
    assert engine.ProceduralScene.HALF_W == 2700
    assert SCENE_SPACING >= engine.ProceduralScene.HALF_W + 3840 / 2 / 0.70 + 150
    for motif in ("orbit", "route", "network", "bars", "rings", "wave", "satellite"):
        assert motif in engine.ProceduralScene.MOTIFS


def test_character_action_theme_selects_and_animates_the_stickman_fallback(tmp_path):
    scene = engine.ProceduralScene(
        theme="character_action", subject="Illustrative action", t_in=0.0,
        t_out=4.0, seed=7,
    )
    assert scene.motif == "stickman"

    film = engine.Film(duration=4.0, fps=FPS, look="studio")
    film.add(scene)
    film.shot(0.0, 0.0, 0.0, 1.0, radius=1750, strength=0.0)
    doc = CinematicSkillNarrationDoc(
        tmp_path, [CinematicLineCue(1, 0.0, 4.0, "An illustrative character walks.")],
    )
    doc.prep.mkdir(parents=True, exist_ok=True)
    textures(doc.prep)
    renderer = engine.Renderer(film, width=W, height=H, doc=doc)
    first = _luma(renderer.frame(int(1.1 * FPS)))
    later = _luma(renderer.frame(int(1.7 * FPS)))
    assert float(np.abs(first - later).mean()) > 0.15


def test_satellite_motif_animates_articulated_arrays_and_is_deterministic(tmp_path):
    scene = engine.ProceduralScene(
        theme="satellite", subject="Illustrative communications satellite",
        t_in=0.0, t_out=4.0, seed=11,
    )
    assert scene.motif == "satellite"

    film = engine.Film(duration=4.0, fps=FPS, look="studio")
    film.add(scene)
    film.shot(0.0, 0.0, 0.0, 1.0, radius=1750, strength=0.0)
    doc = CinematicSkillNarrationDoc(
        tmp_path, [CinematicLineCue(1, 0.0, 4.0, "A satellite adjusts its solar arrays.")],
    )
    doc.prep.mkdir(parents=True, exist_ok=True)
    textures(doc.prep)
    renderer = engine.Renderer(film, width=W, height=H, doc=doc)

    first = renderer.frame(int(1.1 * FPS))
    later = renderer.frame(int(1.9 * FPS))
    repeated = renderer.frame(int(1.1 * FPS))
    assert float(np.abs(_luma(first) - _luma(later)).mean()) > 0.15
    assert np.array_equal(first, repeated)


def test_every_motif_renders_a_non_blank_frame(tmp_path):
    scene_rng = {}
    for motif in engine.ProceduralScene.MOTIFS:
        scene = engine.ProceduralScene(theme="illustrative", subject="Probe", motif=motif, seed=3)
        film = engine.Film(duration=4.0, fps=FPS, look="studio")
        film.add(scene)
        film.shot(0.0, 0.0, 0.0, 1.0, radius=1750, strength=0.48)
        doc = CinematicSkillNarrationDoc(tmp_path, [CinematicLineCue(1, 0.0, 4.0, "Probe line.")])
        doc.prep.mkdir(parents=True, exist_ok=True)
        textures(doc.prep)
        frame = engine.Renderer(film, width=W, height=H, doc=doc).frame(int(2.5 * FPS))
        luma = _luma(frame)
        scene_rng[motif] = float(luma.std())
        assert luma.std() > 4.0, f"{motif} rendered a flat frame"
