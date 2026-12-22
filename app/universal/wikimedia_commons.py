"""Opt-in Wikimedia Commons still-image and video search with licensed, provenance-preserving import.

Network access is never attempted unless the caller explicitly sets
allow_network=True. Search results are filtered to conservative reusable
licences and retain file-page, creator, credit and licence metadata.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen

from app.universal.asset_library import AssetImportError, VisualAssetLibrary
from app.universal.visual_assets import AssetProvenance, VisualAsset


_API_URL = "https://commons.wikimedia.org/w/api.php"
_USER_AGENT = (
    "VoxoraStudio/0.1 (Wikimedia Commons opt-in media acquisition; "
    "https://github.com/rabiulislam5334/Voxora-Studio)"
)
_ALLOWED_HOSTS = frozenset({"commons.wikimedia.org", "upload.wikimedia.org"})
_MAX_API_BYTES = 4 * 1024 * 1024
_MAX_IMAGE_BYTES = 30 * 1024 * 1024
_SUPPORTED_MIME_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/bmp": ".bmp",
}


@dataclass(frozen=True)
class CommonsVideoResult:
    title: str
    description: str
    creator: str
    credit: str
    license_short_name: str
    license_url: str
    usage_terms: str
    attribution: str
    file_page_url: str
    download_url: str
    media_type: str
    extension: str
    size_bytes: int
    sha1: str
    search_query: str


class WikimediaCommonsError(ValueError):
    """Raised when Commons search or a safe, licensed import cannot complete."""


@dataclass(frozen=True)
class CommonsImageResult:
    title: str
    description: str
    creator: str
    credit: str
    license_short_name: str
    license_url: str
    usage_terms: str
    attribution: str
    file_page_url: str
    download_url: str
    media_type: str
    width: int
    height: int
    search_query: str


def _clean_metadata(value: Any) -> str:
    if isinstance(value, dict):
        value = value.get("value", "")
    if not isinstance(value, str):
        return ""
    value = re.sub(r"<[^>]*>", " ", value)
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def _metadata_value(metadata: dict[str, Any], key: str) -> str:
    return _clean_metadata(metadata.get(key))


def _allowed_license(name: str) -> bool:
    normalized = re.sub(r"\s+", " ", name.strip()).casefold()
    if normalized.startswith(("public domain", "cc0", "cc 0")):
        return True
    return bool(re.fullmatch(r"cc by(?:-sa)? \d+(?:\.\d+)?", normalized))


def _validated_media_url(value: Any) -> str:
    if not isinstance(value, str):
        raise WikimediaCommonsError("Commons did not provide an image URL")
    parsed = urlsplit(value)
    if parsed.scheme != "https" or parsed.hostname not in _ALLOWED_HOSTS:
        raise WikimediaCommonsError("Refusing a non-Commons or non-HTTPS media URL")
    try:
        port = parsed.port
    except ValueError as exc:
        raise WikimediaCommonsError("Refusing an unsafe media URL") from exc
    if parsed.username or parsed.password or port not in (None, 443):
        raise WikimediaCommonsError("Refusing an unsafe media URL")
    return value


def _validated_file_page_url(value: Any) -> str:
    if not isinstance(value, str):
        raise WikimediaCommonsError("Commons did not provide a file description page")
    parsed = urlsplit(value)
    try:
        port = parsed.port
    except ValueError as exc:
        raise WikimediaCommonsError("Refusing an unsafe file description page") from exc
    if (parsed.scheme != "https" or parsed.hostname != "commons.wikimedia.org"
            or parsed.username or parsed.password or port not in (None, 443)):
        raise WikimediaCommonsError("Refusing a non-Commons file description page")
    return value


def _read_url(url: str, *, timeout: float, max_bytes: int) -> bytes:
    request = Request(url, headers={"User-Agent": _USER_AGENT, "Accept": "application/json,image/*"})
    with urlopen(request, timeout=timeout) as response:
        final_url = response.geturl()
        _validated_media_url(final_url)
        payload = response.read(max_bytes + 1)
    if len(payload) > max_bytes:
        raise WikimediaCommonsError("Commons response exceeds the configured size limit")
    if not payload:
        raise WikimediaCommonsError("Commons returned an empty response")
    return payload


class WikimediaCommonsAcquirer:
    """Search Commons and import a selected result into the existing asset library."""

    def __init__(self, *, timeout: float = 15.0, ffmpeg=None) -> None:
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise WikimediaCommonsError("timeout must be a positive number")
        self.timeout = float(timeout)
        if ffmpeg is not None and not all(callable(getattr(ffmpeg, name, None)) for name in ("probe_structured", "run_args", "require")):
            raise WikimediaCommonsError("ffmpeg must provide probe_structured(), run_args() and require()")
        self.ffmpeg = ffmpeg

    def search(
        self,
        query: str,
        *,
        allow_network: bool = False,
        limit: int = 8,
    ) -> tuple[CommonsImageResult, ...]:
        if allow_network is not True:
            raise WikimediaCommonsError("Explicit network consent is required for Commons search")
        if not isinstance(query, str) or not query.strip():
            raise WikimediaCommonsError("query must be non-empty")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
            raise WikimediaCommonsError("limit must be an integer between 1 and 20")

        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            # Commons file search is otherwise mixed-media; constrain the result
            # window to videos before applying the existing MIME/licence checks.
            "gsrsearch": query.strip(),
            "gsrnamespace": "6",
            "gsrlimit": str(limit),
            "prop": "imageinfo",
            "iiprop": "url|size|dimensions|thumbmime|extmetadata",
            "iiurlwidth": "1600",
            "iiextmetadatafilter": (
                "LicenseShortName|LicenseUrl|UsageTerms|Artist|Credit|Attribution|ImageDescription"
            ),
        }
        url = _API_URL + "?" + urlencode(params)
        try:
            payload = _read_url(url, timeout=self.timeout, max_bytes=_MAX_API_BYTES)
            document = json.loads(payload.decode("utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise WikimediaCommonsError(f"Commons search failed: {exc}") from exc
        except WikimediaCommonsError:
            raise

        pages = document.get("query", {}).get("pages", {})
        if not isinstance(pages, dict):
            raise WikimediaCommonsError("Commons returned an invalid search response")

        results: list[CommonsImageResult] = []
        for page in pages.values():
            if not isinstance(page, dict):
                continue
            infos = page.get("imageinfo")
            if not isinstance(infos, list) or not infos or not isinstance(infos[0], dict):
                continue
            info = infos[0]
            metadata = info.get("extmetadata")
            if not isinstance(metadata, dict):
                continue
            license_name = _metadata_value(metadata, "LicenseShortName")
            if not _allowed_license(license_name):
                continue

            mime = str(info.get("thumbmime") or info.get("mime") or "").casefold()
            if mime not in _SUPPORTED_MIME_EXTENSIONS:
                continue
            try:
                width = int(info.get("thumbwidth") or info.get("width") or 0)
                height = int(info.get("thumbheight") or info.get("height") or 0)
            except (TypeError, ValueError):
                continue
            if width <= 0 or height <= 0:
                continue

            creator = _metadata_value(metadata, "Artist")
            credit = _metadata_value(metadata, "Credit")
            custom_attribution = _metadata_value(metadata, "Attribution")
            attribution = custom_attribution or " — ".join(part for part in (creator, credit) if part)
            if license_name.casefold().startswith("cc by") and not attribution:
                continue

            raw_download = info.get("thumburl") or info.get("url")
            try:
                download_url = _validated_media_url(raw_download)
            except WikimediaCommonsError:
                continue
            title = page.get("title")
            if not isinstance(title, str) or not title.startswith("File:"):
                continue
            file_page_url = info.get("descriptionurl")
            try:
                file_page_url = _validated_file_page_url(file_page_url)
            except WikimediaCommonsError:
                file_page_url = "https://commons.wikimedia.org/wiki/" + quote(title.replace(" ", "_"), safe=":/")
            results.append(CommonsImageResult(
                title=title,
                description=_metadata_value(metadata, "ImageDescription"),
                creator=creator,
                credit=credit,
                license_short_name=license_name,
                license_url=_metadata_value(metadata, "LicenseUrl"),
                usage_terms=_metadata_value(metadata, "UsageTerms"),
                attribution=attribution,
                file_page_url=file_page_url,
                download_url=download_url,
                media_type=mime,
                width=width,
                height=height,
                search_query=query.strip(),
            ))
        return tuple(results)


    def search_videos(
        self,
        query: str,
        *,
        allow_network: bool = False,
        limit: int = 8,
    ) -> tuple[CommonsVideoResult, ...]:
        """Search Commons for real video files with reusable, attributable licences."""
        if allow_network is not True:
            raise WikimediaCommonsError("Explicit network consent is required for Commons video search")
        if not isinstance(query, str) or not query.strip():
            raise WikimediaCommonsError("query must be non-empty")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
            raise WikimediaCommonsError("limit must be an integer between 1 and 20")

        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": f"{query.strip()} filetype:video",
            "gsrnamespace": "6",
            "gsrlimit": str(limit),
            "prop": "imageinfo",
            "iiprop": "url|size|mime|mediatype|sha1|extmetadata",
            "iiextmetadatafilter": (
                "LicenseShortName|LicenseUrl|UsageTerms|Artist|Credit|Attribution|ImageDescription"
            ),
        }
        url = _API_URL + "?" + urlencode(params)
        try:
            payload = _read_url(url, timeout=self.timeout, max_bytes=_MAX_API_BYTES)
            document = json.loads(payload.decode("utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise WikimediaCommonsError(f"Commons video search failed: {exc}") from exc

        pages = document.get("query", {}).get("pages", {})
        if not isinstance(pages, dict):
            raise WikimediaCommonsError("Commons returned an invalid video search response")

        supported = {
            ".webm": "video/webm",
            ".ogv": "video/ogg",
            ".mp4": "video/mp4",
            ".mov": "video/quicktime",
            ".mkv": "video/x-matroska",
        }
        results: list[CommonsVideoResult] = []
        for page in pages.values():
            if not isinstance(page, dict):
                continue
            infos = page.get("imageinfo")
            if not isinstance(infos, list) or not infos or not isinstance(infos[0], dict):
                continue
            info = infos[0]
            metadata = info.get("extmetadata")
            if not isinstance(metadata, dict):
                continue
            license_name = _metadata_value(metadata, "LicenseShortName")
            if not _allowed_license(license_name):
                continue
            try:
                download_url = _validated_media_url(info.get("url"))
            except WikimediaCommonsError:
                continue
            extension = Path(urlsplit(download_url).path).suffix.casefold()
            media_type = str(info.get("mime") or "").casefold()
            if extension not in supported or supported[extension] != media_type:
                continue
            try:
                size_bytes = int(info.get("size") or 0)
            except (TypeError, ValueError):
                continue
            if size_bytes <= 0 or size_bytes > 500 * 1024 * 1024:
                continue
            source_sha1 = info.get("sha1")
            if not isinstance(source_sha1, str) or not re.fullmatch(r"[0-9a-f]{40}", source_sha1.casefold()):
                continue
            title = page.get("title")
            if not isinstance(title, str) or not title.startswith("File:"):
                continue
            creator = _metadata_value(metadata, "Artist")
            credit = _metadata_value(metadata, "Credit")
            custom_attribution = _metadata_value(metadata, "Attribution")
            attribution = custom_attribution or " — ".join(part for part in (creator, credit) if part)
            if license_name.casefold().startswith("cc by") and not attribution:
                continue
            file_page_url = info.get("descriptionurl")
            try:
                file_page_url = _validated_file_page_url(file_page_url)
            except WikimediaCommonsError:
                file_page_url = "https://commons.wikimedia.org/wiki/" + quote(title.replace(" ", "_"), safe=":/")
            results.append(CommonsVideoResult(
                title=title,
                description=_metadata_value(metadata, "ImageDescription"),
                creator=creator,
                credit=credit,
                license_short_name=license_name,
                license_url=_metadata_value(metadata, "LicenseUrl"),
                usage_terms=_metadata_value(metadata, "UsageTerms"),
                attribution=attribution,
                file_page_url=file_page_url,
                download_url=download_url,
                media_type=media_type,
                extension=extension,
                size_bytes=size_bytes,
                sha1=source_sha1.casefold(),
                search_query=query.strip(),
            ))
        return tuple(results)

    def import_video_result(
        self,
        result: CommonsVideoResult,
        library: VisualAssetLibrary,
        *,
        allow_network: bool = False,
        min_duration_s: float = 1.0,
    ) -> VisualAsset:
        """Stream, probe and import one Commons video without buffering it in RAM."""
        if allow_network is not True:
            raise WikimediaCommonsError("Explicit network consent is required for Commons video download")
        if not isinstance(result, CommonsVideoResult):
            raise WikimediaCommonsError("result must be a CommonsVideoResult")
        if not isinstance(library, VisualAssetLibrary):
            raise WikimediaCommonsError("library must be a VisualAssetLibrary")
        if self.ffmpeg is None:
            raise WikimediaCommonsError("FFmpeg validation is required before importing Commons video")
        if not _allowed_license(result.license_short_name):
            raise WikimediaCommonsError("The selected video does not have an accepted licence")
        if result.license_short_name.casefold().startswith("cc by") and not result.attribution:
            raise WikimediaCommonsError("CC BY video requires recorded attribution")
        download_url = _validated_media_url(result.download_url)
        _validated_file_page_url(result.file_page_url)
        if result.extension not in {".webm", ".ogv", ".mp4", ".mov", ".mkv"}:
            raise WikimediaCommonsError("Unsupported Commons video container")
        if isinstance(result.size_bytes, bool) or not isinstance(result.size_bytes, int) or result.size_bytes <= 0 or result.size_bytes > 500 * 1024 * 1024:
            raise WikimediaCommonsError("Commons video size is outside the supported limit")
        if not isinstance(result.sha1, str) or not re.fullmatch(r"[0-9a-f]{40}", result.sha1.casefold()):
            raise WikimediaCommonsError("Commons video is missing a valid source SHA-1")
        if isinstance(min_duration_s, bool) or not isinstance(min_duration_s, (int, float)) or not 1.0 <= min_duration_s <= 600.0:
            raise WikimediaCommonsError("min_duration_s must be between 1 and 600 seconds")

        temporary_path: Path | None = None
        try:
            request = Request(
                download_url,
                headers={"User-Agent": _USER_AGENT, "Accept": "video/*,application/octet-stream"},
            )
            with urlopen(request, timeout=self.timeout) as response:
                _validated_media_url(response.geturl())
                length = response.headers.get("Content-Length")
                if length:
                    try:
                        if int(length) > 500 * 1024 * 1024:
                            raise WikimediaCommonsError("Commons video exceeds the configured size limit")
                    except ValueError:
                        raise WikimediaCommonsError("Commons video has an invalid Content-Length")
                with tempfile.NamedTemporaryFile(
                    prefix="voxora-commons-video-", suffix=result.extension, delete=False
                ) as stream:
                    temporary_path = Path(stream.name)
                    total = 0
                    digest = hashlib.sha1()
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > 500 * 1024 * 1024:
                            raise WikimediaCommonsError("Commons video exceeds the configured size limit")
                        digest.update(chunk)
                        stream.write(chunk)
                    stream.flush()
            if total <= 0:
                raise WikimediaCommonsError("Commons returned an empty video")
            if digest.hexdigest() != result.sha1.casefold():
                raise WikimediaCommonsError("Downloaded Commons video does not match the searched source SHA-1")
            from app.universal.video_assets import VideoClipLimits, make_video_validator
            provenance = AssetProvenance(
                source="wikimedia-commons",
                license=result.license_short_name,
                attribution=result.attribution or result.creator or result.credit or None,
                source_uri=result.file_page_url,
                metadata={
                    "license_url": result.license_url,
                    "usage_terms": result.usage_terms,
                    "file_title": result.title,
                    "creator": result.creator,
                    "credit": result.credit,
                    "description": result.description,
                    "subjects": [result.search_query],
                    "keywords": [result.search_query],
                    "original_media_url": result.download_url,
                    "source_sha1": result.sha1,
                },
            )
            return library.import_video_file(
                temporary_path,
                validator=make_video_validator(self.ffmpeg, limits=VideoClipLimits(max_bytes=500 * 1024 * 1024, min_duration_s=float(min_duration_s))),
                tags=(result.search_query,),
                provenance=provenance,
                max_bytes=500 * 1024 * 1024,
            )
        except WikimediaCommonsError:
            raise
        except (OSError, ValueError) as exc:
            raise WikimediaCommonsError(f"Commons video download or validation failed: {exc}") from exc
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def import_result(
        self,
        result: CommonsImageResult,
        library: VisualAssetLibrary,
        *,
        allow_network: bool = False,
    ) -> VisualAsset:
        if allow_network is not True:
            raise WikimediaCommonsError("Explicit network consent is required for Commons download")
        if not isinstance(result, CommonsImageResult):
            raise WikimediaCommonsError("result must be a CommonsImageResult")
        if not isinstance(library, VisualAssetLibrary):
            raise WikimediaCommonsError("library must be a VisualAssetLibrary")
        if not _allowed_license(result.license_short_name):
            raise WikimediaCommonsError("The selected result does not have an accepted licence")
        if result.license_short_name.casefold().startswith("cc by") and not result.attribution:
            raise WikimediaCommonsError("CC BY media requires recorded attribution")
        download_url = _validated_media_url(result.download_url)
        _validated_file_page_url(result.file_page_url)
        if result.media_type not in _SUPPORTED_MIME_EXTENSIONS:
            raise WikimediaCommonsError("Unsupported Commons image media type")
        if any(isinstance(value, bool) or not isinstance(value, int) or value <= 0
               for value in (result.width, result.height)):
            raise WikimediaCommonsError("Commons image dimensions must be positive integers")

        try:
            payload = _read_url(download_url, timeout=self.timeout, max_bytes=_MAX_IMAGE_BYTES)
        except OSError as exc:
            raise WikimediaCommonsError(f"Commons image download failed: {exc}") from exc

        suffix = _SUPPORTED_MIME_EXTENSIONS[result.media_type]
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix="voxora-commons-", suffix=suffix, delete=False
            ) as stream:
                stream.write(payload)
                temporary_path = Path(stream.name)
            provenance = AssetProvenance(
                source="wikimedia-commons",
                license=result.license_short_name,
                attribution=result.attribution or result.creator or result.credit or None,
                source_uri=result.file_page_url,
                metadata={
                    "license_url": result.license_url,
                    "usage_terms": result.usage_terms,
                    "file_title": result.title,
                    "creator": result.creator,
                    "credit": result.credit,
                    "description": result.description,
                    "subjects": [result.search_query],
                    "keywords": [result.search_query],
                    "original_media_url": result.download_url,
                },
            )
            return library.import_file(
                temporary_path,
                kind="commons-image",
                tags=(result.search_query,),
                provenance=provenance,
            )
        except AssetImportError as exc:
            raise WikimediaCommonsError(f"Commons image failed local validation: {exc}") from exc
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
