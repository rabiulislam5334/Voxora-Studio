from pathlib import Path

from app.audio.visual_qc import inspect_visual_anomalies, parse_visual_anomaly_output


def test_parse_visual_anomaly_output_reports_black_and_freeze_durations():
    result = parse_visual_anomaly_output(
        "[blackdetect] black_start:1 black_end:2.25 black_duration:1.25 "
        "[freezedetect] freeze_start:3 freeze_duration:6.5 freeze_end:9.5"
    )

    assert result.black_intervals == 1
    assert result.max_black_duration_s == 1.25
    assert result.freeze_intervals == 1
    assert result.max_freeze_duration_s == 6.5


def test_parse_visual_anomaly_output_handles_clean_video():
    result = parse_visual_anomaly_output("frame=100 fps=25")

    assert result.black_intervals == 0
    assert result.max_black_duration_s == 0.0
    assert result.freeze_intervals == 0
    assert result.max_freeze_duration_s == 0.0


def test_inspect_visual_anomalies_runs_cpu_filters_and_returns_diagnostics(tmp_path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")

    class FakeFFmpeg:
        def require(self):
            return Path("ffmpeg")

        def _run_probe_capture(self, args, **kwargs):
            assert "-vf" in args
            filters = args[args.index("-vf") + 1]
            assert "blackdetect=" in filters
            assert "freezedetect=" in filters
            assert args[-3:] == ["-f", "null", "-"]
            return b"", b"[blackdetect] black_duration:0.9"

    result = inspect_visual_anomalies(FakeFFmpeg(), video)

    assert result.black_intervals == 1
    assert result.max_black_duration_s == 0.9


# ---------------------------------------------------------------------------
# VXP-10: sustained washed-out / blank frame detection
# ---------------------------------------------------------------------------
import csv  # noqa: E402
import os  # noqa: E402
import subprocess  # noqa: E402

import pytest  # noqa: E402

from app.audio.visual_qc import (  # noqa: E402
    MAX_WASHED_OUT_SECONDS,
    WASHED_OUT_MAX_SATAVG,
    WASHED_OUT_MIN_YLOW,
    parse_washed_out_stats,
)

FIXTURE = Path(__file__).parent / "fixtures" / "test3_signalstats_5fps.csv"


def _stats_text(frames):
    """Render (t, YLOW, SATAVG) tuples the way ffmpeg's metadata filter prints them."""
    lines = []
    for index, (t, ylow, sat) in enumerate(frames):
        lines.append(f"frame:{index}   pts:{index}    pts_time:{t}")
        lines.append(f"lavfi.signalstats.YLOW={ylow}")
        lines.append(f"lavfi.signalstats.SATAVG={sat}")
    return "\n".join(lines)


def test_washed_out_thresholds_are_conservative_and_documented():
    assert WASHED_OUT_MIN_YLOW == 100.0
    assert WASHED_OUT_MAX_SATAVG == 3.0
    assert MAX_WASHED_OUT_SECONDS == 0.75


def test_washed_out_threshold_boundaries_are_inclusive_for_blank_and_exclusive_for_content():
    flat = parse_washed_out_stats(_stats_text([(0.0, 100.0, 3.0)]))
    assert flat == ((0.0, pytest.approx(0.2)),)
    assert parse_washed_out_stats(_stats_text([(0.0, 99.9, 1.0)])) == ()     # darker content
    assert parse_washed_out_stats(_stats_text([(0.0, 140.0, 3.1)])) == ()    # coloured content


def test_dark_black_and_saturated_bright_frames_are_never_washed_out():
    frames = [
        (0.0, 4.0, 0.0),      # black fade
        (0.2, 16.0, 1.0),     # dark low-saturation scene (tail of test3)
        (0.4, 25.0, 4.0),     # dark navy graphic
        (0.6, 98.0, 0.8),     # brightest *content* frame seen in test3 (mid-fade)
        (0.8, 150.0, 40.0),   # bright but saturated (e.g. a photo)
    ]
    assert parse_washed_out_stats(_stats_text(frames)) == ()


def test_missing_stat_fields_are_not_guessed():
    text = "frame:0   pts:0    pts_time:0.0\nlavfi.signalstats.YLOW=140\n"
    assert parse_washed_out_stats(text) == ()
    assert parse_washed_out_stats("") == ()


def test_consecutive_washed_out_samples_merge_into_one_span_and_gaps_split_them():
    frames = [(0.0, 20, 1), (0.2, 120, 1), (0.4, 125, 1), (0.6, 130, 1), (0.8, 20, 1),
              (1.0, 118, 2), (1.2, 20, 1)]
    spans = parse_washed_out_stats(_stats_text(frames))
    assert spans == ((0.2, pytest.approx(0.8)), (1.0, pytest.approx(1.2)))


def test_trailing_washed_out_run_is_closed_at_end_of_stream():
    spans = parse_washed_out_stats(_stats_text([(0.0, 20, 1), (0.2, 120, 1), (0.4, 120, 1)]))
    assert spans == ((0.2, pytest.approx(0.6)),)


def test_parse_visual_anomaly_output_without_stats_keeps_legacy_zero_defaults():
    result = parse_visual_anomaly_output("[blackdetect] black_duration:1.0")
    assert result.washed_out_intervals == 0
    assert result.max_washed_out_duration_s == 0.0
    assert result.washed_out_spans == ()


def test_parse_visual_anomaly_output_combines_black_and_washed_out():
    stats = _stats_text([(0.0, 120, 1), (0.2, 120, 1), (0.4, 120, 1), (0.6, 120, 1)])
    result = parse_visual_anomaly_output("[blackdetect] black_duration:0.9", stats)
    assert result.max_black_duration_s == 0.9
    assert result.washed_out_intervals == 1
    assert result.max_washed_out_duration_s == pytest.approx(0.8)


def test_inspect_adds_signalstats_pass_and_reads_stats_from_stdout(tmp_path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    seen = {}

    class FakeFFmpeg:
        def require(self):
            return Path("ffmpeg")

        def _run_probe_capture(self, args, **kwargs):
            seen["filters"] = args[args.index("-vf") + 1]
            stats = _stats_text([(1.0, 130, 1), (1.2, 130, 1), (1.4, 130, 1), (1.6, 130, 1)])
            return stats.encode(), b"[blackdetect] black_duration:0.6"

    result = inspect_visual_anomalies(FakeFFmpeg(), video)

    assert "signalstats" in seen["filters"] and "fps=5" in seen["filters"]
    assert seen["filters"].index("blackdetect") < seen["filters"].index("signalstats")
    assert result.max_black_duration_s == 0.6
    assert result.washed_out_spans == ((1.0, pytest.approx(1.8)),)


def test_inspect_can_skip_the_washed_out_pass(tmp_path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")

    class FakeFFmpeg:
        def require(self):
            return Path("ffmpeg")

        def _run_probe_capture(self, args, **kwargs):
            assert "signalstats" not in args[args.index("-vf") + 1]
            return b"ignored", b""

    assert inspect_visual_anomalies(FakeFFmpeg(), video, detect_washed_out=False).washed_out_spans == ()


def _fixture_frames():
    rows = [r for r in csv.reader(l for l in FIXTURE.read_text().splitlines() if not l.startswith("#"))]
    return [(float(t), float(y), float(s)) for t, y, s in rows[1:]]


def test_thresholds_against_the_supplied_test3_render_fixture():
    """Calibration data sampled from the supplied regression render test3.mp4."""
    frames = _fixture_frames()
    assert len(frames) == 222
    spans = parse_washed_out_stats(_stats_text(frames))
    durations = [round(b - a, 1) for a, b in spans]
    assert len(spans) == 9
    assert sum(durations) == pytest.approx(12.0, abs=0.01)
    assert max(durations) == pytest.approx(2.0, abs=0.01)
    assert spans[1] == (pytest.approx(6.8), pytest.approx(8.8))
    # The gate would have rejected test3 (>0.75 s) while ignoring blips below it.
    assert [d for d in durations if d > MAX_WASHED_OUT_SECONDS] != []
    # Margin check: every frame outside a span stays below the YLOW threshold
    # or is coloured, so no content frame is anywhere near a false positive.
    inside = {t for a, b in spans for t, *_ in frames if a - 1e-6 <= t < b - 1e-6}
    content = [(y, s) for t, y, s in frames if t not in inside]
    assert max(y for y, _s in content) <= 98.0
    assert max(y for y, _s in content) < WASHED_OUT_MIN_YLOW


@pytest.mark.skipif(
    not os.environ.get("VOXORA_TEST3_MP4"),
    reason="set VOXORA_TEST3_MP4 to the supplied regression render to run the end-to-end check",
)
def test_real_test3_render_is_rejected_end_to_end(real_ffmpeg):
    result = inspect_visual_anomalies(real_ffmpeg, Path(os.environ["VOXORA_TEST3_MP4"]))
    assert result.black_intervals == 0 and result.freeze_intervals == 0  # old QC passed it
    assert result.washed_out_intervals == 9
    assert result.max_washed_out_duration_s > MAX_WASHED_OUT_SECONDS


_SIZE = "s=160x90:r=10:d=2"


def _lavfi_clip(ffmpeg, path, source):
    subprocess.run(
        [str(ffmpeg.require()), "-v", "error", "-y", "-f", "lavfi",
         "-i", source, "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )
    return path


@pytest.mark.parametrize(("name", "source", "washed"), [
    ("blank_light_grey", f"color=c=0xB4B4B4:{_SIZE}", True),
    ("blank_off_white", f"color=c=0xE6E6E6:{_SIZE}", True),
    ("dark_navy", f"color=c=0x070D19:{_SIZE}", False),
    ("mid_dark_grey", f"color=c=0x303030:{_SIZE}", False),
    ("saturated_bright_orange", f"color=c=0xFFB000:{_SIZE}", False),
    ("black", f"color=c=black:{_SIZE}", False),
    ("high_contrast_black_white", f"nullsrc=s=160x90:r=10:d=2,geq=lum='if(lt(X,W/2),16,235)':cb=128:cr=128", False),
])
def test_real_ffmpeg_flags_only_sustained_blank_light_frames(real_ffmpeg, tmp_path, name, source, washed):
    clip = _lavfi_clip(real_ffmpeg, tmp_path / f"{name}.mp4", source)
    result = inspect_visual_anomalies(real_ffmpeg, clip)
    if washed:
        assert result.max_washed_out_duration_s > MAX_WASHED_OUT_SECONDS
        assert result.washed_out_intervals == 1
    else:
        assert result.washed_out_intervals == 0
        assert result.max_washed_out_duration_s == 0.0


# ---------------------------------------------------------------------------
# VXP-10: the Film's intentional fade-in/out must not trip the black gate
# ---------------------------------------------------------------------------
from types import SimpleNamespace  # noqa: E402

from app.audio.visual_qc import (  # noqa: E402
    EDGE_TOLERANCE_SECONDS,
    MAX_EDGE_FADE_SECONDS,
    MAX_START_FADE_SECONDS,
    sustained_black_seconds,
)

_BLACK_TEXT = (
    "[blackdetect @ 0x1] black_start:52.8 black_end:54.2 black_duration:1.4\n"
    "[blackdetect @ 0x1] black_start:0 black_end:0.6 black_duration:0.6"
)


def _info(*spans):
    return SimpleNamespace(
        black_spans=tuple(spans),
        black_intervals=len(spans),
        max_black_duration_s=max((b - a for a, b in spans), default=0.0),
    )


def test_blackdetect_spans_are_parsed_with_positions():
    result = parse_visual_anomaly_output(_BLACK_TEXT)
    assert result.black_spans == ((52.8, 54.2), (0.0, 0.6))
    assert result.black_intervals == 2 and result.max_black_duration_s == 1.4


def test_end_fade_to_black_up_to_the_limit_is_not_a_defect():
    assert sustained_black_seconds(_info((52.8, 54.2)), 54.2) == 0.0
    assert sustained_black_seconds(_info((54.2 - MAX_EDGE_FADE_SECONDS, 54.2)), 54.2) == 0.0


def test_start_fade_in_from_black_is_not_a_defect():
    assert sustained_black_seconds(_info((0.0, 0.9)), 54.2) == 0.0
    assert sustained_black_seconds(_info((EDGE_TOLERANCE_SECONDS, 1.0)), 54.2) == 0.0


def test_interior_black_is_still_a_defect_even_when_an_end_fade_is_present():
    longest = sustained_black_seconds(_info((20.0, 21.1), (52.8, 54.2)), 54.2)
    assert longest == pytest.approx(1.1)


def test_edge_black_longer_than_the_fade_limit_is_still_a_defect():
    assert sustained_black_seconds(_info((50.0, 54.2)), 54.2) == pytest.approx(4.2)
    assert sustained_black_seconds(_info((0.0, 3.0)), 54.2) == pytest.approx(3.0)


def test_black_that_merely_ends_near_but_not_at_the_edge_is_not_exempt():
    # ends 0.5 s before the end of the video: not the closing fade.
    assert sustained_black_seconds(_info((52.0, 53.7)), 54.2) == pytest.approx(1.7)


def test_black_start_longer_than_the_engines_fade_in_is_a_defect():
    # fade-in is 0.9 s; a first scene stuck black for 2.4 s must not pass as a fade.
    assert MAX_START_FADE_SECONDS < MAX_EDGE_FADE_SECONDS
    assert sustained_black_seconds(_info((0.0, 1.2)), 54.2) == 0.0
    assert sustained_black_seconds(_info((0.0, 2.4)), 54.2) == pytest.approx(2.4)
    assert sustained_black_seconds(_info((0.1, 1.5)), 54.2) == pytest.approx(1.4)


def test_a_video_that_is_black_from_start_to_end_is_always_a_defect():
    assert sustained_black_seconds(_info((0.0, 2.0)), 2.0) == pytest.approx(2.0)
    assert sustained_black_seconds(_info((0.0, 1.1)), 1.1) == pytest.approx(1.1)
    assert sustained_black_seconds(_info((0.05, 2.45)), 2.5) == pytest.approx(2.4)


def test_unparsed_black_intervals_fall_back_to_the_strict_rule():
    # 2 intervals detected but only 1 span parsed: do not silently ignore the other.
    gap = SimpleNamespace(black_spans=((52.8, 54.2),), black_intervals=2, max_black_duration_s=1.4)
    assert sustained_black_seconds(gap, 54.2) == pytest.approx(1.4)


def test_results_without_span_positions_keep_the_original_rule():
    legacy = SimpleNamespace(max_black_duration_s=1.2)
    assert sustained_black_seconds(legacy, 54.2) == 1.2
    assert sustained_black_seconds(SimpleNamespace(), 54.2) == 0.0


def _concat_clip(ffmpeg, path, parts):
    """parts: [(colour, seconds)] concatenated into one clip."""
    inputs, labels = [], []
    for k, (colour, seconds) in enumerate(parts):
        inputs += ["-f", "lavfi", "-i", f"color=c={colour}:s=160x90:r=10:d={seconds}"]
        labels.append(f"[{k}:v]")
    graph = "".join(labels) + f"concat=n={len(parts)}:v=1:a=0,format=yuv420p[v]"
    subprocess.run([str(ffmpeg.require()), "-v", "error", "-y", *inputs,
                    "-filter_complex", graph, "-map", "[v]", str(path)], check=True)
    return path


def test_real_ffmpeg_end_fade_is_exempt_but_interior_black_is_not(real_ffmpeg, tmp_path):
    body = "0x303060"
    tail = _concat_clip(real_ffmpeg, tmp_path / "tail.mp4", [(body, 4), ("black", 1.5)])
    result = inspect_visual_anomalies(real_ffmpeg, tail)
    assert result.black_intervals == 1 and result.max_black_duration_s > 1.0
    assert sustained_black_seconds(result, 5.5) == 0.0

    middle = _concat_clip(real_ffmpeg, tmp_path / "middle.mp4",
                          [(body, 2), ("black", 1.5), (body, 2)])
    result = inspect_visual_anomalies(real_ffmpeg, middle)
    assert sustained_black_seconds(result, 5.5) > 0.75

    head = _concat_clip(real_ffmpeg, tmp_path / "head.mp4", [("black", 0.9), (body, 4)])
    assert sustained_black_seconds(inspect_visual_anomalies(real_ffmpeg, head), 4.9) == 0.0
