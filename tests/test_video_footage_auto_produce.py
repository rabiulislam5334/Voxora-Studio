"""Focused tests for the VXP-10.5 real video-footage slice (real FFmpeg)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.audio.probe import parse_ffprobe_json
from app.universal.asset_library import AssetImportError, VisualAssetLibrary
from app.universal.director_visual_acquisition import (
    ShotVisualAcquisitionError,
    resolve_director_plan_visuals,
)
from app.universal.narration_segmentation import segment_narration
from app.universal.production_director import ProductionDirector
from app.universal.profiles.models import ChannelProfile
from app.universal.video_assets import VideoClipLimits, make_video_validator
from app.universal.video_footage_auto_produce import (
    VideoFootageClip,
    VideoFootageError,
    composite_video_footage,
    director_shot_spans,
)
from app.universal.visual_assets import AssetProvenance
from app.universal.wikimedia_commons import (
    CommonsVideoResult, WikimediaCommonsAcquirer, WikimediaCommonsError,
)

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
pytestmark = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="FFmpeg/FFprobe not available")


class _FFmpeg:
    def require(self):
        return Path(FFMPEG)

    def run_args(self, args, cancel=None, timeout=600.0):
        done = subprocess.run(args, capture_output=True, timeout=timeout)
        if done.returncode != 0:
            raise RuntimeError(done.stderr.decode(errors="replace"))
        return ""

    def probe_structured(self, path, cancel=None, **_):
        done = subprocess.run(
            [FFPROBE, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
            capture_output=True, timeout=60,
        )
        if done.returncode != 0:
            raise RuntimeError(done.stderr.decode(errors="replace"))
        return parse_ffprobe_json(done.stdout.decode())


def _make(path, source, *, seconds, size="640x360", rate=24, audio=False):
    args = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
            "-i", f"{source}=size={size}:rate={rate}"]
    if audio:
        args += ["-f", "lavfi", "-i", "sine=frequency=440"]
    args += ["-t", str(seconds), "-c:v", "libx264", "-pix_fmt", "yuv420p"]
    if audio:
        args += ["-c:a", "aac"]
    subprocess.run([*args, str(path)], check=True, capture_output=True)
    return path


def _mean_rgb(path, seconds):
    raw = subprocess.run(
        [FFMPEG, "-v", "error", "-ss", f"{seconds:.4f}", "-i", str(path), "-frames:v", "1",
         "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        check=True, capture_output=True,
    ).stdout
    return tuple(raw[:3])


def _distance(a, b):
    return sum(abs(x - y) for x, y in zip(a, b))


def _profile():
    return ChannelProfile.from_dict({
        "schema_version": 1, "profile_id": "quasivanta", "display_name": "Quasivanta",
        "visual_defaults": {
            "style_family": "cinematic_scientific_visualization", "style_tags": ["infographics"],
            "mood": ["curious"], "composition_guidance": ["Keep visual claims proportional."],
        },
    })


def _plan():
    script = "Why does the planet move? Its orbit follows gravity."
    source = segment_narration(script, source_id="vxp105-video", total_duration_ms=8000)
    profile = _profile()
    return script, source, profile, ProductionDirector().create_plan(source, profile)


def _library(tmp_path):
    return VisualAssetLibrary(tmp_path / "library")


def _import_clip(library, clip, *, asset_id="clip-planet", tags=("planet", "orbit", "gravity"),
                 source="user-upload"):
    return library.import_video_file(
        clip, validator=make_video_validator(_FFmpeg()), asset_id=asset_id, tags=tags,
        provenance=AssetProvenance(source=source, license="CC BY 4.0",
                                   attribution="Jane Doe", source_uri="https://example.org/clip"),
    )


# --- import -----------------------------------------------------------------

def test_imports_validated_clip_with_provenance_hash_and_duration(tmp_path):
    clip = _make(tmp_path / "clip.mp4", "testsrc2", seconds=3, audio=True)
    library = _library(tmp_path)
    asset = _import_clip(library, clip, source="user-upload")
    assert asset.kind == "video" and asset.media_type == "video/mp4"
    assert (asset.width, asset.height) == (640, 360)
    assert asset.metadata["duration_s"] == pytest.approx(3.0, abs=0.2)
    assert asset.metadata["has_audio"] is True
    assert len(asset.content_sha256) == 64
    assert asset.provenance.attribution == "Jane Doe"
    assert library.verify_asset(asset) and library.resolve_asset_path(asset).suffix == ".mp4"
    assert _import_clip(library, clip) == asset  # idempotent, no duplicate
    assert len(library.load_catalog().assets) == 1


@pytest.mark.parametrize("name,payload", [("fake.mp4", b"not a video at all" * 50), ("empty.mp4", b"")])
def test_rejects_non_video_and_empty_files(tmp_path, name, payload):
    bad = tmp_path / name
    bad.write_bytes(payload)
    library = _library(tmp_path)
    with pytest.raises(AssetImportError):
        _import_clip(library, bad)
    assert library.load_catalog().assets == ()
    assert not any(p.is_file() for p in (tmp_path / "library").rglob("*") if p.name != "catalog.json")


def test_rejects_clip_outside_duration_and_size_limits_and_wrong_extension(tmp_path):
    short = _make(tmp_path / "short.mp4", "testsrc2", seconds=0.5)
    library = _library(tmp_path)
    with pytest.raises(AssetImportError, match="duration"):
        _import_clip(library, short)
    ok = _make(tmp_path / "ok.mp4", "testsrc2", seconds=2)
    with pytest.raises(AssetImportError, match="file size"):
        library.import_video_file(
            ok, validator=make_video_validator(_FFmpeg(), limits=VideoClipLimits(max_bytes=100)),
            asset_id="big",
        )
    mismatched = tmp_path / "actually-mp4.webm"
    shutil.copy(ok, mismatched)
    with pytest.raises(AssetImportError, match="container"):
        _import_clip(library, mismatched)
    txt = tmp_path / "clip.txt"
    txt.write_bytes(ok.read_bytes())
    with pytest.raises(AssetImportError, match="extension"):
        _import_clip(library, txt)


def test_rejects_symlink_source(tmp_path):
    ok = _make(tmp_path / "ok.mp4", "testsrc2", seconds=2)
    link = tmp_path / "link.mp4"
    try:
        os.symlink(ok, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(AssetImportError, match="Symbolic"):
        _import_clip(_library(tmp_path), link)


# --- Director resolution ----------------------------------------------------

def _resolve(tmp_path, library, plan_bundle, **kwargs):
    script, source, profile, plan = plan_bundle
    return resolve_director_plan_visuals(
        plan, script=script, narration_source=source, profile=profile,
        asset_library=library, approved=True, **kwargs,
    )


def test_resolver_selects_real_clip_only_with_measured_timing_and_enough_length(tmp_path):
    bundle = _plan()
    library = _library(tmp_path)
    _import_clip(library, _make(tmp_path / "c.mp4", "testsrc2", seconds=4))
    shot_ids = [s.shot_id for s in bundle[3].shots]
    # no measured timing -> a clip can never be proven long enough -> not used
    assert all(s.media_kind == "image" for s in _resolve(tmp_path, library, bundle).shots)
    enough = _resolve(tmp_path, library, bundle, shot_durations={shot_ids[0]: 3.0})
    first = enough.shots[0]
    assert (first.status, first.media_kind, first.asset_id) == ("selected", "video", "clip-planet")
    assert "never looped" in first.diagnostic and "frozen" in first.diagnostic
    longer_shot = _resolve(tmp_path, library, bundle, shot_durations={shot_ids[0]: 9.0})
    assert longer_shot.shots[0].media_kind == "video"
    assert longer_shot.shots[0].shot_duration_s == pytest.approx(9.0)
    assert longer_shot.shots[0].media_duration_s == pytest.approx(4.0, abs=0.2)
    with pytest.raises(ShotVisualAcquisitionError):
        _resolve(tmp_path, library, bundle, shot_durations=[1.0])


def test_resolver_selects_useful_shorter_clip_and_records_coverage(tmp_path):
    bundle = _plan()
    shot_id = bundle[3].shots[0].shot_id
    library = _library(tmp_path)
    clip = _make(tmp_path / "partial.mp4", "testsrc2", seconds=2.5)
    _import_clip(library, clip)

    result = _resolve(tmp_path, library, bundle, shot_durations={shot_id: 5.0})
    first = result.shots[0]

    assert (first.status, first.media_kind, first.asset_id) == ("selected", "video", "clip-planet")
    assert first.shot_duration_s == pytest.approx(5.0)
    assert first.media_duration_s == pytest.approx(2.5, abs=0.2)
    assert "covers 2.50s" in first.diagnostic


def test_resolver_rejects_footage_below_minimum_useful_duration(tmp_path):
    bundle = _plan()
    shot_id = bundle[3].shots[0].shot_id
    library = _library(tmp_path)
    _import_clip(library, _make(tmp_path / "too-short.mp4", "testsrc2", seconds=1.5))

    result = _resolve(tmp_path, library, bundle, shot_durations={shot_id: 5.0})

    assert result.shots[0].media_kind == "image"
    assert result.shots[0].asset_id is None


def test_generated_and_unlicensed_clips_are_never_footage(tmp_path):
    bundle = _plan()
    shot0 = bundle[3].shots[0].shot_id
    library = _library(tmp_path)
    _import_clip(library, _make(tmp_path / "g.mp4", "testsrc2", seconds=4),
                 asset_id="gen", source="generated:fake-model")
    res = _resolve(tmp_path, library, bundle, shot_durations={shot0: 2.0})
    assert res.shots[0].media_kind == "image" and res.shots[0].asset_id is None
    library2 = VisualAssetLibrary(tmp_path / "library2")
    library2.import_video_file(
        _make(tmp_path / "n.mp4", "testsrc2", seconds=4), validator=make_video_validator(_FFmpeg()),
        asset_id="nolicense", tags=("planet", "orbit"), provenance=AssetProvenance(source="stock-site"),
    )
    res2 = _resolve(tmp_path, library2, bundle, shot_durations={shot0: 2.0})
    assert res2.shots[0].asset_id is None


def test_commons_video_search_filters_rights_and_media_type(monkeypatch):
    from app.universal import wikimedia_commons
    def page(title, url, mime, license_name, size=1000):
        return {
            "title": title,
            "imageinfo": [{
                "url": url, "mime": mime, "size": size, "sha1": "0" * 40,
                "descriptionurl": "https://commons.wikimedia.org/wiki/" + title.replace(" ", "_"),
                "extmetadata": {
                    "LicenseShortName": {"value": license_name},
                    "LicenseUrl": {"value": "https://creativecommons.org/publicdomain/mark/1.0/"},
                    "UsageTerms": {"value": license_name},
                    "Artist": {"value": "Archive"},
                    "Credit": {"value": "Archive"},
                    "Attribution": {"value": "Archive"},
                    "ImageDescription": {"value": "Voyager 1 spacecraft"},
                },
            }],
        }
    payload = json.dumps({"query": {"pages": {
        "1": page("File:Voyager.webm", "https://upload.wikimedia.org/a/voyager.webm", "video/webm", "Public domain"),
        "2": page("File:NC.webm", "https://upload.wikimedia.org/a/nc.webm", "video/webm", "CC BY-NC 4.0"),
        "3": page("File:Still.jpg", "https://upload.wikimedia.org/a/still.jpg", "image/jpeg", "Public domain"),
        "4": page("File:Voyager.ogv", "https://upload.wikimedia.org/a/voyager.ogv", "video/ogg", "Public domain"),
    }}}).encode("utf-8")
    requested_urls = []
    def fake_read_url(url, *, timeout, max_bytes):
        requested_urls.append(url)
        return payload
    monkeypatch.setattr(wikimedia_commons, "_read_url", fake_read_url)
    acquirer = WikimediaCommonsAcquirer()
    with pytest.raises(WikimediaCommonsError, match="consent"):
        acquirer.search_videos("Voyager 1")
    results = acquirer.search_videos("Voyager 1", allow_network=True)
    from urllib.parse import parse_qs, urlsplit
    assert parse_qs(urlsplit(requested_urls[0]).query)["gsrsearch"] == ["Voyager 1 filetype:video"]
    assert len(results) == 2
    assert results[0].title == "File:Voyager.webm"
    assert results[0].media_type == "video/webm" and results[0].extension == ".webm"
    assert results[1].media_type == "video/ogg" and results[1].extension == ".ogv"
    assert results[0].attribution == "Archive"


def test_commons_video_import_streams_and_validates_download(tmp_path, monkeypatch):
    from app.universal import wikimedia_commons
    source = _make(tmp_path / "source.mp4", "testsrc2", seconds=3)
    payload = source.read_bytes()
    class Response:
        headers = {"Content-Length": str(len(payload))}
        def __init__(self):
            self.offset = 0
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def geturl(self):
            return "https://upload.wikimedia.org/wikipedia/commons/source.mp4"
        def read(self, size=-1):
            if size < 0:
                size = len(payload) - self.offset
            chunk = payload[self.offset:self.offset + size]
            self.offset += len(chunk)
            return chunk
    monkeypatch.setattr(wikimedia_commons, "urlopen", lambda request, timeout: Response())
    result = CommonsVideoResult(
        title="File:Planet orbit.mp4", description="Planet orbit", creator="Archive",
        credit="Archive", license_short_name="Public domain",
        license_url="https://creativecommons.org/publicdomain/mark/1.0/",
        usage_terms="Public domain", attribution="Archive",
        file_page_url="https://commons.wikimedia.org/wiki/File:Planet_orbit.mp4",
        download_url="https://upload.wikimedia.org/wikipedia/commons/source.mp4",
        media_type="video/mp4", extension=".mp4", size_bytes=len(payload),
        sha1=hashlib.sha1(payload).hexdigest(), search_query="planet orbit",
    )
    library = _library(tmp_path)
    asset = WikimediaCommonsAcquirer(ffmpeg=_FFmpeg()).import_video_result(
        result, library, allow_network=True, min_duration_s=2.0,
    )
    assert asset.kind == "video" and asset.media_type == "video/mp4"
    assert asset.metadata["duration_s"] == pytest.approx(3.0, abs=0.2)
    assert asset.provenance.source == "wikimedia-commons"
    assert library.verify_asset(asset)

    wrong_hash = replace(result, sha1="0" * 40)
    rejected_library = _library(tmp_path / "wrong-hash")
    with pytest.raises(WikimediaCommonsError, match="SHA-1"):
        WikimediaCommonsAcquirer(ffmpeg=_FFmpeg()).import_video_result(
            wrong_hash, rejected_library, allow_network=True, min_duration_s=2.0,
        )
    assert rejected_library.load_catalog().assets == ()

def test_opted_in_commons_footage_is_acquired_before_still_fallback(tmp_path, monkeypatch):
    script, source, profile, plan = _plan()
    library = _library(tmp_path)
    clip = _make(tmp_path / "commons-planet.mp4", "testsrc2", seconds=4, size="640x360")
    subject = plan.shots[0].visual_subject or "planet"
    result = CommonsVideoResult(
        title=f"File:{subject.replace(' ', '_')}_orbit.webm", description=subject,
        creator="Creator", credit="Credit", license_short_name="CC BY 4.0",
        license_url="https://creativecommons.org/licenses/by/4.0/", usage_terms="CC BY 4.0",
        attribution="Creator — Credit",
        file_page_url="https://commons.wikimedia.org/wiki/File:Planet_orbit.webm",
        download_url="https://upload.wikimedia.org/wikipedia/commons/a/a/Planet.webm",
        media_type="video/webm", extension=".webm", size_bytes=1234, sha1="0" * 40, search_query=subject,
    )
    searches = []

    def fake_search(self, query, *, allow_network=False, limit=8):
        searches.append((query, allow_network, limit))
        return (result,)

    def fake_import(self, candidate, target_library, *, allow_network=False, min_duration_s=1.0):
        assert candidate is result and allow_network is True
        assert min_duration_s >= 1.0
        return _import_clip(target_library, clip, asset_id="commons-planet", source="wikimedia-commons")

    monkeypatch.setattr(WikimediaCommonsAcquirer, "search_videos", fake_search)
    monkeypatch.setattr(WikimediaCommonsAcquirer, "import_video_result", fake_import)
    monkeypatch.setattr(WikimediaCommonsAcquirer, "search", lambda *args, **kwargs: ())
    acquirer = WikimediaCommonsAcquirer(ffmpeg=_FFmpeg())
    shot_id = plan.shots[0].shot_id
    resolved = _resolve(
        tmp_path, library, (script, source, profile, plan),
        commons_acquirer=acquirer, allow_commons_acquisition=True,
        shot_durations={shot_id: 3.0},
    )
    first = resolved.shots[0]
    assert searches == [(subject, True, 8)]
    assert first.status == "selected" and first.media_kind == "video"
    assert first.source == "wikimedia-commons" and first.asset_id == "commons-planet"
    imported = next(item for item in library.load_catalog().assets if item.asset_id == "commons-planet")
    assert imported.provenance.source == "wikimedia-commons"
    assert imported.provenance.attribution == "Jane Doe"


def test_commons_video_search_is_not_called_without_explicit_consent(tmp_path, monkeypatch):
    bundle = _plan()
    library = _library(tmp_path)
    def forbidden(*args, **kwargs):
        raise AssertionError("Commons video search must remain disabled without consent")
    monkeypatch.setattr(WikimediaCommonsAcquirer, "search_videos", forbidden)
    result = _resolve(
        tmp_path, library, bundle, commons_acquirer=WikimediaCommonsAcquirer(ffmpeg=_FFmpeg()),
        allow_commons_acquisition=False, shot_durations={bundle[3].shots[0].shot_id: 2.0},
    )
    assert all(item.media_kind == "image" for item in result.shots)

def test_video_assets_are_never_ranked_as_stills(tmp_path):
    bundle = _plan()
    library = _library(tmp_path)
    _import_clip(library, _make(tmp_path / "c.mp4", "testsrc2", seconds=4))
    res = _resolve(tmp_path, library, bundle)  # no shot_durations
    assert all(s.asset_id is None for s in res.shots)


# --- compositing ------------------------------------------------------------

def _doc(lines, duration):
    return SimpleNamespace(
        lines={i: SimpleNamespace(start_seconds=a, end_seconds=b) for i, (a, b) in enumerate(lines, start=1)},
        duration=duration,
    )


def test_shot_spans_follow_the_film_builder_rule_and_merge_contiguous_lines():
    doc = _doc([(0.5, 1.5), (2.0, 3.0), (3.5, 4.0)], 4.5)
    shots = [SimpleNamespace(director_shot_id=sid, line_id=i) for i, sid in enumerate(["a", "b", "b"], start=1)]
    spans = director_shot_spans(shots, doc)
    assert spans["a"] == (0.0, 2.0)          # first line starts at 0, extends to next start
    assert spans["b"] == (2.0, 4.5)          # merged; last line extends to narration end
    gap = [SimpleNamespace(director_shot_id="x", line_id=1), SimpleNamespace(director_shot_id="x", line_id=3)]
    with pytest.raises(VideoFootageError, match="contiguous"):
        director_shot_spans(gap, doc)


def test_composite_replaces_exactly_the_shot_frames_and_drops_clip_audio(tmp_path):
    fps, w, h = 12, 320, 180
    base = _make(tmp_path / "base.mp4", "smptebars", seconds=6, size=f"{w}x{h}", rate=fps)
    clip = _make(tmp_path / "clip.mp4", "testsrc2", seconds=5, size="640x360", rate=24, audio=True)
    out = composite_video_footage(
        base, [VideoFootageClip("shot-b", str(clip))], spans={"shot-b": (2.0, 4.0)},
        workspace=tmp_path / "ws", ffmpeg=_FFmpeg(), fps=fps, width=w, height=h,
        total_frames=6 * fps,
    )
    info = _FFmpeg().probe_structured(out)
    video = next(s for s in info.streams if s.codec_type == "video")
    assert (video.codec_name, video.width, video.height) == ("h264", w, h)
    assert not any(s.codec_type == "audio" for s in info.streams)
    assert video.duration_s == pytest.approx(6.0, abs=0.2)
    outside = _mean_rgb(out, 1.0)
    assert _distance(outside, _mean_rgb(out, 5.0)) < 6          # untouched base before and after
    # span = frames 24..47 at 12 fps; sample frame n just before its presentation time (accurate seek returns the first frame at or after the requested time)
    inside = [_mean_rgb(out, n / fps - 0.001) for n in (24, 36, 47)]
    assert all(_distance(outside, px) > 25 for px in inside)     # first, middle and last span frames
    assert _distance(outside, _mean_rgb(out, 23 / fps - 0.001)) < 6  # last frame before the span
    assert _distance(outside, _mean_rgb(out, 48 / fps - 0.001)) < 6  # first frame after the span


def test_composite_rejects_short_clip_overlap_unknown_shot_and_symlink_inputs(tmp_path):
    fps, w, h = 12, 320, 180
    base = _make(tmp_path / "base.mp4", "smptebars", seconds=6, size=f"{w}x{h}", rate=fps)
    short = _make(tmp_path / "short.mp4", "testsrc2", seconds=1)
    long_ = _make(tmp_path / "long.mp4", "testsrc2", seconds=5)

    def run(clips, spans, name):
        return composite_video_footage(
            base, clips, spans=spans, workspace=tmp_path / name, ffmpeg=_FFmpeg(),
            fps=fps, width=w, height=h, total_frames=6 * fps,
        )

    with pytest.raises(VideoFootageError, match="minimum useful footage span"):
        run([VideoFootageClip("a", str(short))], {"a": (1.0, 4.0)}, "w1")

    partial = _make(tmp_path / "partial.mp4", "testsrc2", seconds=2, size="640x360", rate=24)
    partial_out = run([VideoFootageClip("a", str(partial))], {"a": (1.0, 4.0)}, "w-partial")
    base_rgb = _mean_rgb(base, 4.5)
    footage_rgb = _mean_rgb(partial_out, 1.5)
    resumed_base_rgb = _mean_rgb(partial_out, 3.5)
    assert _distance(base_rgb, footage_rgb) > 25
    assert _distance(base_rgb, resumed_base_rgb) < 6

    with pytest.raises(VideoFootageError, match="no measured span"):
        run([VideoFootageClip("a", str(long_))], {}, "w2")
    with pytest.raises(VideoFootageError, match="overlap"):
        run([VideoFootageClip("a", str(long_)), VideoFootageClip("b", str(long_))],
            {"a": (0.0, 3.0), "b": (2.0, 5.0)}, "w3")
    with pytest.raises(VideoFootageError, match="regular local file"):
        run([VideoFootageClip("a", str(tmp_path / "missing.mp4"))], {"a": (0.0, 1.0)}, "w4")


# --- workflow-level: real resolver + real FFmpeg mux, fake Skia renderer --------

def test_auto_produce_places_licensed_clip_on_its_exact_shot_and_keeps_fallback(tmp_path):
    from app.audio.ffmpeg_tool import FFmpegTool
    from app.core.settings_store import SettingsStore
    from app.universal.cinematic_skill_auto_produce import CinematicSkillAutoProduceWorkflow
    from app.universal.cinematic_skill_timing import CinematicLineCue, CinematicSkillNarrationDoc
    from app.universal.cinematic_skill_adapter import CinematicSkillRenderResult

    script, source, profile, plan = _plan()
    source_text = source.text
    cues = tuple(
        CinematicLineCue(
            line_id=i, start_seconds=(i - 1) * 2.0, end_seconds=i * 2.0,
            spoken_text=source.text_for_unit(u).strip(), caption=source.text_for_unit(u).strip(),
        )
        for i, u in enumerate(source.units, start=1)
    )
    doc = CinematicSkillNarrationDoc(tmp_path / "aligned", cues, duration_seconds=4.0)
    narration = tmp_path / "narration.wav"
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", "sine=frequency=330:duration=4", str(narration)], check=True)
    library = _library(tmp_path)
    _import_clip(library, _make(tmp_path / "planet.mp4", "testsrc2", seconds=5, audio=True))

    class _Aligner:
        def align(self, **kwargs):
            return doc

    class _Builder:
        def __init__(self):
            self.shots = None

        def build(self, received_doc, *, shots=None, **kwargs):
            self.shots = tuple(shots or ())
            return SimpleNamespace(duration=4.0, fps=24)

    class _Renderer:
        def render(self, film, destination, *, width, height, **kwargs):
            subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                            "-i", f"smptebars=size={width}x{height}:rate=24", "-t", "4",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(destination)], check=True)
            return CinematicSkillRenderResult(
                destination=Path(destination), frame_count=96, fps=24, width=width, height=height,
                duration_seconds=4.0, output_sha256="a" * 64, audio_included=False,
            )

    builder = _Builder()
    ffmpeg = FFmpegTool(SettingsStore(tmp_path / "settings.json"))
    workflow = CinematicSkillAutoProduceWorkflow(
        ffmpeg, aligner=_Aligner(), film_builder=builder, renderer=_Renderer(),
    )
    destination = tmp_path / "out" / "finished.mp4"
    workflow.run(
        script=source_text, narration_audio=narration, language="en",
        project_dir=tmp_path / "project", destination=destination, fps=24, width=320, height=180,
        director_plan=plan, narration_source=source, profile_id=profile.profile_id,
        director_plan_approved=True, profile=profile, asset_library=library,
    )

    # The clip shot keeps its fallback visual in the Film; the clip replaces its frames after.
    assert builder.shots[0].image_path is None
    assert destination.is_file()
    info = _FFmpeg().probe_structured(destination)
    kinds = {s.codec_type for s in info.streams}
    assert {"video", "audio"} <= kinds
    inside = _mean_rgb(destination, 1.0)
    outside = _mean_rgb(destination, 3.0)
    base_ref = _mean_rgb(tmp_path / "planet.mp4", 1.0)
    assert _distance(inside, base_ref) < 40 and _distance(inside, outside) > 25
    manifest = (destination.parent / "finished.visual-sources.json").read_text(encoding="utf-8")
    assert "video/mp4" in manifest and "Jane Doe" in manifest and "CC BY 4.0" in manifest
