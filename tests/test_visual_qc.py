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
