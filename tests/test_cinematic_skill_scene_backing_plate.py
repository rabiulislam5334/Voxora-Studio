"""Regression: still/card scenes must never expose the bare light board.

Root cause (Auto Produce "sustained blank or washed-out frames ... part of the
timeline has no scene visual"): only ``ProceduralScene`` drew an opaque backdrop.
Prints, cards, titles and counters sat directly on the look's board, which on the
default light ``studio`` board is bright and colourless. At every procedural -> still
cut the first frames (Print drop-in starts at alpha 0) showed bare board, and any
desaturated still left the whole scene washed out. ``ScenePlate`` now gives every
non-procedural scene an opaque backdrop for its full narration interval.

Real Skia engine, low resolution. Skipped where the optional runtime is absent.
"""
from __future__ import annotations

import shutil
import subprocess

import pytest

pytest.importorskip("skia")
np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")

from app.audio.visual_qc import (  # noqa: E402
    MAX_WASHED_OUT_SECONDS, WASHED_OUT_MIN_YLOW, parse_visual_anomaly_output,
)
from app.universal.cinematic_skill import engine  # noqa: E402
from app.universal.cinematic_skill.prep_assets import textures  # noqa: E402
from app.universal.cinematic_skill_builder import (  # noqa: E402
    CinematicSkillFilmBuilder, CinematicSkillShot,
)
from app.universal.cinematic_skill_timing import (  # noqa: E402
    CinematicLineCue, CinematicSkillNarrationDoc,
)

FPS = 30
W, H = 160, 90
N = 10
# The reported run: these Director shots had no verified still (procedural fallback).
NO_STILL = {1, 2, 4, 5, 9, 10}
SPEECH = 2.4
PAUSES = [0.4, 0.3, 0.8, 0.2, 0.5, 0.9, 0.3, 0.6, 0.4, 0.3]


def _luma(frame):
    rgb = frame[..., :3].astype(np.float32)
    return rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114


def _grey_still(path, level):
    """Desaturated documentary-style still: the worst case for the QC detector."""
    Image.fromarray(np.full((360, 640, 3), level, np.uint8)).save(path)


@pytest.fixture(scope="module")
def mixed(tmp_path_factory):
    root = tmp_path_factory.mktemp("plate")
    cues, t = [], 0.5
    for i in range(N):
        cues.append(CinematicLineCue(i + 1, t, t + SPEECH, f"Scene {i + 1} narration."))
        t += SPEECH + PAUSES[i]
    doc = CinematicSkillNarrationDoc(root, cues, duration_seconds=t)
    doc.prep.mkdir(parents=True, exist_ok=True)
    textures(doc.prep)
    shots = []
    for i in range(N):
        n = i + 1
        if n in NO_STILL:
            shots.append(CinematicSkillShot(n, kind="motion", procedural_theme="illustrative"))
        else:
            path = root / f"still{n}.png"
            _grey_still(path, 150)
            shots.append(CinematicSkillShot(n, kind="image", image_path=str(path), title=f"S{n}"))
    film = CinematicSkillFilmBuilder().build(doc, shots, look="studio", fps=FPS)
    return doc, film, engine.Renderer(film, width=W, height=H, doc=doc)


def test_every_timeline_interval_has_an_opaque_scene_backdrop(mixed):
    doc, film, _ = mixed
    cues = list(doc.lines.values())
    backdrops = sorted(
        (i for i in film.items if isinstance(i, (engine.ScenePlate, engine.ProceduralScene))),
        key=lambda i: i.t_in,
    )
    assert len(backdrops) == len(cues), "each scene must own exactly one backdrop"
    assert backdrops[0].t_in == 0.0, "lead-in silence must be covered"
    for prev, nxt in zip(backdrops, backdrops[1:]):
        assert nxt.t_in <= prev.t_out + 1e-6, f"gap between {prev.t_out} and {nxt.t_in}"
    assert backdrops[-1].t_out >= doc.duration - 1e-6


def test_scene_plate_follows_the_scene_not_the_look():
    plate = engine.ScenePlate(x=6000.0, y=0.0, t_in=3.0, t_out=7.0)
    assert plate.z < 0 and plate.fade(5.0) == 1.0
    assert plate.box.width() >= 2 * engine.ProceduralScene.HALF_W
    assert plate.box.centerX() == pytest.approx(6000.0)


def test_no_frame_is_washed_out_across_procedural_to_still_cuts(mixed):
    doc, film, renderer = mixed
    cues = list(doc.lines.values())
    worst = (0.0, 0.0)
    # Every frame of the first 0.5 s after each scene start (the cut + Print drop-in),
    # plus a 5 fps sweep of the whole film (what the final-MP4 QC samples).
    times = [c.start_seconds + k / FPS for c in cues for k in range(-1, 15)]
    times += [k / 5 for k in range(int(film.duration * 5))]
    for t in times:
        frame = renderer.frame(min(int(t * FPS), int(film.duration * FPS) - 1))
        p10 = float(np.percentile(_luma(frame), 10))
        worst = max(worst, (p10, t))
    assert worst[0] < WASHED_OUT_MIN_YLOW, f"washed-out frame at t={worst[1]:.2f}s"


def test_desaturated_still_keeps_a_dark_surround_on_the_light_board(mixed):
    doc, film, renderer = mixed
    cue = doc.lines[3]  # a still scene
    frame = renderer.frame(int((cue.start_seconds + 1.2) * FPS))
    luma = _luma(frame)
    edge = np.concatenate([luma[:3].ravel(), luma[-3:].ravel(), luma[:, :3].ravel(), luma[:, -3:].ravel()])
    assert float(edge.mean()) < 70, "bare light board around the still"


def test_reported_failure_conditions_are_still_detected():
    """The QC gate is unchanged: the reported washed spans parse and exceed the limit."""
    spans = [(8.8, 9.0), (21.4, 21.6), (31.4, 32.4)]
    lines = []
    for k in range(int(35 * 5)):
        t = k / 5
        washed = any(a <= t < b - 1e-6 for a, b in spans)
        lines += [f"frame:{k} pts:{k} pts_time:{t:.1f}",
                  f"lavfi.signalstats.YLOW={150 if washed else 20}",
                  f"lavfi.signalstats.SATAVG={1.5 if washed else 30}"]
    info = parse_visual_anomaly_output("", "\n".join(lines))
    assert info.washed_out_intervals == 3
    assert info.max_washed_out_duration_s == pytest.approx(1.0, abs=0.01)
    assert info.max_washed_out_duration_s > MAX_WASHED_OUT_SECONDS


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_encoded_final_video_passes_washed_out_qc(mixed, real_ffmpeg, tmp_path):
    """Final composition: encode the real frames and run the production QC filters."""
    doc, film, renderer = mixed
    out = tmp_path / "silent.mp4"
    proc = subprocess.Popen(
        [str(real_ffmpeg.require()), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba",
         "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-pix_fmt", "yuv420p", str(out)],
        stdin=subprocess.PIPE,
    )
    for k in range(int(film.duration * FPS)):
        proc.stdin.write(np.ascontiguousarray(renderer.frame(k)[..., :4]).tobytes())
    proc.stdin.close()
    assert proc.wait() == 0
    from app.audio.visual_qc import inspect_visual_anomalies
    info = inspect_visual_anomalies(real_ffmpeg, out)
    assert info.max_washed_out_duration_s <= MAX_WASHED_OUT_SECONDS, info.washed_out_spans
