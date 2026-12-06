"""Script-first caption sidecars (SRT + WebVTT) for Auto Produce.

Rules this module enforces:

* The supplied **script text** is the only caption text source. Cue text is
  rebuilt from the script's own whitespace-separated tokens; the aligner's
  recognised words are never used as text.
* The supplied **narration** is the timing master. Cue boundaries come from
  measured word cues of the existing alignment stage. No word position is
  interpolated; a line without word-level cues becomes a single line-level cue
  and is flagged.
* Nothing is written into a ``.voxora`` project. Outputs are sidecars with a
  ``format_version`` (see CR-0.4-05, proposed): ``.srt``, ``.vtt`` and
  ``.captions.json`` (timing provenance, QC result, burn-in capability).
* QC re-parses the *serialized* SRT/VTT text, so it checks what was actually
  written, not what the generator intended.

Burn-in is deliberately **not** implemented here. ``probe_burn_in_support``
only reports whether FFmpeg's ``subtitles`` (libass) filter and a Bengali-
capable font appear to be present; the result is informational and never
claims verification on the target PC.
"""
from __future__ import annotations

import difflib
import hashlib
import html
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence

CAPTION_FORMAT_VERSION = 1
GENERATOR_ID = "voxora-auto-produce-captions"
_SENTENCE_END = tuple(".!?\u0964\u0965\u2026\u061f\u3002\uff01\uff1f")  # . ! ? । ॥ … ؟ 。 ！ ？
_CLAUSE_END = tuple(",;:\u060c\u061b\u3001\uff0c\uff1b\uff1a")
_CLOSERS = "\"'\u2019\u201d)]}\u00bb"
_ZWSP = "\u200b"


class CaptionError(ValueError):
    """Raised when caption options or inputs are invalid."""


@dataclass(frozen=True)
class CaptionOptions:
    max_chars_per_line: int = 42
    max_lines: int = 2
    max_cue_seconds: float = 7.0
    min_cue_seconds: float = 0.6
    max_chars_per_second: float = 20.0
    instant_word_seconds: float = 0.03

    def __post_init__(self) -> None:
        for name in ("max_chars_per_line", "max_lines"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise CaptionError(f"{name} must be a positive integer")
        for name in ("max_cue_seconds", "min_cue_seconds",
                     "max_chars_per_second", "instant_word_seconds"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
                raise CaptionError(f"{name} must be a positive number")
        if self.min_cue_seconds >= self.max_cue_seconds:
            raise CaptionError("min_cue_seconds must be smaller than max_cue_seconds")

    @property
    def max_chars_per_cue(self) -> int:
        return self.max_chars_per_line * self.max_lines


@dataclass(frozen=True)
class CaptionCue:
    index: int
    line_id: int
    start_seconds: float
    end_seconds: float
    tokens: tuple[str, ...]
    timing: str  # "measured_word" | "line_level"
    uncertain: tuple[str, ...] = ()
    lines: tuple[str, ...] = ()

    @property
    def text(self) -> str:
        return "\n".join(self.lines) if self.lines else " ".join(self.tokens)


@dataclass(frozen=True)
class CaptionIssue:
    code: str
    severity: str  # "error" | "warning"
    message: str
    cue_index: Optional[int] = None

    def as_dict(self) -> dict:
        data = {"code": self.code, "severity": self.severity, "message": self.message}
        if self.cue_index is not None:
            data["cue_index"] = self.cue_index
        return data


@dataclass(frozen=True)
class CaptionQcResult:
    status: str  # "passed" | "warnings" | "errors"
    issues: tuple[CaptionIssue, ...]
    max_timing_drift_ms: int

    @property
    def error_count(self) -> int:
        return sum(1 for item in self.issues if item.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for item in self.issues if item.severity == "warning")


# --------------------------------------------------------------------------
# Text helpers
# --------------------------------------------------------------------------

def display_width(text: str) -> int:
    """Approximate rendered width: combining marks and format chars take no space."""
    width = 0
    for char in text:
        category = unicodedata.category(char)
        if category in ("Mn", "Me", "Cf"):
            continue
        width += 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
    return width


def _is_sentence_end(token: str) -> bool:
    stripped = token.rstrip(_CLOSERS)
    return bool(stripped) and stripped.endswith(_SENTENCE_END)


def _is_clause_end(token: str) -> bool:
    stripped = token.rstrip(_CLOSERS)
    return bool(stripped) and stripped.endswith(_CLAUSE_END)


def _sanitize_token(token: str) -> str:
    """Drop C0/C1 controls and zero-width noise that could corrupt cue syntax."""
    return "".join(
        ch for ch in token
        if not (unicodedata.category(ch) == "Cc") and ch != "\ufeff"
    )


def _wrap(tokens: Sequence[str], opts: CaptionOptions) -> tuple[str, ...]:
    widths = [display_width(t) for t in tokens]
    total = sum(widths) + max(0, len(tokens) - 1)
    if total <= opts.max_chars_per_line or opts.max_lines == 1:
        return (" ".join(tokens),)
    if opts.max_lines == 2 and len(tokens) > 1:
        best = None
        for k in range(1, len(tokens)):
            left = sum(widths[:k]) + (k - 1)
            right = sum(widths[k:]) + (len(tokens) - k - 1)
            worst = max(left, right)
            if best is None or worst < best[0]:
                best = (worst, k)
        if best is not None and best[0] <= opts.max_chars_per_line:
            k = best[1]
            return (" ".join(tokens[:k]), " ".join(tokens[k:]))
    lines, current, current_width = [], [], 0
    for token, width in zip(tokens, widths):
        added = width + (1 if current else 0)
        if current and current_width + added > opts.max_chars_per_line:
            lines.append(" ".join(current))
            current, current_width = [token], width
        else:
            current.append(token)
            current_width += added
    if current:
        lines.append(" ".join(current))
    return tuple(lines)


# --------------------------------------------------------------------------
# Cue construction
# --------------------------------------------------------------------------

def _split_ranges(tokens, words, opts: CaptionOptions) -> list[tuple[int, int]]:
    """Split one script line into [start, end) token ranges, sentence-first."""
    n = len(tokens)
    widths = [display_width(t) for t in tokens]

    def span_width(a, b):
        return sum(widths[a:b]) + max(0, b - a - 1)

    def span_seconds(a, b):
        return words[b - 1].end_seconds - words[a].start_seconds

    def fits(a, b):
        return (span_width(a, b) <= opts.max_chars_per_cue
                and span_seconds(a, b) <= opts.max_cue_seconds)

    sentences, a = [], 0
    for i, token in enumerate(tokens):
        if _is_sentence_end(token):
            sentences.append((a, i + 1))
            a = i + 1
    if a < n:
        sentences.append((a, n))

    pieces: list[tuple[int, int]] = []
    for a, b in sentences:
        if fits(a, b):
            pieces.append((a, b))
            continue
        total_w, total_s = span_width(a, b), span_seconds(a, b)
        count = max(2, -(-total_w // opts.max_chars_per_cue),
                    int(-(-total_s // opts.max_cue_seconds)))
        start = a
        for part in range(1, count):
            target = a + round((b - a) * part / count)
            window = max(1, (b - a) // (count * 4))
            lo = max(start + 1, target - window)
            hi = min(b - 1, target + window)
            if lo > hi:
                continue
            best_k, best_score = None, None
            for k in range(lo, hi + 1):
                punct = 2 if _is_clause_end(tokens[k - 1]) else 0
                gap = max(0.0, words[k].start_seconds - words[k - 1].end_seconds)
                score = (punct, round(gap * 1000), -abs(k - target))
                if best_score is None or score > best_score:
                    best_k, best_score = k, score
            if best_k is not None and best_k > start:
                pieces.append((start, best_k))
                start = best_k
        pieces.append((start, b))

    merged: list[tuple[int, int]] = []
    for piece in pieces:
        if merged:
            pa, pb = merged[-1]
            short = (span_seconds(pa, pb) < opts.min_cue_seconds
                     or span_seconds(*piece) < opts.min_cue_seconds)
            if short and fits(pa, piece[1]):
                merged[-1] = (pa, piece[1])
                continue
        merged.append(piece)
    return merged


def build_caption_cues(doc_lines: Iterable, options: Optional[CaptionOptions] = None) -> tuple[CaptionCue, ...]:
    """Build cues from aligned narration lines (script text + measured timings)."""
    opts = options or CaptionOptions()
    cues: list[CaptionCue] = []
    for line in doc_lines:
        text = getattr(line, "spoken_text", None)
        if not isinstance(text, str) or not text.strip():
            raise CaptionError("aligned line has no script text")
        tokens = tuple(_sanitize_token(t) for t in text.split())
        tokens = tuple(t for t in tokens if t)
        if not tokens:
            continue
        words = tuple(getattr(line, "word_timings", ()) or ())
        line_id = int(line.line_id)
        if len(words) == len(text.split()) and len(words) == len(tokens):
            for a, b in _split_ranges(tokens, words, opts):
                part = tokens[a:b]
                reasons = []
                if any(w.end_seconds - w.start_seconds < opts.instant_word_seconds
                       for w in words[a:b]):
                    reasons.append("instant_word_timing")
                cues.append(CaptionCue(
                    index=len(cues) + 1, line_id=line_id,
                    start_seconds=words[a].start_seconds,
                    end_seconds=words[b - 1].end_seconds,
                    tokens=part, timing="measured_word",
                    uncertain=tuple(reasons), lines=_wrap(part, opts),
                ))
        else:
            cues.append(CaptionCue(
                index=len(cues) + 1, line_id=line_id,
                start_seconds=float(line.start_seconds),
                end_seconds=float(line.end_seconds),
                tokens=tokens, timing="line_level",
                uncertain=("line_level_timing",), lines=_wrap(tokens, opts),
            ))
    return tuple(cues)


# --------------------------------------------------------------------------
# Serialization
# --------------------------------------------------------------------------

def _ms(seconds: float) -> int:
    return int(seconds * 1000 + 0.5)


def _stamp(ms: int, sep: str) -> str:
    hours, rest = divmod(ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{sep}{millis:03d}"


def _cue_ms(cue: CaptionCue) -> tuple[int, int]:
    start, end = _ms(cue.start_seconds), _ms(cue.end_seconds)
    if end <= start:
        end = start + 1
    return start, end


def serialize_srt(cues: Sequence[CaptionCue]) -> str:
    blocks = []
    for number, cue in enumerate(cues, start=1):
        start, end = _cue_ms(cue)
        text = cue.text.replace("-->", f"-{_ZWSP}->")
        blocks.append(f"{number}\n{_stamp(start, ',')} --> {_stamp(end, ',')}\n{text}\n")
    return "\n".join(blocks)


def serialize_vtt(cues: Sequence[CaptionCue]) -> str:
    out = ["WEBVTT", "",
           "NOTE Voxora caption sidecar. Text: supplied script. Timing: supplied narration "
           "(see the .captions.json report for per-cue timing provenance).", ""]
    for cue in cues:
        start, end = _cue_ms(cue)
        text = html.escape(cue.text, quote=False)
        out.append(f"{_stamp(start, '.')} --> {_stamp(end, '.')}\n{text}\n")
    return "\n".join(out)


_TS = r"(\d{2,}):(\d{2}):(\d{2})[,.](\d{3})"
_TIMING = re.compile(rf"^{_TS} --> {_TS}(?:\s.*)?$")


def _to_ms(h, m, s, ms) -> int:
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(ms)


def _parse_blocks(text: str, is_vtt: bool) -> list[tuple[int, int, str]]:
    body = text.replace("\r\n", "\n")
    if is_vtt:
        if not body.startswith("WEBVTT"):
            raise CaptionError("VTT file does not start with WEBVTT")
    cues = []
    for block in re.split(r"\n\s*\n", body.strip("\n")):
        lines = block.split("\n")
        idx = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if idx is None:
            if is_vtt:
                continue  # header / NOTE
            raise CaptionError("SRT block without a timing line")
        if is_vtt and lines[0].startswith("NOTE"):
            continue
        match = _TIMING.match(lines[idx])
        if not match:
            raise CaptionError(f"malformed timing line: {lines[idx]!r}")
        g = match.groups()
        cue_text = "\n".join(lines[idx + 1:])
        cues.append((_to_ms(*g[:4]), _to_ms(*g[4:]), cue_text))
    return cues


def parse_srt(text: str) -> list[tuple[int, int, str]]:
    cues = _parse_blocks(text, False)
    return [(s, e, t.replace(f"-{_ZWSP}->", "-->")) for s, e, t in cues]


def parse_vtt(text: str) -> list[tuple[int, int, str]]:
    return [(s, e, html.unescape(t)) for s, e, t in _parse_blocks(text, True)]


# --------------------------------------------------------------------------
# QC (runs on the serialized artifacts)
# --------------------------------------------------------------------------

def run_caption_qc(
    *,
    script: str,
    srt_text: str,
    vtt_text: str,
    cues: Sequence[CaptionCue],
    narration_duration_seconds: float,
    options: Optional[CaptionOptions] = None,
) -> CaptionQcResult:
    opts = options or CaptionOptions()
    issues: list[CaptionIssue] = []

    def add(code, severity, message, cue_index=None):
        issues.append(CaptionIssue(code, severity, message, cue_index))

    try:
        srt = parse_srt(srt_text)
        vtt = parse_vtt(vtt_text)
    except CaptionError as exc:
        add("unparseable_output", "error", str(exc))
        return CaptionQcResult("errors", tuple(issues), 0)

    if srt != vtt:
        add("srt_vtt_mismatch", "error", "SRT and VTT cues differ in count, timing or text")
    if len(srt) != len(cues):
        add("cue_count_mismatch", "error",
            f"{len(srt)} serialized cues for {len(cues)} generated cues")

    # Missing / duplicated / extra words against the exact script tokens.
    script_tokens = [_sanitize_token(t) for t in script.split()]
    script_tokens = [t for t in script_tokens if t]
    caption_tokens = [t for _s, _e, text in srt for t in text.split()]
    matcher = difflib.SequenceMatcher(a=script_tokens, b=caption_tokens, autojunk=False)
    for tag, a1, a2, b1, b2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        missing, extra = script_tokens[a1:a2], caption_tokens[b1:b2]
        if tag in ("delete", "replace") and missing:
            add("missing_words", "error", "script words absent from captions: " + " ".join(missing[:8]))
        if tag in ("insert", "replace") and extra:
            previous = caption_tokens[max(0, b1 - len(extra)):b1]
            following = caption_tokens[b2:b2 + len(extra)]
            code = "duplicated_words" if extra in (previous, following) else "extra_words"
            add(code, "error", "caption words not in script: " + " ".join(extra[:8]))

    max_drift = 0
    prev_start = prev_end = 0
    for position, (start, end, text) in enumerate(srt):
        number = position + 1
        if "\ufffd" in text or any(unicodedata.category(c) == "Cc" and c != "\n" for c in text):
            add("invalid_text", "error", "cue contains replacement or control characters", number)
        if end <= start:
            add("non_positive_duration", "error", "cue end is not after its start", number)
        if start < prev_start:
            add("non_monotonic", "error", "cue starts before the previous cue", number)
        if position and start < prev_end:
            add("overlap", "error", f"cue overlaps the previous cue by {prev_end - start} ms", number)
        if end > int(narration_duration_seconds * 1000 + 0.5) + 50:
            add("outside_audio", "error", "cue ends after the supplied narration", number)
        if position < len(cues):
            src_start, src_end = _cue_ms(cues[position])
            drift = max(abs(start - src_start), abs(end - src_end))
            max_drift = max(max_drift, drift)
            if drift > 1:
                add("timing_drift", "error",
                    f"serialized timing differs from measured timing by {drift} ms", number)
            for reason in cues[position].uncertain:
                add("uncertain_timing", "warning",
                    f"timing flagged: {reason}", number)
        lines = text.split("\n")
        if len(lines) > opts.max_lines:
            add("clipping_risk_lines", "warning",
                f"{len(lines)} lines exceed the {opts.max_lines}-line limit", number)
        if any(display_width(ln) > opts.max_chars_per_line for ln in lines):
            add("clipping_risk_width", "warning",
                f"a line exceeds {opts.max_chars_per_line} characters", number)
        seconds = (end - start) / 1000
        if seconds > 0:
            if seconds > opts.max_cue_seconds:
                add("cue_too_long", "warning", f"cue lasts {seconds:.1f}s", number)
            if seconds < opts.min_cue_seconds:
                add("cue_too_short", "warning", f"cue lasts only {seconds:.2f}s", number)
            if sum(display_width(ln) for ln in lines) / seconds > opts.max_chars_per_second:
                add("reading_speed", "warning", "reading speed exceeds the limit", number)
        prev_start, prev_end = start, max(prev_end, end)

    status = ("errors" if any(i.severity == "error" for i in issues)
              else "warnings" if issues else "passed")
    return CaptionQcResult(status, tuple(issues), max_drift)


# --------------------------------------------------------------------------
# Burn-in capability probe (informational only; burn-in is not enabled)
# --------------------------------------------------------------------------

_BENGALI_FONT_NAMES = ("nirmala", "vrinda", "shonar", "kalpurush", "noto sans bengali",
                       "notosansbengali", "lohit-bengali", "lohit bengali", "freesans")


def probe_burn_in_support(
    run_ffmpeg: Callable[[list[str]], str],
    ffmpeg_exe: str,
    *,
    list_bengali_fonts: Optional[Callable[[], Optional[list[str]]]] = None,
) -> dict:
    """Report whether the ``subtitles`` filter and a Bengali font look available.

    Never raises and never claims PC verification: ``verified_on_target`` is
    always False and ``enabled`` is always False in this release.
    """
    result = {
        "enabled": False,
        "verified_on_target": False,
        "subtitles_filter": None,
        "bengali_font": "unknown",
        "bengali_font_examples": [],
        "note": ("Burn-in is not implemented in this release; this probe is informational "
                 "and does not verify the target PC."),
    }
    try:
        listing = run_ffmpeg([ffmpeg_exe, "-hide_banner", "-filters"])
        result["subtitles_filter"] = bool(re.search(r"\bsubtitles\b", listing))
    except Exception as exc:  # noqa: BLE001 - probe must never break a render
        result["subtitles_filter"] = None
        result["probe_error"] = type(exc).__name__
    try:
        fonts = (list_bengali_fonts or _default_bengali_fonts)()
    except Exception:  # noqa: BLE001
        fonts = None
    if fonts is None:
        result["bengali_font"] = "unknown"
    elif fonts:
        result["bengali_font"] = "found"
        result["bengali_font_examples"] = sorted(fonts)[:5]
    else:
        result["bengali_font"] = "not_found"
    return result


def _default_bengali_fonts() -> Optional[list[str]]:
    import os
    import shutil
    import subprocess
    if os.name == "nt":
        root = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        if not root.is_dir():
            return None
        found = [p.name for p in root.iterdir()
                 if p.suffix.lower() in (".ttf", ".ttc", ".otf")
                 and any(n.replace(" ", "") in p.stem.lower().replace(" ", "")
                         for n in _BENGALI_FONT_NAMES)]
        return found
    exe = shutil.which("fc-list")
    if not exe:
        return None
    out = subprocess.run([exe, ":lang=bn", "family"], capture_output=True,
                         text=True, timeout=15, check=False).stdout
    return sorted({ln.split(",")[0].strip() for ln in out.splitlines() if ln.strip()})


# --------------------------------------------------------------------------
# Report + publication
# --------------------------------------------------------------------------

def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_caption_report(
    *,
    script: str,
    cues: Sequence[CaptionCue],
    srt_text: str,
    vtt_text: str,
    qc: CaptionQcResult,
    options: CaptionOptions,
    narration_duration_seconds: float,
    narration_audio_sha256: Optional[str],
    narration_file_name: str,
    language: str,
    aligner_name: str,
    aligner_model_size: Optional[str],
    srt_name: str,
    vtt_name: str,
    burn_in: dict,
) -> dict:
    measured = sum(1 for c in cues if c.timing == "measured_word")
    return {
        "format_version": CAPTION_FORMAT_VERSION,
        "generator": GENERATOR_ID,
        "language": language,
        "script_sha256": _sha256_text(script),
        "text_source": "supplied_script_tokens",
        "narration": {
            "timing_master": "supplied_narration_audio",
            "file_name": narration_file_name,
            "audio_sha256": narration_audio_sha256,
            "duration_seconds": round(float(narration_duration_seconds), 3),
        },
        "timing": {
            "method": "measured word cues from local script-constrained alignment; "
                      "no word position is interpolated",
            "aligner": aligner_name,
            "model_size": aligner_model_size,
            "cue_count": len(cues),
            "measured_word_cue_count": measured,
            "line_level_cue_count": len(cues) - measured,
            "uncertain_cue_count": sum(1 for c in cues if c.uncertain),
            "accuracy_claim": "none; alignment accuracy is not verified by this report",
        },
        "options": {
            "max_chars_per_line": options.max_chars_per_line,
            "max_lines": options.max_lines,
            "max_cue_seconds": options.max_cue_seconds,
            "min_cue_seconds": options.min_cue_seconds,
            "max_chars_per_second": options.max_chars_per_second,
        },
        "files": {
            "srt": {"name": srt_name, "sha256": _sha256_text(srt_text)},
            "vtt": {"name": vtt_name, "sha256": _sha256_text(vtt_text)},
        },
        "cues": [
            {
                "index": c.index, "line_id": c.line_id,
                "start_ms": _cue_ms(c)[0], "end_ms": _cue_ms(c)[1],
                "word_count": len(c.tokens), "timing": c.timing,
                "uncertain": list(c.uncertain),
            }
            for c in cues
        ],
        "qc": {
            "status": qc.status,
            "error_count": qc.error_count,
            "warning_count": qc.warning_count,
            "max_timing_drift_ms": qc.max_timing_drift_ms,
            "issues": [i.as_dict() for i in qc.issues],
        },
        "burn_in": burn_in,
    }


def serialize_caption_report(report: dict) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def caption_sidecar_paths(destination: str | Path) -> tuple[Path, Path, Path]:
    base = Path(destination).expanduser().resolve()
    return (base.with_suffix(".srt"), base.with_suffix(".vtt"),
            base.with_suffix(".captions.json"))


@dataclass(frozen=True)
class CaptionOutputs:
    srt: Path
    vtt: Path
    report: Path
    cue_count: int
    qc_status: str
    error_count: int
    warning_count: int
    uncertain_cue_count: int


def publish_text_files(items: Sequence[tuple[Path, str]], *, check_cancel: Optional[Callable[[], None]] = None) -> None:
    """Atomically publish new UTF-8 text files; never overwrite, roll back on failure."""
    import os
    import tempfile
    temporaries: list[Path] = []
    published: list[Path] = []
    try:
        for destination, text in items:
            destination = Path(destination)
            if destination.exists() or destination.is_symlink():
                raise FileExistsError(f"refusing to overwrite existing file: {destination.name}")
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="\n",
                prefix=f".{destination.stem}.", suffix=".tmp",
                dir=str(destination.parent), delete=False,
            ) as stream:
                temporaries.append(Path(stream.name))
                stream.write(text)
                stream.flush()
                os.fsync(stream.fileno())
        if check_cancel is not None:
            check_cancel()
        for (destination, _text), temporary in zip(items, temporaries):
            destination = Path(destination)
            if destination.exists() or destination.is_symlink():
                raise FileExistsError(f"refusing to overwrite existing file: {destination.name}")
            os.replace(temporary, destination)
            published.append(destination)
    except BaseException:
        for path in published:
            path.unlink(missing_ok=True)
        raise
    finally:
        for temporary in temporaries:
            temporary.unlink(missing_ok=True)
