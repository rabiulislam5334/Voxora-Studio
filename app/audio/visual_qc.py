from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.audio.ffmpeg_tool import FFmpegTool
from app.core.exceptions import MediaError
from app.workers.cancel import CancelToken


@dataclass(frozen=True)
class VisualAnomalyInfo:
    black_intervals: int
    max_black_duration_s: float
    freeze_intervals: int
    max_freeze_duration_s: float


_BLACK_DURATION = re.compile(r"black_duration:([0-9]+(?:\\.[0-9]+)?)")
_FREEZE_DURATION = re.compile(r"freeze_duration:([0-9]+(?:\\.[0-9]+)?)")


def parse_visual_anomaly_output(output: str) -> VisualAnomalyInfo:
    """Parse FFmpeg blackdetect/freezedetect diagnostics without guessing missing values."""
    black = [float(value) for value in _BLACK_DURATION.findall(output)]
    frozen = [float(value) for value in _FREEZE_DURATION.findall(output)]
    return VisualAnomalyInfo(
        black_intervals=len(black),
        max_black_duration_s=max(black, default=0.0),
        freeze_intervals=len(frozen),
        max_freeze_duration_s=max(frozen, default=0.0),
    )


def inspect_visual_anomalies(
    ffmpeg: FFmpegTool,
    path: Path,
    *,
    cancel: Optional[CancelToken] = None,
) -> VisualAnomalyInfo:
    """Run CPU-only FFmpeg visual QC filters and return sustained black/freeze intervals."""
    path = Path(path)
    if not path.is_file():
        raise MediaError(f"File not found: {path}")
    args = [
        str(ffmpeg.require()), "-hide_banner", "-nostats", "-loglevel", "info",
        "-nostdin", "-i", str(path),
        "-vf", "blackdetect=d=0.5:pix_th=0.10,freezedetect=n=-50dB:d=2.0",
        "-an", "-f", "null", "-",
    ]
    _stdout, stderr = ffmpeg._run_probe_capture(
        args, path=path, operation="inspect black and frozen frames in",
        timeout=3600.0, cancel=cancel,
    )
    return parse_visual_anomaly_output(stderr.decode("utf-8", errors="replace"))
