from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.universal.video_footage_providers import (
    VideoFootageProviderError,
    VideoSearchConstraints,
)
from app.universal.nasa_video_provider import (
    NASAVideoFootageProvider,
    NASAVideoProviderError,
    _rights_status,
)


def _search_item(nasa_id="ABC123", *, photographer="NASA/JPL-Caltech", secondary="NASA"):
    return {
        "data": [{
            "nasa_id": nasa_id,
            "title": "Voyager spacecraft",
            "description": "NASA mission footage",
            "center": "JPL",
            "date_created": "2020-01-01",
            "photographer": photographer,
            "secondary_creator": secondary,
            "keywords": ["Voyager", "space"],
        }]
    }


def _manifest(nasa_id="ABC123"):
    return {
        "collection": {
            "items": [
                {"href": f"https://images-assets.nasa.gov/video/{nasa_id}/preview.jpg"},
                {"href": f"https://images-assets.nasa.gov/video/{nasa_id}/{nasa_id}.mp4"},
            ]
        }
    }


def test_search_requires_explicit_network_consent(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("network must not be used without consent")

    monkeypatch.setattr("app.universal.nasa_video_provider._read_response", fail)
    with pytest.raises(NASAVideoProviderError, match="Explicit network consent"):
        NASAVideoFootageProvider().search("Voyager", VideoSearchConstraints())


def test_download_requires_explicit_network_consent(tmp_path):
    candidate = _candidate()
    with pytest.raises(NASAVideoProviderError, match="Explicit network consent"):
        NASAVideoFootageProvider().download(candidate, tmp_path / "clip.mp4")


def test_search_returns_only_explicitly_credited_nasa_video(monkeypatch):
    calls = []

    def fake_read(url, *, timeout, max_bytes, hosts):
        calls.append(url)
        if "/search?" in url:
            payload = {
                "collection": {
                    "items": [
                        _search_item(),
                        _search_item("THIRD1", photographer="Getty Images", secondary="NASA"),
                        _search_item("UNKNOWN", photographer="", secondary=""),
                    ]
                }
            }
        else:
            payload = _manifest(url.rsplit("/", 1)[-1])
        return json.dumps(payload).encode(), {}

    monkeypatch.setattr("app.universal.nasa_video_provider._read_response", fake_read)
    results = NASAVideoFootageProvider().search(
        "Voyager spacecraft", VideoSearchConstraints(max_results=5),
        allow_network=True,
    )

    assert len(results) == 1
    candidate = results[0]
    assert candidate.provider_id == "nasa-images-video"
    assert candidate.candidate_id == "ABC123"
    assert candidate.auto_eligible
    assert candidate.media_type == "video/mp4"
    assert candidate.source_page_url == "https://images.nasa.gov/details/ABC123"
    assert candidate.metadata["search_query"] == "Voyager spacecraft"
    assert len(calls) == 2


@pytest.mark.parametrize(
    ("photographer", "secondary", "expected"),
    [
        ("NASA/JPL-Caltech", "NASA", "approved"),
        ("NASA", "", "approved"),
        ("Getty Images", "NASA", "review_required"),
        ("", "", "review_required"),
        ("NASA", "Copyright © Example", "restricted"),
    ],
)
def test_rights_screening_is_conservative(photographer, secondary, expected):
    data = _search_item(photographer=photographer, secondary=secondary)["data"][0]
    status, _, _ = _rights_status(data)
    assert status == expected


def test_search_rejects_long_queries_and_invalid_constraints():
    provider = NASAVideoFootageProvider()
    with pytest.raises(NASAVideoProviderError, match="180 characters"):
        provider.search("x" * 181, VideoSearchConstraints(), allow_network=True)
    with pytest.raises(VideoFootageProviderError):
        VideoSearchConstraints(max_results=0)


def test_search_skips_manifest_without_video_and_unsafe_hosts(monkeypatch):
    def fake_read(url, *, timeout, max_bytes, hosts):
        if "/search?" in url:
            return json.dumps({"collection": {"items": [_search_item()]}}).encode(), {}
        return json.dumps({"collection": {"items": [
            {"href": "https://images-assets.nasa.gov/video/a/frame.jpg"},
            {"href": "https://evil.example/clip.mp4"},
        ]}}).encode(), {}

    monkeypatch.setattr("app.universal.nasa_video_provider._read_response", fake_read)
    results = NASAVideoFootageProvider().search(
        "Voyager", VideoSearchConstraints(), allow_network=True,
    )
    assert results == ()


class _FakeResponse:
    def __init__(self, payload: bytes, *, url="https://images-assets.nasa.gov/video/a.mp4", content_type="video/mp4"):
        self.payload = payload
        self.offset = 0
        self.headers = {"Content-Type": content_type, "Content-Length": str(len(payload))}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def geturl(self):
        return "https://images-assets.nasa.gov/video/a.mp4"

    def read(self, size=-1):
        if size < 0:
            size = len(self.payload) - self.offset
        chunk = self.payload[self.offset:self.offset + size]
        self.offset += len(chunk)
        return chunk


def _candidate():
    from app.universal.video_footage_providers import VideoFootageCandidate

    return VideoFootageCandidate(
        provider_id="nasa-images-video",
        candidate_id="ABC123",
        title="Voyager",
        description="NASA mission",
        source_page_url="https://images.nasa.gov/details/ABC123",
        download_url="https://images-assets.nasa.gov/video/ABC123/ABC123.mp4",
        creator="NASA/JPL-Caltech",
        credit="NASA/JPL-Caltech",
        license_name="NASA media — public-use eligibility screened",
        license_url="https://www.nasa.gov/nasa-brand-center/images-and-media/",
        rights_status="approved",
        media_type="video/mp4",
        width=0,
        height=0,
    )


def test_download_streams_to_destination_and_reports_progress(tmp_path, monkeypatch):
    payload = b"video-bytes" * 100
    monkeypatch.setattr(
        "app.universal.nasa_video_provider.urlopen",
        lambda request, timeout: _FakeResponse(payload),
    )
    events = []
    destination = tmp_path / "clip.mp4"
    result = NASAVideoFootageProvider().download(
        _candidate(), destination, allow_network=True, max_bytes=5000,
        progress=lambda received, total: events.append((received, total)),
    )
    assert result == destination
    assert destination.read_bytes() == payload
    assert events[-1] == (len(payload), len(payload))
    assert not (tmp_path / "clip.mp4.part").exists()


def test_download_rejects_oversize_and_cleans_partial_file(tmp_path, monkeypatch):
    payload = b"x" * 100
    monkeypatch.setattr(
        "app.universal.nasa_video_provider.urlopen",
        lambda request, timeout: _FakeResponse(payload),
    )
    destination = tmp_path / "clip.mp4"
    with pytest.raises(NASAVideoProviderError, match="size"):
        NASAVideoFootageProvider().download(
            _candidate(), destination, allow_network=True, max_bytes=50,
        )
    assert not destination.exists()
    assert not (tmp_path / "clip.mp4.part").exists()


def test_download_rejects_unapproved_candidate_and_existing_destination(tmp_path, monkeypatch):
    candidate = _candidate()
    from dataclasses import replace

    provider = NASAVideoFootageProvider()
    with pytest.raises(NASAVideoProviderError, match="rights screening"):
        provider.download(replace(candidate, rights_status="review_required"),
                          tmp_path / "review.mp4", allow_network=True)
    destination = tmp_path / "existing.mp4"
    destination.write_bytes(b"keep")
    with pytest.raises(NASAVideoProviderError, match="overwrite"):
        provider.download(candidate, destination, allow_network=True)
    assert destination.read_bytes() == b"keep"


def test_download_rejects_unsafe_redirect(tmp_path, monkeypatch):
    class UnsafeResponse(_FakeResponse):
        def geturl(self):
            return "https://evil.example/clip.mp4"

    monkeypatch.setattr(
        "app.universal.nasa_video_provider.urlopen",
        lambda request, timeout: UnsafeResponse(b"clip"),
    )
    with pytest.raises(NASAVideoProviderError, match="approved HTTPS hosts"):
        NASAVideoFootageProvider().download(
            _candidate(), tmp_path / "clip.mp4", allow_network=True,
        )
    assert not (tmp_path / "clip.mp4.part").exists()
