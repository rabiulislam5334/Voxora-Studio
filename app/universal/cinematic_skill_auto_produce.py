"""Voice-led Cinematic Skill Auto Produce vertical slice.

This workflow starts from a user-supplied script and narration audio. It probes
the real audio duration, aligns the exact script locally, builds a Film from
measured narration cues, renders frames, and muxes the supplied audio track.
It intentionally does not invoke TTS, paid APIs, or remote services.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import shutil
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, Optional, Sequence

from app.audio.ffmpeg_tool import FFmpegTool
from app.audio.visual_qc import (
    MAX_WASHED_OUT_SECONDS, inspect_visual_anomalies, sustained_black_seconds,
)
from app.core.exceptions import MediaError
from app.universal.cinematic_skill_adapter import (
    CinematicSkillRenderCoordinator,
    CinematicSkillRenderResult,
)
from app.universal.cinematic_skill_alignment import StableTsNarrationAligner
from app.universal.cinematic_skill_builder import CinematicSkillFilmBuilder, CinematicSkillVisualLayer
from app.universal.object_motion_presets import (
    ObjectMotionPresetError,
    build_object_motion_preset,
    object_motion_preset_for_intent,
)
from app.universal.director_auto_produce_handoff import (
    DirectorHandoffError,
    build_cinematic_skill_handoff,
)
from app.universal.production_director import DirectorIntent
from app.universal.character_action_auto_produce import (
    CharacterActionAutoProduceError,
    CharacterActionOverlay,
    render_character_action_overlays,
)
from app.universal.director_visual_acquisition import (
    DirectorVisualResolution,
    ShotVisualAcquisitionError,
    resolve_director_plan_visuals,
)
from app.universal.auto_produce_captions import (
    CaptionError,
    CaptionOptions,
    CaptionOutputs,
    build_caption_cues,
    build_caption_report,
    caption_sidecar_paths,
    probe_burn_in_support,
    publish_text_files,
    run_caption_qc,
    serialize_caption_report,
    serialize_srt,
    serialize_vtt,
)
from app.universal.video_footage_auto_produce import (
    VideoFootageClip, VideoFootageError, composite_video_footage,
    director_shot_spans, frame_span,
)
from app.universal.wikimedia_commons import WikimediaCommonsAcquirer
from app.universal.visual_attribution_manifest import serialize_visual_attribution_manifest
from app.universal.render_orchestrator import RenderGraph, RenderStage, SequentialRenderOrchestrator
from app.workers.cancel import CancelToken


def _attach_resolved_visual(shot, resolution):
    """Attach one verified still or a complete discovered layer group."""
    if resolution.status not in {"selected", "generated"}:
        raise CinematicSkillAutoProduceError(
            f"cannot attach a visual for resolution status {resolution.status!r}"
        )
    if not resolution.asset_id or not resolution.asset_path:
        raise CinematicSkillAutoProduceError(
            "resolved visual is missing its asset ID or local path"
        )
    if getattr(resolution, "media_kind", "image") == "video":
        # The Film keeps its profile-compatible fallback for this shot; the verified
        # clip replaces exactly its frame span after the Film render (FFmpeg step).
        return shot
    # Keep kinds such as evidence intact so the Film builder can apply their
    # dedicated native treatment (e.g. paper exhibit + FilmFrame overlay).
    if resolution.visual_layers:
        if len(resolution.visual_layers) < 2:
            raise CinematicSkillAutoProduceError(
                "a discovered visual-layer group must contain at least two layers"
            )
        layers = tuple(
            CinematicSkillVisualLayer(
                element_id=f"asset-{item.asset_id}",
                image_path=item.asset_path,
                depth=item.depth,
                x=item.x,
                y=item.y,
                width=item.width,
                height=item.height,
                layer_order=item.layer_order,
            )
            for item in resolution.visual_layers
        )
        return replace(shot, image_path=None, visual_layers=layers)
    resolved = replace(shot, image_path=resolution.asset_path)
    if resolved.scene_motion is not None:
        intent = resolved.scene_motion.extra.get("director_intent")
        try:
            preset = object_motion_preset_for_intent(intent)
            motion = build_object_motion_preset(
                resolved.scene_motion,
                preset=preset,
            )
        except ObjectMotionPresetError as exc:
            raise CinematicSkillAutoProduceError(
                f"cannot apply the Director object-motion preset: {exc}"
            ) from exc
        resolved = replace(resolved, scene_motion=motion)
    return resolved


class CinematicSkillAutoProduceError(RuntimeError):
    """Raised when supplied script/audio cannot be produced safely."""


@dataclass(frozen=True)
class SuppliedNarrationMuxResult:
    video_codec: str
    audio_codec: str


class SuppliedNarrationMuxer:
    """Mux the original supplied audio into a rendered Film using FFmpeg.

    The Film's frame-quantized duration is authoritative for the MP4 container.
    If it exceeds the source audio by less than one frame, silence is padded at
    the tail; spoken samples are never time-stretched or shifted.
    """

    def __init__(
        self, ffmpeg: FFmpegTool, *, diagnostics_dir: Optional[Path] = None,
    ) -> None:
        if not isinstance(ffmpeg, FFmpegTool):
            raise TypeError("ffmpeg must be an FFmpegTool")
        self._ffmpeg = ffmpeg
        self._diagnostics_dir = Path(diagnostics_dir) if diagnostics_dir is not None else None

    def _preserve_visual_qc_diagnostics(
        self, silent_video: Path, *, spans, longest_seconds: float,
        duration: float, fps: int,
    ) -> Optional[Path]:
        """Keep a compact, silent evidence bundle when visual QC rejects a render."""
        if self._diagnostics_dir is None:
            return None
        failure_dir = None
        try:
            self._diagnostics_dir.mkdir(parents=True, exist_ok=True)
            failure_dir = Path(tempfile.mkdtemp(
                prefix="visual-qc-failure-", dir=str(self._diagnostics_dir),
            ))
            # The muxer stream-copies video, so this silent source contains the exact
            # rejected video frames without retaining the user's narration audio.
            silent_copy = failure_dir / "silent-video.mp4"
            shutil.copy2(silent_video, silent_copy)
            frame_samples = []
            for span_index, (start, end) in enumerate(tuple(spans)[:4], start=1):
                span_start = max(0.0, min(float(start), max(0.0, duration - 1.0 / fps)))
                span_end = max(span_start, min(float(end), duration))
                inset = min(0.05, max(0.0, (span_end - span_start) / 4.0))
                candidates = (
                    span_start + inset,
                    (span_start + span_end) / 2.0,
                    span_end - inset,
                )
                seen = set()
                for sample_index, timestamp in enumerate(candidates, start=1):
                    timestamp = max(0.0, min(
                        float(timestamp), max(0.0, duration - 1.0 / fps),
                    ))
                    key = round(timestamp, 3)
                    if key in seen:
                        continue
                    seen.add(key)
                    frame_path = failure_dir / (
                        f"span-{span_index:02d}-frame-{sample_index:02d}-at-{key:.3f}s.jpg"
                    )
                    try:
                        self._ffmpeg.run_args(
                            [
                                str(self._ffmpeg.require()), "-hide_banner", "-loglevel", "error",
                                "-nostdin", "-y", "-ss", f"{key:.3f}", "-i", str(silent_copy),
                                "-frames:v", "1", "-q:v", "2", str(frame_path),
                            ],
                            timeout=90.0,
                        )
                        if frame_path.is_file() and frame_path.stat().st_size > 0:
                            frame_samples.append({
                                "time_seconds": key,
                                "span_index": span_index,
                                "file": frame_path.name,
                            })
                    except Exception as exc:  # diagnostics must never mask the QC failure
                        logging.getLogger(__name__).warning(
                            "Could not extract visual-QC diagnostic frame at %.3fs: %s",
                            key, exc,
                        )
            report = {
                "reason": "sustained_blank_or_washed_out_frames",
                "duration_seconds": duration,
                "fps": fps,
                "longest_washed_out_seconds": longest_seconds,
                "washed_out_spans": [
                    [float(start), float(end)] for start, end in tuple(spans)[:4]
                ],
                "video_source": "silent-video.mp4",
                "muxed_video_stream_was_stream_copied": True,
                "frame_samples": frame_samples,
                "note": "Local diagnostic only; narration audio is intentionally not retained.",
            }
            (failure_dir / "visual-qc-report.json").write_text(
                json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            return failure_dir
        except Exception as exc:  # best effort; preserve the original production failure
            logging.getLogger(__name__).warning(
                "Could not preserve visual-QC diagnostics: %s", exc,
            )
            return failure_dir if failure_dir is not None and failure_dir.exists() else None

    def render(
        self,
        silent_video: Path,
        narration_audio: Path,
        audio_settings,
        destination: Path,
        plan,
        *,
        cancel: Optional[CancelToken] = None,
        on_progress: Optional[Callable[[float, str], None]] = None,
    ) -> SuppliedNarrationMuxResult:
        del audio_settings  # Sound-design mixing is a later, explicit pipeline stage.
        silent_video = Path(silent_video)
        narration_audio = Path(narration_audio)
        destination = Path(destination)
        if not silent_video.is_file() or not narration_audio.is_file():
            raise CinematicSkillAutoProduceError("rendered video and supplied narration must both exist")
        fps = getattr(plan, "fps", None)
        frames = getattr(plan, "total_frames", None)
        if (
            isinstance(fps, bool) or not isinstance(fps, int) or fps <= 0
            or isinstance(frames, bool) or not isinstance(frames, int) or frames <= 0
        ):
            raise CinematicSkillAutoProduceError("mux timeline must contain positive fps and frame count")
        duration = frames / fps
        if not math.isfinite(duration) or duration <= 0:
            raise CinematicSkillAutoProduceError("mux timeline duration is invalid")
        if destination.exists() or destination.is_symlink():
            raise CinematicSkillAutoProduceError("refusing to overwrite an existing output")
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.stem}.voxora-mux-",
            suffix=".part.mp4",
            dir=str(destination.parent),
        )
        os.close(fd)
        temporary = Path(temporary_name)
        temporary.unlink()
        try:
            if cancel is not None:
                cancel.raise_if_cancelled()
            if on_progress:
                on_progress(0.05, "Muxing supplied narration")
            args = [
                str(self._ffmpeg.require()), "-hide_banner", "-loglevel", "error",
                "-nostdin", "-n", "-i", str(silent_video), "-i", str(narration_audio),
                "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k", "-af", "apad",
                "-t", f"{duration:.9f}", "-movflags", "+faststart", str(temporary),
            ]
            self._ffmpeg.run_args(args, cancel=cancel, timeout=max(300.0, duration * 8))
            if cancel is not None:
                cancel.raise_if_cancelled()
            if not temporary.is_file() or temporary.stat().st_size <= 0:
                raise CinematicSkillAutoProduceError("FFmpeg did not create a muxed MP4")
            media = self._ffmpeg.probe_structured(temporary, cancel=cancel)
            video = next((item for item in media.streams if item.codec_type == "video"), None)
            audio = next((item for item in media.streams if item.codec_type == "audio"), None)
            if video is None or audio is None:
                raise CinematicSkillAutoProduceError("final MP4 must contain both video and narration audio")
            if video.codec_name != "h264" or audio.codec_name != "aac":
                raise CinematicSkillAutoProduceError("final MP4 codecs failed H.264/AAC validation")
            duration_tolerance = (1.0 / fps) + 0.04
            if video.duration_s is not None and abs(video.duration_s - duration) > duration_tolerance:
                raise CinematicSkillAutoProduceError("final video duration does not match the Film timeline")
            if audio.duration_s is not None and abs(audio.duration_s - duration) > duration_tolerance:
                raise CinematicSkillAutoProduceError(
                    "final narration duration does not match the Film timeline"
                )
            if (
                getattr(media, "format_duration_s", None) is not None
                and abs(media.format_duration_s - duration) > duration_tolerance
            ):
                raise CinematicSkillAutoProduceError(
                    "final MP4 container duration does not match the Film timeline"
                )
            try:
                frame_info = self._ffmpeg.probe_frame_timestamps(
                    temporary, expected_fps=fps, cancel=cancel,
                )
            except MediaError as exc:
                raise CinematicSkillAutoProduceError(
                    f"final MP4 frame inspection failed: {exc}"
                ) from exc
            if frame_info.frame_count != frames:
                raise CinematicSkillAutoProduceError(
                    f"final MP4 decoded {frame_info.frame_count} frames; expected {frames}"
                )
            if frame_info.missing_timestamp_count:
                raise CinematicSkillAutoProduceError(
                    "final MP4 contains video frames without presentation timestamps"
                )
            if frame_info.non_monotonic_count:
                raise CinematicSkillAutoProduceError(
                    "final MP4 contains non-monotonic video frame timestamps"
                )
            if frame_info.cfr_interval_mismatch_count:
                raise CinematicSkillAutoProduceError(
                    "final MP4 frame timestamps do not match the requested constant frame rate"
                )
            try:
                visual_qc = inspect_visual_anomalies(self._ffmpeg, temporary, cancel=cancel)
            except MediaError as exc:
                raise CinematicSkillAutoProduceError(
                    f"final MP4 visual inspection failed: {exc}"
                ) from exc
            # The Film's own fade-in/fade-out touch the video edges and are legitimate;
            # black anywhere else (or an over-long edge fade) is still rejected.
            black_s = sustained_black_seconds(visual_qc, duration)
            if black_s > 0.75:
                raise CinematicSkillAutoProduceError(
                    "final MP4 contains a sustained black interval "
                    f"({black_s:.2f}s)"
                )
            # Blank / washed-out board frames are a production failure: the Film left
            # part of the timeline without a visual. This runs on the temporary file,
            # so on rejection the finally-block removes it and any previous valid
            # destination is left untouched (os.replace below is never reached).
            washed_s = getattr(visual_qc, "max_washed_out_duration_s", 0.0)
            if washed_s > MAX_WASHED_OUT_SECONDS:
                spans = getattr(visual_qc, "washed_out_spans", ())
                where = ", ".join(f"{a:.1f}-{b:.1f}s" for a, b in spans[:4])
                diagnostics = self._preserve_visual_qc_diagnostics(
                    silent_video, spans=spans, longest_seconds=washed_s,
                    duration=duration, fps=fps,
                )
                diagnostics_note = (
                    f"; silent diagnostic frames saved to {diagnostics}"
                    if diagnostics is not None else ""
                )
                raise CinematicSkillAutoProduceError(
                    "final MP4 contains sustained blank or washed-out frames "
                    f"(longest {washed_s:.2f}s{'; at ' + where if where else ''}); "
                    "part of the timeline has no scene visual" + diagnostics_note
                )
            # Freeze detection is advisory: intentional still illustrations can
            # legitimately produce long unchanged intervals in a cinematic edit.
            freeze_intervals = getattr(visual_qc, "freeze_intervals", ())
            if freeze_intervals:
                logging.getLogger(__name__).warning(
                    "Final MP4 visual QC found %s frozen interval(s); longest %.2fs",
                    freeze_intervals, getattr(visual_qc, "max_freeze_duration_s", 0.0),
                )
            os.replace(temporary, destination)
            if on_progress:
                on_progress(1.0, "Supplied narration mux complete")
            return SuppliedNarrationMuxResult(video.codec_name, audio.codec_name)
        finally:
            temporary.unlink(missing_ok=True)


@dataclass(frozen=True)
class CinematicSkillAutoProduceResult:
    render: CinematicSkillRenderResult
    narration_duration_seconds: float
    aligned_line_count: int
    aligned_word_count: int
    language: str
    visual_resolution: Optional[DirectorVisualResolution] = None
    visual_attribution_manifest: Optional[Path] = None
    captions: Optional[CaptionOutputs] = None


class CinematicSkillAutoProduceWorkflow:
    """Coordinate supplied script + audio → measured Film → complete MP4."""

    def __init__(
        self,
        ffmpeg: FFmpegTool,
        *,
        aligner=None,
        film_builder=None,
        renderer=None,
        visual_resolver=None,
    ) -> None:
        if not isinstance(ffmpeg, FFmpegTool):
            raise TypeError("ffmpeg must be an FFmpegTool")
        self._ffmpeg = ffmpeg
        self._aligner = aligner or StableTsNarrationAligner()
        self._film_builder = film_builder or CinematicSkillFilmBuilder()
        self._renderer = renderer or CinematicSkillRenderCoordinator()
        self._visual_resolver = visual_resolver or resolve_director_plan_visuals
        if not callable(getattr(self._aligner, "align", None)):
            raise TypeError("aligner must provide align(...)")
        if not callable(getattr(self._film_builder, "build", None)):
            raise TypeError("film_builder must provide build(...)")
        if not callable(getattr(self._renderer, "render", None)):
            raise TypeError("renderer must provide render(...)")
        if not callable(self._visual_resolver):
            raise TypeError("visual_resolver must be callable")

    def _prepare_captions(self, *, doc, script, language, audio_path, duration, options, paths):
        """Build, serialize and QC caption sidecars before any rendering starts."""
        try:
            cues = build_caption_cues(
                sorted(doc.lines.values(), key=lambda line: line.start_seconds), options,
            )
            if not cues:
                raise CaptionError("no caption cues could be built from the script")
            srt_text, vtt_text = serialize_srt(cues), serialize_vtt(cues)
            qc = run_caption_qc(
                script=script, srt_text=srt_text, vtt_text=vtt_text, cues=cues,
                narration_duration_seconds=duration, options=options,
            )
        except (CaptionError, AttributeError, TypeError) as exc:
            raise CinematicSkillAutoProduceError(f"could not build captions: {exc}") from exc
        digest = hashlib.sha256()
        with Path(audio_path).open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        try:
            exe = str(self._ffmpeg.require())
            probe = probe_burn_in_support(self._ffmpeg.run_args, exe)
        except Exception:  # noqa: BLE001 - informational probe must never block a render
            probe = probe_burn_in_support(lambda _args: (_ for _ in ()).throw(OSError("unavailable")), "")
        srt_path, vtt_path, report_path = paths
        report = build_caption_report(
            script=script, cues=cues, srt_text=srt_text, vtt_text=vtt_text, qc=qc,
            options=options, narration_duration_seconds=duration,
            narration_audio_sha256=digest.hexdigest(),
            narration_file_name=Path(audio_path).name, language=language,
            aligner_name=type(self._aligner).__name__,
            aligner_model_size=getattr(self._aligner, "model_size", None),
            srt_name=srt_path.name, vtt_name=vtt_path.name, burn_in=probe,
        )
        return {
            "srt_text": srt_text, "vtt_text": vtt_text,
            "report_text": serialize_caption_report(report),
            "srt_path": srt_path, "vtt_path": vtt_path, "report_path": report_path,
            "outputs": CaptionOutputs(
                srt=srt_path, vtt=vtt_path, report=report_path, cue_count=len(cues),
                qc_status=qc.status, error_count=qc.error_count,
                warning_count=qc.warning_count,
                uncertain_cue_count=sum(1 for c in cues if c.uncertain),
            ),
        }

    def run(
        self,
        *,
        script: str,
        narration_audio: str | Path,
        language: str,
        project_dir: str | Path,
        destination: str | Path,
        fps: int = 30,
        width: int = 1280,
        height: int = 720,
        look: str = "studio",
        director_plan=None,
        narration_source=None,
        profile_id: Optional[str] = None,
        director_plan_approved: bool = False,
        profile=None,
        asset_library=None,
        generation_runtime=None,
        visual_provider_id: Optional[str] = None,
        allow_network: bool = False,
        allow_api_key: bool = False,
        commons_acquirer: Optional[WikimediaCommonsAcquirer] = None,
        allow_commons_acquisition: bool = False,
        character_actions: Optional[Sequence[CharacterActionOverlay]] = None,
        captions: bool = False,
        caption_options: Optional[CaptionOptions] = None,
        caption_destination: Optional[str | Path] = None,
        cancel: Optional[CancelToken] = None,
        on_progress: Optional[Callable[[float, str], None]] = None,
    ) -> CinematicSkillAutoProduceResult:
        """Run the supplied-narration pipeline as a sequential render graph."""
        if on_progress is not None and not callable(on_progress):
            raise TypeError("on_progress must be callable")
        workspace_holder: dict[str, Optional[Path]] = {"path": None}

        def validate_inputs(context, outputs, token, progress):
            if not isinstance(script, str) or not script.strip():
                raise CinematicSkillAutoProduceError("script must not be empty")
            if not isinstance(language, str) or not language.strip():
                raise CinematicSkillAutoProduceError("language is required (for example 'en' or 'bn')")
            audio_path = Path(narration_audio).expanduser().resolve()
            if not audio_path.is_file():
                raise CinematicSkillAutoProduceError("supplied narration audio file does not exist")
            manifest_path = Path(destination).expanduser().resolve().with_suffix(".visual-sources.json")
            if director_plan is not None and profile is not None and (
                manifest_path.exists() or manifest_path.is_symlink()
            ):
                raise CinematicSkillAutoProduceError("refusing to overwrite an existing visual attribution manifest")
            caption_paths = None
            if not isinstance(captions, bool):
                raise CinematicSkillAutoProduceError("captions must be a boolean")
            if caption_options is not None and not isinstance(caption_options, CaptionOptions):
                raise CinematicSkillAutoProduceError("caption_options must be CaptionOptions")
            if captions:
                caption_paths = caption_sidecar_paths(
                    destination if caption_destination is None else caption_destination
                )
                for existing in caption_paths:
                    if existing.exists() or existing.is_symlink():
                        raise CinematicSkillAutoProduceError(
                            f"refusing to overwrite existing caption file {existing.name}; "
                            "move it or choose another destination"
                        )
            if token is not None:
                token.raise_if_cancelled()
            if (profile is None) != (asset_library is None):
                raise CinematicSkillAutoProduceError(
                    "profile and asset_library must be supplied together for Director visual resolution"
                )
            if profile is None and (
                generation_runtime is not None or visual_provider_id is not None
                or allow_network or allow_api_key
            ):
                raise CinematicSkillAutoProduceError(
                    "visual generation options require both profile and asset_library"
                )
            if character_actions is not None and not isinstance(character_actions, (tuple, list)):
                raise CinematicSkillAutoProduceError("character_actions must be a sequence of CharacterActionOverlay values")
            if character_actions and director_plan is None:
                raise CinematicSkillAutoProduceError("character_actions require an approved DirectorPlan")
            if not isinstance(allow_network, bool) or not isinstance(allow_api_key, bool):
                raise CinematicSkillAutoProduceError("visual network/API-key consent flags must be booleans")
            if not isinstance(allow_commons_acquisition, bool):
                raise CinematicSkillAutoProduceError("Commons acquisition consent must be a boolean")
            if allow_commons_acquisition and (
                director_plan is None or profile is None or asset_library is None
                or not isinstance(commons_acquirer, WikimediaCommonsAcquirer)
            ):
                raise CinematicSkillAutoProduceError(
                    "Commons acquisition requires a DirectorPlan, active profile, asset library and acquirer"
                )
            if progress:
                progress(0.1, "Inspecting supplied narration")
            info = self._ffmpeg.probe(audio_path, cancel=token)
            if not info.has_audio or info.duration_s is None or info.duration_s <= 0:
                raise CinematicSkillAutoProduceError(
                    "supplied file has no readable audio stream or duration"
                )
            if progress:
                progress(0.35, "Preparing local production workspace")
            project_root = Path(project_dir).expanduser().resolve()
            project_root.mkdir(parents=True, exist_ok=True)
            workspace = Path(tempfile.mkdtemp(
                prefix="voxora-auto-produce-", dir=str(project_root)
            ))
            workspace_holder["path"] = workspace
            if progress:
                progress(1.0, "Narration inspected")
            return {
                "audio_path": audio_path,
                "audio_info": info,
                "workspace": workspace,
                "diagnostics_root": project_root / "diagnostics" / "auto-produce",
                "manifest_path": manifest_path,
                "caption_paths": caption_paths,
            }

        def prepare_visuals(context, outputs, token, progress):
            validated = outputs["validate_inputs"]
            audio_path = validated["audio_path"]
            info = validated["audio_info"]
            workspace = validated["workspace"]
            if progress:
                progress(0.05, "Aligning script to narration locally")
            doc = self._aligner.align(
                script=script,
                audio_path=audio_path,
                language=language.strip(),
                project_dir=workspace,
                audio_duration_seconds=info.duration_s,
            )
            if token is not None:
                token.raise_if_cancelled()
            visual_resolution = None
            if progress:
                progress(
                    0.12,
                    "Resolving approved Director visuals" if profile is not None
                    else "Building narration-led film",
                )
            if director_plan is None:
                if (
                    narration_source is not None or profile_id is not None or director_plan_approved
                    or profile is not None or asset_library is not None
                    or generation_runtime is not None or visual_provider_id is not None
                ):
                    raise CinematicSkillAutoProduceError(
                        "Director handoff or visual-resolution metadata was supplied without a DirectorPlan"
                    )
                film = self._film_builder.build(doc, look=look, fps=fps)
            else:
                try:
                    director_shots = build_cinematic_skill_handoff(
                        director_plan,
                        script=script,
                        profile_id=profile_id,
                        narration_doc=doc,
                        narration_source=narration_source,
                        approved=director_plan_approved,
                        fps=fps,
                    )
                except DirectorHandoffError as exc:
                    raise CinematicSkillAutoProduceError(
                        f"Director plan cannot enter Auto Produce: {exc}"
                    ) from exc
                character_shot_ids = {
                    item.director_shot_id for item in director_shots
                    if item.kind == "character_action"
                }
                unsupported_actions = tuple(
                    shot.shot_id for shot in director_plan.shots
                    if shot.intent is DirectorIntent.CHARACTER_ACTION
                    and "walk_cycle" not in shot.action_cues
                )
                if unsupported_actions:
                    raise CinematicSkillAutoProduceError(
                        "the current character rig supports walk_cycle only; unsupported action shot(s): "
                        + ", ".join(unsupported_actions)
                    )
                supplied_character_ids = {
                    item.director_shot_id for item in (character_actions or ())
                    if isinstance(item, CharacterActionOverlay)
                }
                if character_shot_ids != supplied_character_ids and (character_shot_ids or supplied_character_ids):
                    raise CinematicSkillAutoProduceError(
                        "every CHARACTER_ACTION shot requires exactly one explicit layered CharacterActionOverlay; "
                        "a flattened still image is not an animation rig"
                    )
                if profile is not None:
                    if getattr(profile, "profile_id", None) != profile_id:
                        raise CinematicSkillAutoProduceError(
                            "active ChannelProfile does not match profile_id"
                        )
                    resolver_extra = {}
                    try:
                        has_video_assets = any(
                            item.kind == "video" for item in asset_library.load_catalog().assets
                        )
                    except Exception:
                        has_video_assets = False
                    if has_video_assets or allow_commons_acquisition:
                        total_for_spans = max(1, math.ceil(float(doc.duration) * fps - 1e-9))
                        try:
                            measured_spans = director_shot_spans(director_shots, doc)
                        except VideoFootageError as exc:
                            raise CinematicSkillAutoProduceError(
                                f"cannot measure Director shot spans: {exc}"
                            ) from exc
                        resolver_extra["shot_durations"] = {
                            shot_id: (end - start) / fps
                            for shot_id, span in measured_spans.items()
                            for start, end in (frame_span(span, fps, total_for_spans),)
                            if end > start
                        }
                    try:
                        visual_resolution = self._visual_resolver(
                            director_plan,
                            script=script,
                            narration_source=narration_source,
                            profile=profile,
                            asset_library=asset_library,
                            approved=director_plan_approved,
                            generation_runtime=generation_runtime,
                            provider_id=visual_provider_id,
                            allow_network=allow_network,
                            allow_api_key=allow_api_key,
                            output_width=width,
                            output_height=height,
                            commons_acquirer=commons_acquirer,
                            allow_commons_acquisition=allow_commons_acquisition,
                            **resolver_extra,
                            cancel=token,
                            progress=(
                                (lambda event: progress(
                                    0.12 + 0.18 * max(
                                        0.0,
                                        min(
                                            1.0,
                                            float(getattr(event, "completed", 0))
                                            / max(1, int(getattr(event, "total", 0))),
                                        ),
                                    ),
                                    getattr(event, "message", "")
                                    or getattr(event, "stage", "Generating visual"),
                                )) if progress else None
                            ),
                        )
                    except ShotVisualAcquisitionError as exc:
                        raise CinematicSkillAutoProduceError(
                            f"Director visual resolution failed: {exc}"
                        ) from exc
                    if not isinstance(visual_resolution, DirectorVisualResolution):
                        raise CinematicSkillAutoProduceError(
                            "visual resolver returned an invalid resolution object"
                        )
                    if (
                        visual_resolution.plan_id != director_plan.plan_id
                        or visual_resolution.source_fingerprint != director_plan.source_fingerprint
                        or visual_resolution.profile_id != director_plan.profile_id
                    ):
                        raise CinematicSkillAutoProduceError(
                            "visual resolution provenance does not match the approved DirectorPlan"
                        )
                    expected_shot_ids = tuple(item.shot_id for item in director_plan.shots)
                    resolved_shot_ids = tuple(item.shot_id for item in visual_resolution.shots)
                    if resolved_shot_ids != expected_shot_ids:
                        raise CinematicSkillAutoProduceError(
                            "visual resolution must contain every Director shot exactly once and in order"
                        )
                    unresolved = tuple(
                        item for item in visual_resolution.shots
                        if item.status == "unresolved"
                    )
                    if unresolved:
                        logging.getLogger(__name__).warning(
                            "%s Director shot(s) have no verified still; using clearly labelled "
                            "abstract procedural visuals instead: %s",
                            len(unresolved),
                            ", ".join(item.shot_id for item in unresolved),
                        )
                    resolution_by_shot = {
                        item.shot_id: item for item in visual_resolution.shots
                    }
                    resolved_director_shots = []
                    for item in director_shots:
                        resolution = resolution_by_shot.get(item.director_shot_id)
                        if resolution is None:
                            raise CinematicSkillAutoProduceError(
                                "a Film shot is missing its Director visual resolution"
                            )
                        if resolution.status in {"selected", "generated"}:
                            item = _attach_resolved_visual(item, resolution)
                        elif resolution.status == "unresolved":
                            if resolution.asset_id is not None or resolution.asset_path is not None:
                                raise CinematicSkillAutoProduceError(
                                    "unresolved visual results must not carry an asset ID or path"
                                )
                        else:
                            raise CinematicSkillAutoProduceError(
                                f"unsupported visual resolution status: {resolution.status!r}"
                            )
                        resolved_director_shots.append(item)
                    director_shots = tuple(resolved_director_shots)
                if progress and profile is not None:
                    progress(0.34, "Building narration-led film")
                film = self._film_builder.build(
                    doc, shots=director_shots, look=look, fps=fps,
                )
            manifest_text = None
            if visual_resolution is not None:
                try:
                    manifest_text = serialize_visual_attribution_manifest(
                        visual_resolution, asset_library.load_catalog()
                    )
                except (TypeError, ValueError) as exc:
                    raise CinematicSkillAutoProduceError(
                        f"could not prepare visual attribution manifest: {exc}"
                    ) from exc
            caption_bundle = None
            if captions:
                caption_bundle = self._prepare_captions(
                    doc=doc, script=script, language=language.strip(),
                    audio_path=audio_path, duration=info.duration_s,
                    options=caption_options or CaptionOptions(),
                    paths=validated["caption_paths"],
                )
            if progress:
                progress(1.0, "Narration and approved visuals prepared")
            video_clips = ()
            if visual_resolution is not None:
                video_clips = tuple(
                    VideoFootageClip(item.shot_id, item.asset_path)
                    for item in visual_resolution.shots
                    if item.status in {"selected", "generated"}
                    and getattr(item, "media_kind", "image") == "video"
                )
            return {
                "video_clips": video_clips,
                "caption_bundle": caption_bundle,
                "doc": doc,
                "film": film,
                "visual_resolution": visual_resolution,
                "visual_attribution_manifest_text": manifest_text,
                "director_shots": tuple(director_shots) if director_plan is not None else (),
            }

        def render_video(context, outputs, token, progress):
            validated = outputs["validate_inputs"]
            prepared = outputs["prepare_visuals"]
            film = prepared["film"]
            frame_count = max(1, math.ceil(float(film.duration) * film.fps - 1e-9))
            timeline = SimpleNamespace(
                fps=film.fps, width=width, height=height, total_frames=frame_count,
            )
            if progress:
                progress(0.02, "Rendering and assembling MP4")
            character_actions_for_run = tuple(character_actions or ())
            video_clips_for_run = tuple(prepared.get("video_clips", ()))
            if character_actions_for_run or video_clips_for_run:
                silent_base = validated["workspace"] / "auto-produce-base-silent.mp4"
                render = self._renderer.render(
                    film,
                    silent_base,
                    width=width,
                    height=height,
                    doc=prepared["doc"],
                    cancel=token,
                    on_progress=(
                        (lambda fraction, message: progress(
                            0.02 + 0.58 * max(0.0, min(1.0, float(fraction))), message,
                        )) if progress else None
                    ),
                )
                overlaid = silent_base
                if video_clips_for_run:
                    try:
                        overlaid = composite_video_footage(
                            overlaid,
                            video_clips_for_run,
                            spans=director_shot_spans(prepared.get("director_shots", ()), prepared["doc"]),
                            workspace=validated["workspace"] / "video-footage",
                            ffmpeg=self._ffmpeg,
                            fps=fps,
                            width=width,
                            height=height,
                            total_frames=frame_count,
                            cancel=token,
                            on_progress=(
                                (lambda fraction, message: progress(
                                    0.60 + 0.10 * max(0.0, min(1.0, float(fraction))), message,
                                )) if progress else None
                            ),
                        )
                    except VideoFootageError as exc:
                        raise CinematicSkillAutoProduceError(
                            f"Video footage compositing failed: {exc}"
                        ) from exc
                if character_actions_for_run:
                    intervals = {}
                    lines_by_shot = {}
                    for shot in prepared.get("director_shots", ()):
                        if shot.kind == "character_action":
                            lines_by_shot.setdefault(shot.director_shot_id, []).append(shot.line_id)
                    for shot_id, line_ids in lines_by_shot.items():
                        intervals[shot_id] = tuple(
                            (prepared["doc"].lines[line_id].start_seconds,
                             prepared["doc"].lines[line_id].end_seconds)
                            for line_id in line_ids
                        )
                    try:
                        overlaid = render_character_action_overlays(
                            overlaid,
                            character_actions_for_run,
                            shot_intervals=intervals,
                            workspace=validated["workspace"] / "character-actions",
                            ffmpeg=self._ffmpeg,
                            fps=fps,
                            width=width,
                            height=height,
                            cancel=token,
                            on_progress=(
                                (lambda fraction, message: progress(
                                    0.60 + 0.20 * max(0.0, min(1.0, float(fraction))), message,
                                )) if progress else None
                            ),
                        )
                    except CharacterActionAutoProduceError as exc:
                        raise CinematicSkillAutoProduceError(
                            f"Character action rendering failed: {exc}"
                        ) from exc
                mux_result = SuppliedNarrationMuxer(
                    self._ffmpeg, diagnostics_dir=validated["diagnostics_root"],
                ).render(
                    overlaid,
                    validated["audio_path"],
                    object(),
                    Path(destination),
                    timeline,
                    cancel=token,
                    on_progress=(
                        (lambda fraction, message: progress(
                            0.80 + 0.20 * max(0.0, min(1.0, float(fraction))), message,
                        )) if progress else None
                    ),
                )
                digest = hashlib.sha256()
                with Path(destination).open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                render = replace(
                    render,
                    destination=Path(destination),
                    output_sha256=digest.hexdigest(),
                    codec=mux_result.video_codec,
                    audio_included=True,
                )
            else:
                render = self._renderer.render(
                    film,
                    destination,
                    width=width,
                    height=height,
                    doc=prepared["doc"],
                    narration_wav=validated["audio_path"],
                    audio_settings=object(),
                    timeline_plan=timeline,
                    audio_muxer=SuppliedNarrationMuxer(
                        self._ffmpeg, diagnostics_dir=validated["diagnostics_root"],
                    ),
                    cancel=token,
                    on_progress=(
                        (lambda fraction, message: progress(
                            0.02 + 0.98 * max(0.0, min(1.0, float(fraction))),
                            message,
                        )) if progress else None
                    ),
                )
            manifest_text = prepared.get("visual_attribution_manifest_text")
            if manifest_text is not None:
                manifest_path = validated["manifest_path"]
                temporary_manifest = None
                try:
                    with tempfile.NamedTemporaryFile(
                        mode="w", encoding="utf-8", newline="\n",
                        prefix=f".{manifest_path.stem}.", suffix=".tmp",
                        dir=str(manifest_path.parent), delete=False,
                    ) as stream:
                        temporary_manifest = Path(stream.name)
                        stream.write(manifest_text)
                        stream.flush()
                        os.fsync(stream.fileno())
                    if token is not None:
                        token.raise_if_cancelled()
                    os.replace(temporary_manifest, manifest_path)
                except OSError as exc:
                    raise CinematicSkillAutoProduceError(
                        f"could not publish visual attribution manifest: {exc}"
                    ) from exc
                finally:
                    if temporary_manifest is not None:
                        temporary_manifest.unlink(missing_ok=True)
            bundle = prepared.get("caption_bundle")
            if bundle is not None:
                try:
                    publish_text_files(
                        [(bundle["srt_path"], bundle["srt_text"]),
                         (bundle["vtt_path"], bundle["vtt_text"]),
                         (bundle["report_path"], bundle["report_text"])],
                        check_cancel=(token.raise_if_cancelled if token is not None else None),
                    )
                except OSError as exc:
                    raise CinematicSkillAutoProduceError(
                        f"the MP4 was rendered but caption sidecars could not be published: {exc}"
                    ) from exc
            if progress:
                progress(1.0, "Final MP4 rendered and validated")
            return render

        def build_result(context, outputs, token, progress):
            validated = outputs["validate_inputs"]
            prepared = outputs["prepare_visuals"]
            doc = prepared["doc"]
            word_count = sum(len(line.word_timings) for line in doc.lines.values())
            if progress:
                progress(1.0, "Auto Produce complete")
            return CinematicSkillAutoProduceResult(
                render=outputs["render_video"],
                narration_duration_seconds=validated["audio_info"].duration_s,
                aligned_line_count=len(doc.lines),
                aligned_word_count=word_count,
                language=language.strip(),
                visual_resolution=prepared["visual_resolution"],
                visual_attribution_manifest=(
                    validated["manifest_path"]
                    if prepared.get("visual_attribution_manifest_text") is not None else None
                ),
                captions=(prepared["caption_bundle"]["outputs"]
                          if prepared.get("caption_bundle") is not None else None),
            )

        graph = RenderGraph((
            RenderStage("validate_inputs", validate_inputs, weight=1.0),
            RenderStage("prepare_visuals", prepare_visuals,
                        dependencies=("validate_inputs",), weight=4.0),
            RenderStage("render_video", render_video,
                        dependencies=("prepare_visuals",), weight=8.0),
            RenderStage("build_result", build_result,
                        dependencies=("render_video",), weight=0.5),
        ))
        try:
            result = SequentialRenderOrchestrator().run(
                graph,
                context=None,
                cancel=cancel,
                on_progress=on_progress,
            )
            return result.outputs["build_result"]
        finally:
            workspace = workspace_holder["path"]
            if workspace is not None:
                import shutil
                shutil.rmtree(workspace, ignore_errors=True)