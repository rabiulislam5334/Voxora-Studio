"""Real-engine rendering of VXP-10.13 script scenes (skipped without skia/numpy)."""
from __future__ import annotations

import pytest

pytest.importorskip("skia")
np = pytest.importorskip("numpy")

from app.universal.cinematic_skill import engine  # noqa: E402
from app.universal.cinematic_skill.prep_assets import textures  # noqa: E402
from app.universal.cinematic_skill_timing import (  # noqa: E402
    CinematicLineCue, CinematicSkillNarrationDoc,
)

FPS = 30
W, H = 384, 216  # 0.1 px per world unit at zoom 1


def item(label="", text="", reveal=1.0, **extra):
    return {"label": label, "text": text, "reveal": reveal, **extra}


SAMPLES = {
    "timeline": [item("Neptune was found", "1846", 1.0), item("Voyager 2 flew past", "1989", 1.6),
                 item("we saw more", "2011", 2.2)],
    "stats": [item("years", "165", 1.0, number=165.0, animate=True, value=165.0),
              item("known moons", "14", 1.4, number=14.0, animate=True, value=14.0)],
    "compare": [item("Triton", "2,700", 1.0, value=2700.0), item("Pluto", "2,376", 1.4, value=2376.0)],
    "terms": [item("Neptune", "", 1.0), item("Sun", "", 1.4), item("Triton", "", 1.8),
              item("Earth", "", 2.2), item("Mars", "", 2.6)],
    "journey": [item("Voyager 2", "", 1.0), item("Earth", "", 1.5), item("Jupiter", "", 2.0),
                item("Saturn", "", 2.5), item("Neptune", "", 3.0)],
    "steps": [item("measure the orbit", "", 1.0), item("compute the pull", "", 1.6),
              item("predict the position", "", 2.2)],
}


@pytest.fixture(scope="module")
def doc(tmp_path_factory):
    root = tmp_path_factory.mktemp("scene")
    document = CinematicSkillNarrationDoc(root, [CinematicLineCue(1, 0.0, 6.0, "Probe line.")])
    document.prep.mkdir(parents=True, exist_ok=True)
    textures(document.prep)
    return document


def frame_at(doc, layout, items, t, *, zoom=1.0, accent=0, look="studio"):
    film = engine.Film(duration=6.0, fps=FPS, look=look)
    film.add(engine.ScriptScene(layout, items, t_in=0.0, t_out=6.0, seed=2, accent=accent))
    film.shot(0.0, 0.0, 0.0, zoom, radius=1750, strength=0.0)
    arr = engine.Renderer(film, width=W, height=H, doc=doc).frame(int(t * FPS))
    rgb = arr[..., :3].astype(np.float32)
    return rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114


@pytest.mark.parametrize("layout", sorted(SAMPLES))
def test_content_is_hidden_until_its_reveal_and_visible_after(doc, layout):
    items = SAMPLES[layout]
    before = frame_at(doc, layout, items, 0.8)
    after = frame_at(doc, layout, items, 4.6)
    assert (before > 150).sum() < 40                      # nothing of the script content yet
    assert (after > 150).sum() > 120                      # text and graphics drawn
    assert float(np.abs(after - before).mean()) > 1.0


@pytest.mark.parametrize("layout", sorted(SAMPLES))
def test_nothing_bright_touches_the_frame_edge_at_the_tightest_camera_zoom(doc, layout):
    # evidence_detail uses zoom 1.22; content must stay inside the safe area there.
    frame = frame_at(doc, layout, SAMPLES[layout], 4.6, zoom=1.22)
    edge = int(0.04 * W)
    strips = (frame[:edge], frame[-edge:], frame[:, :edge], frame[:, -edge:])
    assert all(float(s.max()) < 150 for s in strips), f"{layout} clips at the frame edge"


@pytest.mark.parametrize("layout", sorted(SAMPLES))
def test_nothing_is_clipped_or_washed_out_on_the_light_studio_board(doc, layout):
    frame = frame_at(doc, layout, SAMPLES[layout], 4.6, look="studio")
    assert float(np.percentile(frame, 10)) < 100        # same rule as the washed-out QC


def test_compare_bar_heights_are_proportional_to_the_extracted_values(doc):
    items = [item("A", "100", 0.5, value=100.0), item("B", "50", 0.5, value=50.0)]
    frame = frame_at(doc, "compare", items, 4.0)
    base_row = int(H / 2 + 400 * H / 2160)               # baseline y=400 world units

    def bar_height(world_x):
        col = int(W / 2 + world_x * W / 3840)
        height = 0
        for row in range(base_row - 2, 0, -1):
            if frame[row, col - 3:col + 4].mean() < 70:
                break
            height += 1
        return height

    tall, short = bar_height(-350), bar_height(350)
    assert tall > 60 and short > 20
    assert tall / short == pytest.approx(2.0, rel=0.12)


def drawn_text(doc, monkeypatch, layout, items, t):
    """Strings the engine actually draws for one frame (semantic, not pixel-based)."""
    seen = []
    real = engine.draw_text

    def spy(canvas, res, text, *args, **kwargs):
        seen.append(text)
        return real(canvas, res, text, *args, **kwargs)

    monkeypatch.setattr(engine, "draw_text", spy)
    frame_at(doc, layout, items, t)
    monkeypatch.setattr(engine, "draw_text", real)
    return seen


def test_stats_count_up_runs_monotonically_to_the_exact_script_value(doc, monkeypatch):
    items = [item("years", "165", 1.0, number=165.0, animate=True, value=165.0)]
    values = []
    for t in (1.2, 1.5, 1.8, 2.1, 3.0, 4.0):
        numbers = [x for x in drawn_text(doc, monkeypatch, "stats", items, t) if x[:1].isdigit()]
        assert len(numbers) == 1
        values.append(int(numbers[0].replace(",", "")))
    assert values == sorted(values) and values[0] < values[2] < 165
    assert values[-2:] == [165, 165]                      # settles on the spoken value
    assert "years" in drawn_text(doc, monkeypatch, "stats", items, 3.0)


def test_nothing_is_drawn_before_an_items_reveal_time(doc, monkeypatch):
    items = [item("years", "165", 2.0, number=165.0, animate=True, value=165.0)]
    assert [t for t in drawn_text(doc, monkeypatch, "stats", items, 1.5)
            if t not in ("ILLUSTRATIVE",)] == []


def test_count_up_keeps_prefix_suffix_decimals_and_grouping(doc, monkeypatch):
    items = [item("raised", "$2.5 billion", 1.0, number=2.5, prefix="$", suffix=" billion",
                  decimals=1, animate=True, value=2.5e9),
             item("people", "1,200", 1.0, number=1200.0, decimals=0, animate=True, value=1200.0)]
    final = drawn_text(doc, monkeypatch, "stats", items, 4.0)
    assert "$2.5 billion" in final and "1,200" in final


def test_years_are_never_counted_up(doc, monkeypatch):
    items = [item("flyby", "1989", 1.0, animate=False, value=1989.0)]
    for t in (1.1, 1.3, 2.0):
        assert "1989" in drawn_text(doc, monkeypatch, "stats", items, t)


def test_percent_stat_draws_a_progress_bar_that_fills(doc):
    items = [item("growth", "40%", 1.0, number=40.0, suffix="%", animate=True, value=40.0)]
    early = frame_at(doc, "stats", items, 1.2)
    full = frame_at(doc, "stats", items, 4.0)
    bar_rows = slice(int(H / 2 + 560 * H / 2160), int(H / 2 + 596 * H / 2160))
    assert (full[bar_rows] > 120).sum() > (early[bar_rows] > 120).sum() + 20


def test_accents_change_colour_but_not_layout(doc):
    a = frame_at(doc, "timeline", SAMPLES["timeline"], 4.6, accent=0)
    b = frame_at(doc, "timeline", SAMPLES["timeline"], 4.6, accent=1)
    assert float(np.abs((a > 150) ^ (b > 150)).mean()) < 0.01   # same text/graphics footprint


def test_invalid_layouts_and_empty_items_are_rejected():
    with pytest.raises(ValueError, match="unknown script scene layout"):
        engine.ScriptScene("globe", SAMPLES["stats"])
    with pytest.raises(ValueError, match="needs at least one item"):
        engine.ScriptScene("stats", [])


def test_script_scene_reuses_the_procedural_backdrop_contract():
    scene = engine.ScriptScene("stats", SAMPLES["stats"], x=6000.0)
    assert engine.ProceduralScene.HALF_W == 2700 and scene.box.width() == 5400
    assert scene.motif == "stats" and scene.layout == "stats"
