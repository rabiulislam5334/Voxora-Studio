from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.audio.ffmpeg_tool import FFmpegTool
from app.core.exceptions import MediaError
from app.workers.cancel import CancelToken


# Washed-out / blank-frame detection. A frame qualifies only when even its darkest
# 10% of pixels (signalstats YLOW) are mid-grey or brighter AND it is almost
# colourless (SATAVG). Dark scenes, black fades and saturated or high-contrast
# bright content never qualify. Calibrated on a real regression render (test3.mp4):
# blank board frames had YLOW 106-143 and SATAVG <= 2.0, while content frames
# had YLOW <= 98 (only mid-fade frames approached it).
WASHED_OUT_SAMPLE_FPS = 5
WASHED_OUT_MIN_YLOW = 100.0
WASHED_OUT_MAX_SATAVG = 3.0
# Same sustained-duration rule the muxer applies to black intervals.
MAX_WASHED_OUT_SECONDS = 0.75
# The Film fades in and out of black on purpose (engine defaults: 0.9 s in, 2.2 s out).
# A black interval that touches the start (up to MAX_START_FADE_SECONDS) or the end (up to
# MAX_EDGE_FADE_SECONDS) of the video is that fade. Black anywhere else, an edge fade longer
# than its limit, or a video that is black from start to end is still a defect. The limits
# leave only a small margin over the engine's own fade lengths so a scene that failed to
# render near an edge is not mistaken for a fade.
MAX_START_FADE_SECONDS = 1.2
MAX_EDGE_FADE_SECONDS = 2.5
EDGE_TOLERANCE_SECONDS = 0.2


@dataclass(frozen=True)
class VisualAnomalyInfo:
    black_intervals: int
    max_black_duration_s: float
    freeze_intervals: int
    max_freeze_duration_s: float
    washed_out_intervals: int = 0
    max_washed_out_duration_s: float = 0.0
    washed_out_spans: tuple[tuple[float, float], ...] = ()
    black_spans: tuple[tuple[float, float], ...] = ()


_BLACK_SPAN = re.compile(
    r"black_start:([0-9]+(?:\.[0-9]+)?)\s+black_end:([0-9]+(?:\.[0-9]+)?)"
)
_BLACK_DURATION = re.compile(r"black_duration:([0-9]+(?:\.[0-9]+)?)")
_FREEZE_DURATION = re.compile(r"freeze_duration:([0-9]+(?:\.[0-9]+)?)")


_STATS_PTS_TIME = re.compile(r"pts_time:([0-9]+(?:\.[0-9]+)?)")
_STATS_VALUE = re.compile(r"lavfi\.signalstats\.(YLOW|SATAVG)=([0-9]+(?:\.[0-9]+)?)")


def parse_washed_out_stats(
    stats: str, *, sample_interval_s: float = 1.0 / WASHED_OUT_SAMPLE_FPS,
) -> tuple[tuple[float, float], ...]:
    """Return sustained (start, end) spans of washed-out frames from signalstats metadata.

    Frames missing YLOW or SATAVG never qualify; nothing is guessed.
    """
    frames: list[tuple[float, dict[str, float]]] = []
    for line in stats.splitlines():
        if line.startswith("frame:"):
            match = _STATS_PTS_TIME.search(line)
            if match:
                frames.append((float(match.group(1)), {}))
            continue
        match = _STATS_VALUE.search(line)
        if match and frames:
            frames[-1][1][match.group(1)] = float(match.group(2))
    spans: list[tuple[float, float]] = []
    start: Optional[float] = None
    end = 0.0
    for time_s, values in frames:
        washed = (
            "YLOW" in values and "SATAVG" in values
            and values["YLOW"] >= WASHED_OUT_MIN_YLOW
            and values["SATAVG"] <= WASHED_OUT_MAX_SATAVG
        )
        if washed:
            if start is None:
                start = time_s
            end = time_s + sample_interval_s
        elif start is not None:
            spans.append((start, end))
            start = None
    if start is not None:
        spans.append((start, end))
    return tuple(spans)


def parse_visual_anomaly_output(output: str, stats_output: str = "") -> VisualAnomalyInfo:
    """Parse FFmpeg blackdetect/freezedetect diagnostics without guessing missing values.

    ``stats_output`` is the optional signalstats metadata (stdout) used for washed-out
    detection; when omitted the washed-out fields stay at their zero defaults.
    """
    washed = parse_washed_out_stats(stats_output) if stats_output else ()
    black = [float(value) for value in _BLACK_DURATION.findall(output)]
    black_spans = tuple((float(a), float(b)) for a, b in _BLACK_SPAN.findall(output))
    frozen = [float(value) for value in _FREEZE_DURATION.findall(output)]
    return VisualAnomalyInfo(
        black_intervals=len(black),
        max_black_duration_s=max(black, default=0.0),
        freeze_intervals=len(frozen),
        max_freeze_duration_s=max(frozen, default=0.0),
        washed_out_intervals=len(washed),
        max_washed_out_duration_s=max((b - a for a, b in washed), default=0.0),
        washed_out_spans=washed,
        black_spans=black_spans,
    )


def sustained_black_seconds(info, media_duration_s: float) -> float:
    """Longest black interval that is a defect rather than the intentional edge fade.

    A span is exempt only when it touches the start (and lasts at most
    ``MAX_START_FADE_SECONDS``) or touches the end (at most ``MAX_EDGE_FADE_SECONDS``)
    and does not cover the whole video. Everything else counts in full. When the QC
    result has no span positions, or fewer parsed spans than detected intervals (a
    parse gap), the previous strict behaviour applies: the longest interval counts.
    """
    spans = getattr(info, "black_spans", ())
    strict = float(getattr(info, "max_black_duration_s", 0.0))
    intervals = getattr(info, "black_intervals", len(spans))
    if not spans or len(spans) < intervals:
        return strict
    longest = 0.0
    for start, end in spans:
        length = max(0.0, end - start)
        at_start = start <= EDGE_TOLERANCE_SECONDS
        at_end = end >= media_duration_s - EDGE_TOLERANCE_SECONDS
        whole_video = at_start and at_end
        exempt = (
            not whole_video
            and ((at_start and length <= MAX_START_FADE_SECONDS)
                 or (at_end and length <= MAX_EDGE_FADE_SECONDS))
        )
        if not exempt:
            longest = max(longest, length)
    return longest


def inspect_visual_anomalies(
    ffmpeg: FFmpegTool,
    path: Path,
    *,
    cancel: Optional[CancelToken] = None,
    detect_washed_out: bool = True,
) -> VisualAnomalyInfo:
    """Run CPU-only FFmpeg visual QC filters and return sustained black, freeze and
    washed-out/blank intervals. One decode pass; signalstats samples at 5 fps."""
    path = Path(path)
    if not path.is_file():
        raise MediaError(f"File not found: {path}")
    chain = "blackdetect=d=0.5:pix_th=0.10,freezedetect=n=-50dB:d=2.0"
    if detect_washed_out:
        chain += f",fps={WASHED_OUT_SAMPLE_FPS},signalstats,metadata=mode=print:file=-"
    args = [
        str(ffmpeg.require()), "-hide_banner", "-nostats", "-loglevel", "info",
        "-nostdin", "-i", str(path),
        "-vf", chain,
        "-an", "-f", "null", "-",
    ]
    stdout, stderr = ffmpeg._run_probe_capture(
        args, path=path, operation="inspect black, frozen and washed-out frames in",
        timeout=3600.0, cancel=cancel,
    )
    return parse_visual_anomaly_output(
        stderr.decode("utf-8", errors="replace"),
        stdout.decode("utf-8", errors="replace") if detect_washed_out else "",
    )
