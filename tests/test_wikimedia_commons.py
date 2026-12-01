from __future__ import annotations

import json
import struct
from urllib.parse import parse_qs, urlsplit

import pytest

from app.universal.asset_library import VisualAssetLibrary
from app.universal.wikimedia_commons import (
    WikimediaCommonsAcquirer,
    WikimediaCommonsError,
)


def _png_bytes(width: int = 16, height: int = 12) -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", 13) + b"IHDR"
        + struct.pack(">II", width, height)
        + b"\x08\x06\x00\x00\x00"
        + b"\x00\x00\x00\x00"
        + b"test-png-payload"
    )


def _api_response():
    def metadata(license_name, *, artist="Example creator", description="Voyager 1 spacecraft"):
        return {
            "LicenseShortName": {"value": license_name},
            "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0/"},
            "UsageTerms": {"value": license_name},
            "Artist": {"value": artist},
            "Credit": {"value": "Example archive"},
            "ImageDescription": {"value": description},
        }

    return {
        "query": {
            "pages": {
                "1": {
                    "title": "File:Voyager 1 probe.jpg",
                    "imageinfo": [{
                        "thumburl": "https://upload.wikimedia.org/wikipedia/commons/thumb/a/a.jpg",
                        "thumbmime": "image/png",
                        "thumbwidth": 1600,
                        "thumbheight": 900,
                        "descriptionurl": "https://commons.wikimedia.org/wiki/File:Voyager_1_probe.jpg",
                        "extmetadata": metadata("CC BY 4.0"),
                    }],
                },
                "2": {
                    "title": "File:Unfree image.jpg",
                    "imageinfo": [{
                        "thumburl": "https://upload.wikimedia.org/wikipedia/commons/thumb/b/b.jpg",
                        "thumbmime": "image/jpeg",
                        "width": 1200,
                        "height": 800,
                        "extmetadata": metadata("CC BY-NC 4.0"),
                    }],
                },
                "3": {
                    "title": "File:Missing attribution.jpg",
                    "imageinfo": [{
                        "thumburl": "https://upload.wikimedia.org/wikipedia/commons/thumb/c/c.jpg",
                        "thumbmime": "image/jpeg",
                        "width": 1200,
                        "height": 800,
                        "extmetadata": metadata("CC BY-SA 4.0", artist=""),
                    }],
                },
            }
        }
    }


def test_search_requires_explicit_network_consent():
    with pytest.raises(WikimediaCommonsError, match="Explicit network consent"):
        WikimediaCommonsAcquirer().search("Voyager 1")


def test_search_filters_licences_and_preserves_attribution(monkeypatch):
    captured = {}

    def fake_read(url, *, timeout, max_bytes):
        captured["url"] = url
        return json.dumps(_api_response()).encode("utf-8")

    monkeypatch.setattr("app.universal.wikimedia_commons._read_url", fake_read)
    results = WikimediaCommonsAcquirer().search(
        "Voyager 1", allow_network=True, limit=5
    )

    assert len(results) == 1
    result = results[0]
    assert result.title == "File:Voyager 1 probe.jpg"
    assert result.license_short_name == "CC BY 4.0"
    assert "Example creator" in result.attribution
    assert result.file_page_url.startswith("https://commons.wikimedia.org/")
    params = parse_qs(urlsplit(captured["url"]).query)
    assert params["gsrnamespace"] == ["6"]
    assert params["gsrsearch"] == ["Voyager 1"]
    assert "extmetadata" in params["iiprop"][0]


def test_import_stores_commons_provenance_and_verified_bytes(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "app.universal.wikimedia_commons._read_url",
        lambda url, *, timeout, max_bytes: _png_bytes(),
    )
    search_result = WikimediaCommonsAcquirer()
    # The result object is built as the API search would build it, without a live request.
    from app.universal.wikimedia_commons import CommonsImageResult

    result = CommonsImageResult(
        title="File:Voyager 1 probe.png",
        description="Voyager 1 spacecraft",
        creator="Example creator",
        credit="Example archive",
        license_short_name="CC BY 4.0",
        license_url="https://creativecommons.org/licenses/by/4.0/",
        usage_terms="CC BY 4.0",
        attribution="Example creator — Example archive",
        file_page_url="https://commons.wikimedia.org/wiki/File:Voyager_1_probe.png",
        download_url="https://upload.wikimedia.org/wikipedia/commons/a/a.png",
        media_type="image/png",
        width=16,
        height=12,
        search_query="Voyager 1",
    )
    library = VisualAssetLibrary(tmp_path / "library")

    with pytest.raises(WikimediaCommonsError, match="Explicit network consent"):
        search_result.import_result(result, library)

    asset = search_result.import_result(result, library, allow_network=True)
    assert asset.provenance is not None
    assert asset.provenance.source == "wikimedia-commons"
    assert asset.provenance.license == "CC BY 4.0"
    assert asset.provenance.attribution == "Example creator — Example archive"
    assert asset.provenance.source_uri == result.file_page_url
    assert asset.provenance.metadata["subjects"] == ["Voyager 1"]
    assert library.verify_asset(asset)


@pytest.mark.parametrize(
    "license_name",
    ["CC BY-NC 4.0", "CC BY-ND 4.0", "All rights reserved", "Unknown"],
)
def test_rejects_restricted_or_unknown_licences(license_name):
    from app.universal.wikimedia_commons import _allowed_license

    assert not _allowed_license(license_name)


@pytest.mark.parametrize("url", [
    "http://upload.wikimedia.org/image.jpg",
    "https://upload.wikimedia.org.evil.example/image.jpg",
    "https://example.com/image.jpg",
])
def test_rejects_non_commons_media_urls(url):
    from app.universal.wikimedia_commons import _validated_media_url

    with pytest.raises(WikimediaCommonsError):
        _validated_media_url(url)


@pytest.mark.parametrize(
    "license_name",
    ["Public domain", "Public domain mark", "CC0 1.0", "CC BY 4.0", "CC BY-SA 3.0"],
)
def test_accepts_public_domain_and_attribution_licences(license_name):
    from app.universal.wikimedia_commons import _allowed_license

    assert _allowed_license(license_name)


def test_import_rejects_forged_non_commons_file_page(tmp_path, monkeypatch):
    from dataclasses import replace
    from app.universal.wikimedia_commons import CommonsImageResult

    result = CommonsImageResult(
        title="File:Voyager.png", description="", creator="Artist", credit="",
        license_short_name="CC BY 4.0", license_url="https://creativecommons.org/licenses/by/4.0/",
        usage_terms="CC BY 4.0", attribution="Artist",
        file_page_url="https://commons.wikimedia.org.evil.example/wiki/File:Voyager.png",
        download_url="https://upload.wikimedia.org/wikipedia/commons/a/a.png",
        media_type="image/png", width=16, height=12, search_query="Voyager 1",
    )
    monkeypatch.setattr(
        "app.universal.wikimedia_commons._read_url",
        lambda url, *, timeout, max_bytes: _png_bytes(),
    )
    with pytest.raises(WikimediaCommonsError, match="file description page"):
        WikimediaCommonsAcquirer().import_result(
            result, VisualAssetLibrary(tmp_path / "library"), allow_network=True
        )
