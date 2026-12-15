from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.audio.ffmpeg_tool import FFmpegTool
from app.core.settings_store import SettingsStore
from app.universal.cinematic_skill_adapter import CinematicSkillRenderResult
from app.universal.cinematic_skill_auto_produce import (
    _attach_resolved_visual,
    CinematicSkillAutoProduceError,
    CinematicSkillAutoProduceWorkflow,
    SuppliedNarrationMuxer,
)
from app.universal.cinematic_skill_builder import CinematicSkillShot
from app.universal.cinematic_skill_timing import (
    CinematicLineCue,
    CinematicSkillNarrationDoc,
)
from app.universal.director_visual_acquisition import (
    DirectorVisualResolution,
    ShotVisualLayerResolution,
    ShotVisualResolution,
)
from app.universal.narration_segmentation import segment_narration
from app.universal.production_director import ProductionDirector
from app.universal.profiles.models import ChannelProfile
from app.universal.visual_assets import AssetProvenance, VisualAsset, VisualAssetCatalog


class _Aligner:
    def __init__(self, doc):
        self.doc = doc
        self.calls = []

    def align(self, **kwargs):
        self.calls.append(kwargs)
        return self.doc


class _Builder:
    def __init__(self, film):
        self.film = film
        self.calls = []

    def build(self, doc, **kwargs):
        self.calls.append((doc, kwargs))
        return self.film


class _Renderer:
    def __init__(self):
        self.calls = []

    def render(self, film, destination, **kwargs):
        self.calls.append((film, Path(destination), kwargs))
        return CinematicSkillRenderResult(
            destination=Path(destination), frame_count=48, fps=24,
            width=1280, height=720, duration_seconds=2.0,
            output_sha256="a" * 64, audio_included=True,
        )


def _ffmpeg(tmp_path):
    return FFmpegTool(SettingsStore(tmp_path / "settings.json"))


def test_supplied_script_and_audio_are_orchestrated_without_tts(tmp_path, monkeypatch):
    audio = tmp_path / "narration.mp3"
    audio.write_bytes(b"audio")
    doc = SimpleNamespace(lines={
        1: SimpleNamespace(word_timings=(1, 2, 3)),
        2: SimpleNamespace(word_timings=(4, 5)),
    })
    film = SimpleNamespace(duration=2.0, fps=24)
    ffmpeg = _ffmpeg(tmp_path)
    monkeypatch.setattr(
        ffmpeg, "probe",
        lambda path, cancel=None: SimpleNamespace(has_audio=True, duration_s=2.0),
    )
    aligner, builder, renderer = _Aligner(doc), _Builder(film), _Renderer()
    workflow = CinematicSkillAutoProduceWorkflow(
        ffmpeg, aligner=aligner, film_builder=builder, renderer=renderer,
    )
    progress = []
    destination = tmp_path / "out" / "finished.mp4"

    result = workflow.run(
        script="The first line.\nThe second line.",
        narration_audio=audio,
        language="en",
        project_dir=tmp_path / "project",
        destination=destination,
        fps=24,
        width=1280,
        height=720,
        on_progress=lambda fraction, message: progress.append((fraction, message)),
    )

    assert result.render.destination == destination
    assert result.narration_duration_seconds == 2.0
    assert result.aligned_line_count == 2
    assert result.aligned_word_count == 5
    assert result.language == "en"
    assert aligner.calls[0]["script"] == "The first line.\nThe second line."
    assert aligner.calls[0]["audio_path"] == audio.resolve()
    assert aligner.calls[0]["language"] == "en"
    assert builder.calls == [(doc, {"look": "studio", "fps": 24})]
    render_kwargs = renderer.calls[0][2]
    assert render_kwargs["narration_wav"] == audio.resolve()
    assert render_kwargs["timeline_plan"].total_frames == 48
    assert render_kwargs["audio_muxer"].__class__ is SuppliedNarrationMuxer
    assert render_kwargs["audio_muxer"]._diagnostics_dir == (
        tmp_path / "project" / "diagnostics" / "auto-produce"
    )
    assert progress[0][1] == "Inspecting supplied narration"
    assert any(message == "Rendering and assembling MP4" for _fraction, message in progress)
    assert not list((tmp_path / "project").glob("voxora-auto-produce-*"))


def test_workflow_rejects_audio_without_audio_stream(tmp_path, monkeypatch):
    audio = tmp_path / "empty.mp3"
    audio.write_bytes(b"not audio")
    ffmpeg = _ffmpeg(tmp_path)
    monkeypatch.setattr(
        ffmpeg, "probe",
        lambda path, cancel=None: SimpleNamespace(has_audio=False, duration_s=2.0),
    )
    renderer = _Renderer()
    workflow = CinematicSkillAutoProduceWorkflow(
        ffmpeg, aligner=_Aligner(object()), film_builder=_Builder(object()), renderer=renderer,
    )

    with pytest.raises(CinematicSkillAutoProduceError, match="no readable audio"):
        workflow.run(
            script="A valid script.", narration_audio=audio, language="en",
            project_dir=tmp_path / "project", destination=tmp_path / "out.mp4",
        )
    assert not renderer.calls


def test_muxer_uses_supplied_audio_and_pads_only_tail_to_frame_duration(tmp_path, monkeypatch):
    ffmpeg = _ffmpeg(tmp_path)
    silent = tmp_path / "silent.mp4"
    narration = tmp_path / "narration.wav"
    destination = tmp_path / "final.mp4"
    silent.write_bytes(b"silent")
    narration.write_bytes(b"narration")
    captured = {}

    monkeypatch.setattr(ffmpeg, "require", lambda: Path("ffmpeg.exe"))

    def run_args(args, cancel=None, timeout=600.0):
        captured["args"] = args
        Path(args[-1]).write_bytes(b"muxed")

    monkeypatch.setattr(ffmpeg, "run_args", run_args)
    monkeypatch.setattr(
        ffmpeg, "probe_structured",
        lambda path, cancel=None: SimpleNamespace(
            format_duration_s=2.0,
            streams=(
                SimpleNamespace(codec_type="video", codec_name="h264", duration_s=2.0),
                SimpleNamespace(codec_type="audio", codec_name="aac", duration_s=2.0),
            ),
        ),
    )
    monkeypatch.setattr(
        ffmpeg, "probe_frame_timestamps",
        lambda path, expected_fps, cancel=None: SimpleNamespace(
            frame_count=48, missing_timestamp_count=0, non_monotonic_count=0,
            cfr_interval_mismatch_count=0,
        ),
    )
    monkeypatch.setattr(
        "app.universal.cinematic_skill_auto_produce.inspect_visual_anomalies",
        lambda ffmpeg, path, cancel=None: SimpleNamespace(
            max_black_duration_s=0.0, max_freeze_duration_s=0.0,
        ),
    )

    result = SuppliedNarrationMuxer(ffmpeg).render(
        silent, narration, object(), destination,
        SimpleNamespace(fps=24, total_frames=48),
    )

    assert destination.read_bytes() == b"muxed"
    assert result.video_codec == "h264"
    assert result.audio_codec == "aac"
    args = captured["args"]
    assert str(narration) in args
    assert args[args.index("-map") + 1] == "0:v:0"
    assert "1:a:0" in args
    assert "copy" in args
    assert "apad" in args
    assert "-shortest" not in args
    assert not list(tmp_path.glob("*.part.mp4"))


def test_muxer_rejects_invalid_final_streams_and_cleans_temp(tmp_path, monkeypatch):
    ffmpeg = _ffmpeg(tmp_path)
    silent = tmp_path / "silent.mp4"
    narration = tmp_path / "narration.wav"
    destination = tmp_path / "final.mp4"
    silent.write_bytes(b"silent")
    narration.write_bytes(b"narration")
    monkeypatch.setattr(ffmpeg, "require", lambda: Path("ffmpeg.exe"))

    def run_args(args, cancel=None, timeout=600.0):
        Path(args[-1]).write_bytes(b"muxed")

    monkeypatch.setattr(ffmpeg, "run_args", run_args)
    monkeypatch.setattr(
        ffmpeg, "probe_structured",
        lambda path, cancel=None: SimpleNamespace(streams=(
            SimpleNamespace(codec_type="video", codec_name="mpeg4", duration_s=2.0),
        )),
    )
    with pytest.raises(CinematicSkillAutoProduceError, match="both video and narration"):
        SuppliedNarrationMuxer(ffmpeg).render(
            silent, narration, object(), destination,
            SimpleNamespace(fps=24, total_frames=48),
        )
    assert not destination.exists()
    assert not list(tmp_path.glob("*.part.mp4"))


def test_muxer_rejects_invalid_frame_timestamps_before_publish(tmp_path, monkeypatch):
    ffmpeg = _ffmpeg(tmp_path)
    silent = tmp_path / "silent.mp4"
    narration = tmp_path / "narration.wav"
    destination = tmp_path / "final.mp4"
    silent.write_bytes(b"silent")
    narration.write_bytes(b"narration")
    monkeypatch.setattr(ffmpeg, "require", lambda: Path("ffmpeg.exe"))
    monkeypatch.setattr(
        ffmpeg, "run_args",
        lambda args, cancel=None, timeout=600.0: Path(args[-1]).write_bytes(b"muxed"),
    )
    monkeypatch.setattr(
        ffmpeg, "probe_structured",
        lambda path, cancel=None: SimpleNamespace(
            format_duration_s=2.0,
            streams=(
                SimpleNamespace(codec_type="video", codec_name="h264", duration_s=2.0),
                SimpleNamespace(codec_type="audio", codec_name="aac", duration_s=2.0),
            ),
        ),
    )
    monkeypatch.setattr(
        ffmpeg, "probe_frame_timestamps",
        lambda path, expected_fps, cancel=None: SimpleNamespace(
            frame_count=47, missing_timestamp_count=0, non_monotonic_count=0,
            cfr_interval_mismatch_count=0,
        ),
    )

    with pytest.raises(CinematicSkillAutoProduceError, match="decoded 47 frames; expected 48"):
        SuppliedNarrationMuxer(ffmpeg).render(
            silent, narration, object(), destination,
            SimpleNamespace(fps=24, total_frames=48),
        )
    assert not destination.exists()
    assert not list(tmp_path.glob("*.part.mp4"))


@pytest.mark.parametrize(
    ("black_duration", "freeze_duration", "message"),
    [
        (1.2, 0.0, "sustained black interval"),
    ],
)
def test_muxer_rejects_dominant_visual_anomalies(
    tmp_path, monkeypatch, black_duration, freeze_duration, message,
):
    ffmpeg = _ffmpeg(tmp_path)
    silent = tmp_path / "silent.mp4"
    narration = tmp_path / "narration.wav"
    destination = tmp_path / "final.mp4"
    silent.write_bytes(b"silent")
    narration.write_bytes(b"narration")
    monkeypatch.setattr(ffmpeg, "require", lambda: Path("ffmpeg.exe"))
    monkeypatch.setattr(
        ffmpeg, "run_args",
        lambda args, cancel=None, timeout=600.0: Path(args[-1]).write_bytes(b"muxed"),
    )
    monkeypatch.setattr(
        ffmpeg, "probe_structured",
        lambda path, cancel=None: SimpleNamespace(
            format_duration_s=8.0,
            streams=(
                SimpleNamespace(codec_type="video", codec_name="h264", duration_s=8.0),
                SimpleNamespace(codec_type="audio", codec_name="aac", duration_s=8.0),
            ),
        ),
    )
    monkeypatch.setattr(
        ffmpeg, "probe_frame_timestamps",
        lambda path, expected_fps, cancel=None: SimpleNamespace(
            frame_count=192, missing_timestamp_count=0, non_monotonic_count=0,
            cfr_interval_mismatch_count=0,
        ),
    )
    monkeypatch.setattr(
        "app.universal.cinematic_skill_auto_produce.inspect_visual_anomalies",
        lambda ffmpeg, path, cancel=None: SimpleNamespace(
            max_black_duration_s=black_duration,
            max_freeze_duration_s=freeze_duration,
        ),
    )

    with pytest.raises(CinematicSkillAutoProduceError, match=message):
        SuppliedNarrationMuxer(ffmpeg).render(
            silent, narration, object(), destination,
            SimpleNamespace(fps=24, total_frames=192),
        )
    assert not destination.exists()
    assert not list(tmp_path.glob("*.part.mp4"))


def test_muxer_rejects_truncated_narration_stream(tmp_path, monkeypatch):
    ffmpeg = _ffmpeg(tmp_path)
    silent = tmp_path / "silent.mp4"
    narration = tmp_path / "narration.wav"
    destination = tmp_path / "final.mp4"
    silent.write_bytes(b"silent")
    narration.write_bytes(b"narration")
    monkeypatch.setattr(ffmpeg, "require", lambda: Path("ffmpeg.exe"))

    def run_args(args, cancel=None, timeout=600.0):
        Path(args[-1]).write_bytes(b"muxed")

    monkeypatch.setattr(ffmpeg, "run_args", run_args)
    monkeypatch.setattr(
        ffmpeg, "probe_structured",
        lambda path, cancel=None: SimpleNamespace(
            format_duration_s=2.0,
            streams=(
                SimpleNamespace(codec_type="video", codec_name="h264", duration_s=2.0),
                SimpleNamespace(codec_type="audio", codec_name="aac", duration_s=1.0),
            ),
        ),
    )

    with pytest.raises(CinematicSkillAutoProduceError, match="narration duration"):
        SuppliedNarrationMuxer(ffmpeg).render(
            silent, narration, object(), destination,
            SimpleNamespace(fps=24, total_frames=48),
        )
    assert not destination.exists()
    assert not list(tmp_path.glob("*.part.mp4"))



def _profile():
    return ChannelProfile.from_dict({
        "schema_version": 1,
        "profile_id": "quasivanta",
        "display_name": "Quasivanta",
        "visual_defaults": {
            "style_family": "cinematic_scientific_visualization",
            "style_tags": ["infographics"],
            "mood": ["curious"],
            "composition_guidance": ["Keep claims proportional to narration."],
        },
    })


def test_workflow_routes_unresolved_director_shots_to_procedural_fallback(tmp_path, monkeypatch):
    script = "Why does the planet move? Its orbit follows gravity."
    source = segment_narration(script, source_id="auto-visual-test", total_duration_ms=4000)
    script = source.text
    profile = _profile()
    plan = ProductionDirector().create_plan(source, profile)
    cues = tuple(
        CinematicLineCue(
            line_id=index,
            start_seconds=(index - 1) * 2.0,
            end_seconds=index * 2.0,
            spoken_text=source.text_for_unit(unit).strip(),
            caption=source.text_for_unit(unit).strip(),
        )
        for index, unit in enumerate(source.units, start=1)
    )
    doc = CinematicSkillNarrationDoc(tmp_path / "aligned", cues, duration_seconds=4.0)
    audio = tmp_path / "narration.mp3"
    audio.write_bytes(b"audio")
    ffmpeg = _ffmpeg(tmp_path)
    monkeypatch.setattr(
        ffmpeg, "probe",
        lambda path, cancel=None: SimpleNamespace(has_audio=True, duration_s=4.0),
    )
    renderer = _Renderer()
    scene_by_shot = {
        shot_id: scene.scene_id
        for scene in plan.scenes
        for shot_id in scene.shot_ids
    }
    asset_path = str(tmp_path / "selected-visual.png")
    resolutions = tuple(
        ShotVisualResolution(
            shot_id=shot.shot_id,
            scene_id=scene_by_shot[shot.shot_id],
            status="selected" if index == 0 else "unresolved",
            asset_id="asset-001" if index == 0 else None,
            asset_path=asset_path if index == 0 else None,
            diagnostic="test fixture",
        )
        for index, shot in enumerate(plan.shots)
    )
    visual_resolution = DirectorVisualResolution(
        plan_id=plan.plan_id,
        source_fingerprint=plan.source_fingerprint,
        profile_id=profile.profile_id,
        shots=resolutions,
    )

    def resolver(received_plan, **kwargs):
        return visual_resolution

    class _StopAfterBuild:
        def __init__(self):
            self.calls = []

        def build(self, received_doc, *, shots, **kwargs):
            self.calls.append((received_doc, tuple(shots), kwargs))
            raise RuntimeError("procedural fallback builder reached")

    builder = _StopAfterBuild()
    workflow = CinematicSkillAutoProduceWorkflow(
        ffmpeg, aligner=_Aligner(doc), film_builder=builder, renderer=renderer,
        visual_resolver=resolver,
    )

    with pytest.raises(RuntimeError, match="procedural fallback builder reached"):
        workflow.run(
            script=script,
            narration_audio=audio,
            language="en",
            project_dir=tmp_path / "project",
            destination=tmp_path / "out.mp4",
            fps=24,
            director_plan=plan,
            narration_source=source,
            profile_id=profile.profile_id,
            director_plan_approved=True,
            profile=profile,
            asset_library=SimpleNamespace(load_catalog=lambda: VisualAssetCatalog(
                catalog_id="manifest-test",
                assets=(VisualAsset(
                    asset_id="asset-001", kind="image", location="assets/asset-001.png",
                    provenance=AssetProvenance(source="user-upload"),
                ),),
            )),
        )

    received_shots = builder.calls[0][1]
    assert received_shots[0].image_path == asset_path
    assert received_shots[1].image_path is None
    assert received_shots[1].procedural_theme == plan.shots[1].intent.value
    assert renderer.calls == []

def test_workflow_requires_profile_and_asset_library_together(tmp_path, monkeypatch):
    audio = tmp_path / "narration.mp3"
    audio.write_bytes(b"audio")
    ffmpeg = _ffmpeg(tmp_path)
    monkeypatch.setattr(
        ffmpeg, "probe",
        lambda path, cancel=None: SimpleNamespace(has_audio=True, duration_s=2.0),
    )
    workflow = CinematicSkillAutoProduceWorkflow(
        ffmpeg, aligner=_Aligner(object()), film_builder=_Builder(object()), renderer=_Renderer(),
    )
    with pytest.raises(CinematicSkillAutoProduceError, match="supplied together"):
        workflow.run(
            script="A valid script.", narration_audio=audio, language="en",
            project_dir=tmp_path / "project", destination=tmp_path / "out.mp4",
            profile=_profile(),
        )


def test_visual_resolution_preserves_evidence_scene_kind():
    shot = CinematicSkillShot(
        line_id=1, kind="evidence", director_shot_id="shot-0001",
    )
    resolution = ShotVisualResolution(
        shot_id="shot-0001", scene_id="scene-0001", status="selected",
        asset_id="asset-001", asset_path="C:/assets/evidence.png",
    )

    resolved = _attach_resolved_visual(shot, resolution)

    assert resolved.kind == "evidence"
    assert resolved.image_path == "C:/assets/evidence.png"
    assert resolved.director_shot_id == "shot-0001"


def test_visual_resolution_attaches_discovered_layers_to_film_shot():
    shot = CinematicSkillShot(
        line_id=1, kind="image", director_shot_id="shot-0001",
    )
    layers = (
        ShotVisualLayerResolution("background", "C:/assets/bg.png", 0.0, 0.0, 0.0, 1.0, 1.0, 0),
        ShotVisualLayerResolution("foreground", "C:/assets/fg.png", 1.0, 0.1, 0.1, 0.8, 0.8, 1),
    )
    resolution = ShotVisualResolution(
        shot_id="shot-0001", scene_id="scene-0001", status="selected",
        asset_id="background", asset_path="C:/assets/bg.png",
        source="visual-layer-group", visual_layers=layers,
    )

    resolved = _attach_resolved_visual(shot, resolution)

    assert resolved.image_path is None
    assert len(resolved.visual_layers) == 2
    assert resolved.visual_layers[0].element_id == "asset-background"
    assert resolved.visual_layers[1].depth == 1.0


def test_visual_resolution_rejects_selected_asset_without_path():
    shot = CinematicSkillShot(line_id=1, kind="evidence", director_shot_id="shot-0001")
    resolution = ShotVisualResolution(
        shot_id="shot-0001", scene_id="scene-0001", status="selected",
        asset_id="asset-001",
    )

    with pytest.raises(CinematicSkillAutoProduceError, match="missing its asset ID or local path"):
        _attach_resolved_visual(shot, resolution)


def _mux_with_qc(tmp_path, monkeypatch, qc, *, destination_name="final.mp4"):
    """Run the muxer against a fully valid stubbed MP4 whose only variable is the QC result."""
    ffmpeg = _ffmpeg(tmp_path)
    silent = tmp_path / "silent.mp4"
    narration = tmp_path / "narration.wav"
    destination = tmp_path / destination_name
    silent.write_bytes(b"silent")
    narration.write_bytes(b"narration")
    monkeypatch.setattr(ffmpeg, "require", lambda: Path("ffmpeg.exe"))
    monkeypatch.setattr(
        ffmpeg, "run_args",
        lambda args, cancel=None, timeout=600.0: Path(args[-1]).write_bytes(b"muxed"),
    )
    monkeypatch.setattr(
        ffmpeg, "probe_structured",
        lambda path, cancel=None: SimpleNamespace(
            format_duration_s=8.0,
            streams=(
                SimpleNamespace(codec_type="video", codec_name="h264", duration_s=8.0),
                SimpleNamespace(codec_type="audio", codec_name="aac", duration_s=8.0),
            ),
        ),
    )
    monkeypatch.setattr(
        ffmpeg, "probe_frame_timestamps",
        lambda path, expected_fps, cancel=None: SimpleNamespace(
            frame_count=192, missing_timestamp_count=0, non_monotonic_count=0,
            cfr_interval_mismatch_count=0,
        ),
    )
    monkeypatch.setattr(
        "app.universal.cinematic_skill_auto_produce.inspect_visual_anomalies",
        lambda ffmpeg, path, cancel=None: qc,
    )
    diagnostics_dir = tmp_path / "diagnostics" / "auto-produce"
    run = lambda: SuppliedNarrationMuxer(  # noqa: E731
        ffmpeg, diagnostics_dir=diagnostics_dir,
    ).render(
        silent, narration, object(), destination, SimpleNamespace(fps=24, total_frames=192),
    )
    return run, destination


def _qc(**overrides):
    base = dict(max_black_duration_s=0.0, max_freeze_duration_s=0.0,
                max_washed_out_duration_s=0.0, washed_out_spans=())
    base.update(overrides)
    return SimpleNamespace(**base)


def test_muxer_rejects_sustained_washed_out_frames_with_actionable_timestamps(tmp_path, monkeypatch):
    run, destination = _mux_with_qc(tmp_path, monkeypatch, _qc(
        max_washed_out_duration_s=1.4, washed_out_spans=((1.0, 2.0), (4.0, 5.4)),
    ))
    with pytest.raises(CinematicSkillAutoProduceError) as raised:
        run()
    message = str(raised.value)
    assert "blank or washed-out" in message
    assert "1.40s" in message and "1.0-2.0s" in message and "4.0-5.4s" in message
    assert not destination.exists()
    assert not list(tmp_path.glob("*.part.mp4"))
    bundles = list((tmp_path / "diagnostics" / "auto-produce").glob("visual-qc-failure-*"))
    assert len(bundles) == 1
    bundle = bundles[0]
    assert (bundle / "silent-video.mp4").read_bytes() == b"silent"
    report = json.loads((bundle / "visual-qc-report.json").read_text(encoding="utf-8"))
    assert report["washed_out_spans"] == [[1.0, 2.0], [4.0, 5.4]]
    assert len(report["frame_samples"]) == 6
    assert all((bundle / item["file"]).is_file() for item in report["frame_samples"])


def test_washed_out_rejection_leaves_an_earlier_valid_output_untouched(tmp_path, monkeypatch):
    previous = tmp_path / "previous-valid.mp4"
    previous.write_bytes(b"earlier valid render")
    run, destination = _mux_with_qc(tmp_path, monkeypatch, _qc(
        max_washed_out_duration_s=1.4, washed_out_spans=((3.0, 4.4),),
    ))
    with pytest.raises(CinematicSkillAutoProduceError, match="washed-out"):
        run()
    assert previous.read_bytes() == b"earlier valid render"
    assert not destination.exists()
    assert sorted(p.name for p in tmp_path.glob("*.mp4")) == ["previous-valid.mp4", "silent.mp4"]


def test_muxer_never_overwrites_an_existing_destination_even_when_qc_would_pass(tmp_path, monkeypatch):
    run, destination = _mux_with_qc(tmp_path, monkeypatch, _qc())
    destination.write_bytes(b"user's existing file")
    with pytest.raises(CinematicSkillAutoProduceError, match="refusing to overwrite"):
        run()
    assert destination.read_bytes() == b"user's existing file"


def test_muxer_publishes_when_washed_out_run_is_below_the_sustained_threshold(tmp_path, monkeypatch):
    run, destination = _mux_with_qc(tmp_path, monkeypatch, _qc(
        max_washed_out_duration_s=0.6, washed_out_spans=((3.4, 4.0),),
    ))
    run()
    assert destination.read_bytes() == b"muxed"
    assert not list(tmp_path.glob("*.part.mp4"))


def test_muxer_accepts_clean_qc_and_legacy_qc_objects_without_washed_out_fields(tmp_path, monkeypatch):
    legacy = SimpleNamespace(max_black_duration_s=0.0, max_freeze_duration_s=0.0)
    run, destination = _mux_with_qc(tmp_path, monkeypatch, legacy)
    run()
    assert destination.read_bytes() == b"muxed"


def test_black_gate_still_applies_alongside_the_new_washed_out_gate(tmp_path, monkeypatch):
    run, destination = _mux_with_qc(tmp_path, monkeypatch, _qc(max_black_duration_s=1.2))
    with pytest.raises(CinematicSkillAutoProduceError, match="sustained black interval"):
        run()
    assert not destination.exists()


def test_muxer_accepts_the_films_intentional_end_fade_to_black(tmp_path, monkeypatch):
    # 8.0 s video; black from 6.6 s to the end is the engine's closing fade.
    run, destination = _mux_with_qc(tmp_path, monkeypatch, _qc(
        max_black_duration_s=1.4, black_spans=((6.6, 8.0),),
    ))
    run()
    assert destination.read_bytes() == b"muxed"


def test_muxer_accepts_start_fade_in_and_end_fade_together(tmp_path, monkeypatch):
    run, destination = _mux_with_qc(tmp_path, monkeypatch, _qc(
        max_black_duration_s=1.4, black_spans=((0.0, 0.8), (6.6, 8.0)),
    ))
    run()
    assert destination.exists()


def test_muxer_still_rejects_interior_black_even_with_an_end_fade(tmp_path, monkeypatch):
    run, destination = _mux_with_qc(tmp_path, monkeypatch, _qc(
        max_black_duration_s=1.4, black_spans=((3.0, 4.2), (6.6, 8.0)),
    ))
    with pytest.raises(CinematicSkillAutoProduceError, match=r"sustained black interval \(1\.20s\)"):
        run()
    assert not destination.exists()
    assert not list(tmp_path.glob("*.part.mp4"))


def test_muxer_rejects_an_over_long_closing_black(tmp_path, monkeypatch):
    run, destination = _mux_with_qc(tmp_path, monkeypatch, _qc(
        max_black_duration_s=4.0, black_spans=((4.0, 8.0),),
    ))
    with pytest.raises(CinematicSkillAutoProduceError, match="sustained black interval"):
        run()
    assert not destination.exists()


def test_muxer_rejects_a_black_opening_longer_than_the_fade_in(tmp_path, monkeypatch):
    run, destination = _mux_with_qc(tmp_path, monkeypatch, _qc(
        max_black_duration_s=2.4, black_spans=((0.0, 2.4),),
    ))
    with pytest.raises(CinematicSkillAutoProduceError, match=r"sustained black interval \(2\.40s\)"):
        run()
    assert not destination.exists()


def test_muxer_rejects_a_video_that_is_black_from_start_to_end(tmp_path, monkeypatch):
    run, destination = _mux_with_qc(tmp_path, monkeypatch, _qc(
        max_black_duration_s=8.0, black_spans=((0.0, 8.0),),
    ))
    with pytest.raises(CinematicSkillAutoProduceError, match="sustained black interval"):
        run()
    assert not destination.exists() and not list(tmp_path.glob("*.part.mp4"))


def test_auto_produce_defaults_to_full_frame_cover_for_still_images(tmp_path):
    workflow = CinematicSkillAutoProduceWorkflow(_ffmpeg(tmp_path))
    assert workflow._film_builder._image_fit == "cover"
