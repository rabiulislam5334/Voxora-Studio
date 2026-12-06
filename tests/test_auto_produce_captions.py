from __future__ import annotations

import json
import unicodedata
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.audio.ffmpeg_tool import FFmpegTool
from app.core.settings_store import SettingsStore
from app.universal.auto_produce_captions import (
    CaptionCue,
    CaptionError,
    CaptionOptions,
    build_caption_cues,
    build_caption_report,
    caption_sidecar_paths,
    display_width,
    parse_srt,
    parse_vtt,
    probe_burn_in_support,
    publish_text_files,
    run_caption_qc,
    serialize_srt,
    serialize_vtt,
)
from app.universal.cinematic_skill_adapter import CinematicSkillRenderResult
from app.universal.cinematic_skill_auto_produce import (
    CinematicSkillAutoProduceError,
    CinematicSkillAutoProduceWorkflow,
)
from app.universal.cinematic_skill_timing import (
    CinematicLineCue,
    CinematicSkillNarrationDoc,
    CinematicWordCue,
)

EN = "The Padma river flows through Pabna."
BN = "পদ্মা নদী বাংলাদেশের একটি প্রধান নদী।"
MIXED = "Voxora Studio তৈরি করে ভিডিও, in minutes."
SCRIPT = "\n".join([EN, BN, MIXED])


def _line(line_id, text, start, per_word=0.4, gap=0.05):
    words, t = [], start
    for token in text.split():
        words.append(CinematicWordCue(token, t, t + per_word))
        t += per_word + gap
    return CinematicLineCue(
        line_id=line_id, start_seconds=words[0].start_seconds,
        end_seconds=words[-1].end_seconds, spoken_text=text,
        word_timings=tuple(words), caption=text,
    )


def _lines():
    en = _line(1, EN, 0.2)
    bn = _line(2, BN, en.end_seconds + 0.4)
    mixed = _line(3, MIXED, bn.end_seconds + 0.4)
    return [en, bn, mixed]


def _outputs(lines=None, options=None):
    lines = lines or _lines()
    cues = build_caption_cues(lines, options)
    return cues, serialize_srt(cues), serialize_vtt(cues), lines[-1].end_seconds + 0.3


def _words(text):
    return text.split()


def test_cue_text_is_the_exact_script_tokens_including_bengali_and_mixed_script():
    cues, srt, vtt, _ = _outputs()
    assert [t for c in cues for t in c.tokens] == _words(SCRIPT)
    for text in (srt, vtt):
        assert "\ufffd" not in text
        assert BN.split()[0] in text and "বাংলাদেশের" in text and "ভিডিও," in text
    # Script text must not be Unicode-normalised: conjunct sequences survive byte-for-byte.
    assert unicodedata.normalize("NFC", BN) == BN or "পদ্মা" in srt
    assert "পদ্মা" in srt


def test_cue_timing_comes_from_measured_word_cues_with_no_interpolation():
    lines = _lines()
    cues = build_caption_cues(lines)
    first = lines[0]
    assert cues[0].start_seconds == first.word_timings[0].start_seconds
    assert cues[0].timing == "measured_word"
    # every cue boundary equals a measured word boundary
    starts = {w.start_seconds for ln in lines for w in ln.word_timings}
    ends = {w.end_seconds for ln in lines for w in ln.word_timings}
    assert all(c.start_seconds in starts and c.end_seconds in ends for c in cues)


def test_srt_and_vtt_are_well_formed_and_round_trip():
    cues, srt, vtt, _ = _outputs()
    assert srt.startswith("1\n00:00:00,200 --> ")
    assert vtt.startswith("WEBVTT\n\nNOTE ")
    assert "00:00:00.200 --> " in vtt
    assert parse_srt(srt) == parse_vtt(vtt)
    assert len(parse_srt(srt)) == len(cues)


def test_clean_output_passes_qc_without_errors():
    cues, srt, vtt, duration = _outputs()
    qc = run_caption_qc(script=SCRIPT, srt_text=srt, vtt_text=vtt, cues=cues,
                        narration_duration_seconds=duration)
    assert qc.error_count == 0, [i.as_dict() for i in qc.issues]
    assert qc.max_timing_drift_ms <= 1


def _qc(cues, srt, vtt, duration, script=SCRIPT, options=None):
    return run_caption_qc(script=script, srt_text=srt, vtt_text=vtt, cues=cues,
                          narration_duration_seconds=duration, options=options)


def _codes(qc):
    return {i.code for i in qc.issues}


def test_qc_detects_missing_words():
    cues, srt, vtt, d = _outputs()
    bad_srt = srt.replace("Padma ", "", 1)
    bad_vtt = vtt.replace("Padma ", "", 1)
    qc = _qc(cues, bad_srt, bad_vtt, d)
    assert "missing_words" in _codes(qc) and qc.status == "errors"


def test_qc_detects_duplicated_words():
    cues, srt, vtt, d = _outputs()
    bad_srt = srt.replace("Padma ", "Padma Padma ", 1)
    bad_vtt = vtt.replace("Padma ", "Padma Padma ", 1)
    qc = _qc(cues, bad_srt, bad_vtt, d)
    assert "duplicated_words" in _codes(qc)


def test_qc_detects_overlap_drift_and_outside_audio():
    cues, srt, vtt, d = _outputs()
    shifted = list(cues)
    shifted[1] = CaptionCue(**{**shifted[1].__dict__, "start_seconds": cues[0].end_seconds - 0.2})
    srt2, vtt2 = serialize_srt(shifted), serialize_vtt(shifted)
    qc = _qc(cues, srt2, vtt2, d)
    assert "overlap" in _codes(qc) and "timing_drift" in _codes(qc)
    late = _qc(cues, srt, vtt, cues[-1].end_seconds - 1.0)
    assert "outside_audio" in _codes(late)


def test_qc_detects_srt_vtt_mismatch_and_unparseable_output():
    cues, srt, vtt, d = _outputs()
    assert "srt_vtt_mismatch" in _codes(_qc(cues, srt, vtt.replace("Studio", "Studio!", 1), d))
    assert "unparseable_output" in _codes(_qc(cues, srt, "not vtt", d))


def test_qc_flags_clipping_risk_for_overlong_lines():
    opts = CaptionOptions(max_chars_per_line=10, max_lines=1)
    cues, srt, vtt, d = _outputs(options=opts)
    qc = _qc(cues, srt, vtt, d, options=opts)
    assert "clipping_risk_width" in _codes(qc)


def test_long_sentence_is_split_within_limits_and_keeps_every_word():
    text = " ".join(f"word{i}" for i in range(30)) + "."
    line = _line(1, text, 0.0, per_word=0.3, gap=0.02)
    opts = CaptionOptions()
    cues = build_caption_cues([line], opts)
    assert len(cues) > 1
    assert [t for c in cues for t in c.tokens] == text.split()
    assert all(len(c.lines) <= opts.max_lines for c in cues)
    assert all(display_width(ln) <= opts.max_chars_per_line for c in cues for ln in c.lines)
    assert all(c.end_seconds - c.start_seconds <= opts.max_cue_seconds for c in cues)


def test_sentence_boundaries_are_preferred_and_tiny_fragments_merge():
    line = _line(1, "Yes. It works well today.", 0.0, per_word=0.4)
    cues = build_caption_cues([line])
    # "Yes." alone is 0.4 s < min_cue_seconds so it merges with the next sentence.
    assert len(cues) == 1
    longer = _line(1, "This first sentence is clearly long enough. And the second one is too.", 0.0)
    assert len(build_caption_cues([longer])) == 2


def test_instant_word_timing_is_flagged_as_uncertain():
    words = (CinematicWordCue("Hello", 0.0, 0.0), CinematicWordCue("world", 0.1, 0.6))
    line = CinematicLineCue(1, 0.0, 0.6, "Hello world", word_timings=words)
    cues = build_caption_cues([line])
    assert cues[0].uncertain == ("instant_word_timing",)
    qc = _qc(cues, serialize_srt(cues), serialize_vtt(cues), 1.0, script="Hello world")
    assert "uncertain_timing" in _codes(qc) and qc.status == "warnings"


def test_line_without_word_timings_is_a_single_flagged_line_level_cue():
    line = CinematicLineCue(1, 0.5, 2.5, "Only line level timing here")
    cues = build_caption_cues([line])
    assert len(cues) == 1
    assert (cues[0].start_seconds, cues[0].end_seconds) == (0.5, 2.5)
    assert cues[0].timing == "line_level" and cues[0].uncertain == ("line_level_timing",)


def test_vtt_escapes_markup_and_srt_neutralises_cue_arrows():
    line = _line(1, "Tom & Jerry <b>win</b> a --> b", 0.0)
    cues = build_caption_cues([line])
    vtt, srt = serialize_vtt(cues), serialize_srt(cues)
    assert "&amp;" in vtt and "&lt;b&gt;" in vtt
    body = vtt.split("\n\n", 2)[2]
    assert "-->" not in body.split("\n", 1)[1]
    assert "-->" not in srt.split("\n", 2)[2]
    assert parse_srt(srt)[0][2].replace("\n", " ") == "Tom & Jerry <b>win</b> a --> b"
    assert parse_vtt(vtt)[0][2].replace("\n", " ") == "Tom & Jerry <b>win</b> a --> b"


def test_control_characters_are_removed_from_cue_text():
    line = _line(1, "clean\x07 text\x1b here", 0.0)
    cues = build_caption_cues([line])
    assert [t for c in cues for t in c.tokens] == ["clean", "text", "here"]


def test_invalid_options_are_rejected():
    with pytest.raises(CaptionError):
        CaptionOptions(max_lines=0)
    with pytest.raises(CaptionError):
        CaptionOptions(min_cue_seconds=8.0, max_cue_seconds=7.0)


def test_display_width_ignores_combining_marks():
    assert display_width("a\u0301") == 1
    assert display_width("পদ্মা") < len("পদ্মা")


# ---- burn-in capability probe ------------------------------------------------

def test_probe_reports_capabilities_but_never_claims_verification():
    listing = " ... subtitles         V->V       Render text subtitles onto input video\n"
    result = probe_burn_in_support(lambda args: listing, "ffmpeg",
                                   list_bengali_fonts=lambda: ["Nirmala UI"])
    assert result["subtitles_filter"] is True and result["bengali_font"] == "found"
    assert result["enabled"] is False and result["verified_on_target"] is False
    none = probe_burn_in_support(lambda args: "no filter", "ffmpeg", list_bengali_fonts=lambda: [])
    assert none["subtitles_filter"] is False and none["bengali_font"] == "not_found"


def test_probe_never_raises_when_ffmpeg_or_font_lookup_fails():
    def boom(_args):
        raise OSError("no ffmpeg")

    def font_boom():
        raise RuntimeError("fc-list failed")
    result = probe_burn_in_support(boom, "", list_bengali_fonts=font_boom)
    assert result["subtitles_filter"] is None and result["bengali_font"] == "unknown"
    assert result["enabled"] is False


# ---- atomic publication ---------------------------------------------------------

def test_publish_refuses_to_overwrite_and_rolls_back(tmp_path):
    a, b = tmp_path / "x.srt", tmp_path / "x.vtt"
    b.write_text("user work", encoding="utf-8")
    with pytest.raises(FileExistsError):
        publish_text_files([(a, "one"), (b, "two")])
    assert not a.exists() and b.read_text(encoding="utf-8") == "user work"
    assert not list(tmp_path.glob(".*.tmp"))


def test_publish_rolls_back_files_already_replaced_when_cancelled(tmp_path):
    a, b = tmp_path / "x.srt", tmp_path / "x.vtt"

    def cancel():
        raise RuntimeError("cancelled")
    with pytest.raises(RuntimeError):
        publish_text_files([(a, "one"), (b, "two")], check_cancel=cancel)
    assert not a.exists() and not b.exists() and not list(tmp_path.glob(".*.tmp"))


def test_sidecar_paths_follow_the_destination_stem(tmp_path):
    srt, vtt, report = caption_sidecar_paths(tmp_path / "out" / "film.mp4")
    assert (srt.name, vtt.name, report.name) == ("film.srt", "film.vtt", "film.captions.json")


# ---- workflow integration -----------------------------------------------------------

class _Aligner:
    model_size = "tiny"

    def __init__(self, doc):
        self.doc, self.calls = doc, []

    def align(self, **kwargs):
        self.calls.append(kwargs)
        return self.doc


class _Builder:
    def __init__(self, film):
        self.film = film

    def build(self, doc, **kwargs):
        return self.film


class _Renderer:
    def __init__(self):
        self.calls = []

    def render(self, film, destination, **kwargs):
        self.calls.append((film, Path(destination), kwargs))
        Path(destination).parent.mkdir(parents=True, exist_ok=True)
        Path(destination).write_bytes(b"mp4")
        return CinematicSkillRenderResult(
            destination=Path(destination), frame_count=48, fps=24, width=1280, height=720,
            duration_seconds=2.0, output_sha256="a" * 64, audio_included=True,
        )


def _workflow(tmp_path, monkeypatch, duration):
    ffmpeg = FFmpegTool(SettingsStore(tmp_path / "settings.json"))
    monkeypatch.setattr(ffmpeg, "probe",
                        lambda path, cancel=None: SimpleNamespace(has_audio=True, duration_s=duration))
    monkeypatch.setattr(ffmpeg, "require", lambda: Path("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "run_args", lambda args, cancel=None, timeout=600.0:
                        " ... subtitles         V->V   Render\n")
    doc = CinematicSkillNarrationDoc(tmp_path / "doc", _lines(), duration_seconds=duration)
    aligner, renderer = _Aligner(doc), _Renderer()
    workflow = CinematicSkillAutoProduceWorkflow(
        ffmpeg, aligner=aligner, film_builder=_Builder(SimpleNamespace(duration=duration, fps=24)),
        renderer=renderer,
    )
    audio = tmp_path / "narration.mp3"
    audio.write_bytes(b"audio-bytes")
    return workflow, aligner, renderer, audio


def _run(workflow, audio, tmp_path, **kwargs):
    return workflow.run(
        script=SCRIPT, narration_audio=audio, language="bn", project_dir=tmp_path / "project",
        destination=tmp_path / "out" / "film.mp4", fps=24, width=1280, height=720, **kwargs,
    )


def test_one_auto_produce_run_emits_srt_vtt_and_a_provenance_report(tmp_path, monkeypatch):
    duration = _lines()[-1].end_seconds + 0.3
    workflow, aligner, renderer, audio = _workflow(tmp_path, monkeypatch, duration)
    result = _run(workflow, audio, tmp_path, captions=True)
    out = tmp_path / "out"
    assert result.captions is not None and result.captions.qc_status in {"passed", "warnings"}
    assert result.captions.error_count == 0
    for name in ("film.mp4", "film.srt", "film.vtt", "film.captions.json"):
        assert (out / name).is_file(), name
    srt = (out / "film.srt").read_text(encoding="utf-8")
    assert "পদ্মা" in srt and "Voxora" in srt
    report = json.loads((out / "film.captions.json").read_text(encoding="utf-8"))
    assert report["format_version"] == 1
    assert report["narration"]["timing_master"] == "supplied_narration_audio"
    assert report["narration"]["file_name"] == "narration.mp3"
    assert len(report["narration"]["audio_sha256"]) == 64
    assert report["timing"]["aligner"] == "_Aligner" and report["timing"]["model_size"] == "tiny"
    assert report["timing"]["line_level_cue_count"] == 0
    assert report["timing"]["accuracy_claim"].startswith("none")
    assert report["qc"]["error_count"] == 0
    assert report["burn_in"]["enabled"] is False and report["burn_in"]["verified_on_target"] is False
    assert report["burn_in"]["subtitles_filter"] is True
    assert str(tmp_path) not in json.dumps(report)  # no local paths leak into the report
    assert not list(out.glob(".*.tmp"))


def test_caption_off_output_is_unchanged_and_writes_no_sidecars(tmp_path, monkeypatch):
    duration = _lines()[-1].end_seconds + 0.3
    off_dir, on_dir = tmp_path / "off", tmp_path / "on"
    off_dir.mkdir()
    on_dir.mkdir()
    off, _a1, off_renderer, off_audio = _workflow(off_dir, monkeypatch, duration)
    result = _run(off, off_audio, off_dir)
    assert result.captions is None
    assert sorted(p.name for p in (off_dir / "out").iterdir()) == ["film.mp4"]
    on, _a2, on_renderer, on_audio = _workflow(on_dir, monkeypatch, duration)
    _run(on, on_audio, on_dir, captions=True)
    # the renderer receives identical arguments whether or not captions are written
    off_kwargs, on_kwargs = off_renderer.calls[0][2], on_renderer.calls[0][2]
    assert sorted(off_kwargs) == sorted(on_kwargs)
    for key in ("width", "height"):
        assert off_kwargs[key] == on_kwargs[key]
    assert off_renderer.calls[0][1].name == on_renderer.calls[0][1].name == "film.mp4"


def test_existing_caption_file_blocks_the_run_before_any_work(tmp_path, monkeypatch):
    duration = _lines()[-1].end_seconds + 0.3
    workflow, aligner, renderer, audio = _workflow(tmp_path, monkeypatch, duration)
    out = tmp_path / "out"
    out.mkdir()
    (out / "film.vtt").write_text("my own captions", encoding="utf-8")
    with pytest.raises(CinematicSkillAutoProduceError, match="refusing to overwrite"):
        _run(workflow, audio, tmp_path, captions=True)
    assert aligner.calls == [] and renderer.calls == []
    assert (out / "film.vtt").read_text(encoding="utf-8") == "my own captions"
    assert not (out / "film.srt").exists()


def test_caption_failure_surfaces_before_rendering(tmp_path, monkeypatch):
    duration = _lines()[-1].end_seconds + 0.3
    workflow, aligner, renderer, audio = _workflow(tmp_path, monkeypatch, duration)
    bad_doc = SimpleNamespace(lines={1: SimpleNamespace(
        line_id=1, start_seconds=0.0, end_seconds=1.0, spoken_text="", word_timings=())})
    aligner.doc = bad_doc
    with pytest.raises(CinematicSkillAutoProduceError, match="could not build captions"):
        _run(workflow, audio, tmp_path, captions=True)
    assert renderer.calls == []


def test_report_helper_marks_line_level_cues(tmp_path):
    line = CinematicLineCue(1, 0.5, 2.5, "Only line level timing here")
    cues = build_caption_cues([line])
    srt, vtt = serialize_srt(cues), serialize_vtt(cues)
    opts = CaptionOptions()
    qc = run_caption_qc(script="Only line level timing here", srt_text=srt, vtt_text=vtt,
                        cues=cues, narration_duration_seconds=3.0, options=opts)
    report = build_caption_report(
        script="Only line level timing here", cues=cues, srt_text=srt, vtt_text=vtt, qc=qc,
        options=opts, narration_duration_seconds=3.0, narration_audio_sha256=None,
        narration_file_name="n.mp3", language="en", aligner_name="X", aligner_model_size=None,
        srt_name="a.srt", vtt_name="a.vtt", burn_in={"enabled": False},
    )
    assert report["timing"]["line_level_cue_count"] == 1
    assert report["timing"]["uncertain_cue_count"] == 1
    assert report["cues"][0]["uncertain"] == ["line_level_timing"]


def test_caption_destination_names_the_sidecars_not_the_staging_file(tmp_path, monkeypatch):
    duration = _lines()[-1].end_seconds + 0.3
    workflow, aligner, renderer, audio = _workflow(tmp_path, monkeypatch, duration)
    staging = tmp_path / "out" / ".film.abc123.part.mp4"
    result = workflow.run(
        script=SCRIPT, narration_audio=audio, language="bn", project_dir=tmp_path / "project",
        destination=staging, fps=24, width=1280, height=720,
        captions=True, caption_destination=tmp_path / "out" / "film.mp4",
    )
    names = sorted(p.name for p in (tmp_path / "out").iterdir())
    assert names == [".film.abc123.part.mp4", "film.captions.json", "film.srt", "film.vtt"]
    assert result.captions.srt.name == "film.srt"
