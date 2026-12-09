"""Opt-in NASA Image and Video Library video search/download adapter.

NASA search metadata is treated as a rights signal, not a blanket licence:
only records explicitly credited to NASA and without third-party/copyright
indicators are auto-eligible. All downloaded media still needs local FFprobe
validation and provenance import by the acquisition coordinator.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from app.universal.video_footage_providers import (
    VideoFootageCandidate,
    VideoFootageProviderError,
    VideoSearchConstraints,
    check_cancelled,
)

_SEARCH_URL = "https://images-api.nasa.gov/search"
_ASSET_URL = "https://images-api.nasa.gov/asset/"
_ALLOWED_API_HOSTS = frozenset({"images-api.nasa.gov"})
_ALLOWED_MEDIA_HOSTS = frozenset({"images-assets.nasa.gov"})
_USER_AGENT = "VoxoraStudio/0.1 (NASA media acquisition; https://github.com/rabiulislam5334/Voxora-Studio)"
_MAX_API_BYTES = 4 *  1024 * 1024
_VIDEO_EXTENSIONS = {".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm"}


class NASAVideoProviderError(VideoFootageProviderError):
    """Raised for NASA API failures or unsafe media URLs."""


def _validated_url(value: object, hosts: frozenset[str]) -> str:
    if not isinstance(value, str):
        raise NASAVideoProviderError("NASA returned a missing URL")
    parsed = urlsplit(value)
    try:
        port = parsed.port
    except ValueError as exc:
        raise NASAVideoProviderError("NASA returned an unsafe URL") from exc
    if (
        parsed.scheme != "https" or parsed.hostname not in hosts
        or parsed.username or parsed.password or port not in (None, 443)
    ):
        raise NASAVideoProviderError("NASA URL is outside the approved HTTPS hosts")
    return value


def _read_response(url: str, *, timeout: float, max_bytes: int, hosts: frozenset[str]) -> tuple[bytes, object]:
    request = Request(url, headers={"User-Agent": _USER_AGENT, "Accept": "application/json,video/*"})
    with urlopen(request, timeout=timeout) as response:
        _validated_url(response.geturl(), hosts)
        payload = response.read(max_bytes + 1)
        headers = response.headers
    if len(payload) > max_bytes:
        raise NASAVideoProviderError("NASA response exceeds the configured size limit")
    if not payload:
        raise NASAVideoProviderError("NASA returned an empty response")
    return payload, headers


def _rights_status(data: dict) -> tuple[str, str, str]:
    photographer = str(data.get("photographer") or "").strip()
    secondary = str(data.get("secondary_creator") or "").strip()
    creator = " — ".join(value for value in (photographer, secondary) if value)
    description = str(data.get("description") or "")
    title = str(data.get("title") or "")
    combined = " ".join((title, description, creator)).casefold()
    if any(token in combined for token in ("all rights reserved", "copyright", "©", "courtesy of", "used with permission", "third-party")):
        return "restricted", creator, "NASA metadata contains a copyright or third-party rights indicator."
    credit_fields = [value for value in (photographer, secondary) if value]
    if not credit_fields or any("nasa" not in value.casefold() for value in credit_fields):
        return "review_required", creator, "Every supplied NASA creator/credit field must explicitly identify NASA."
    return "approved", creator, "NASA creator credit is explicit; review the NASA media-use policy before publication."


def _asset_video_url(nasa_id: str, *, timeout: float, cancel=None) -> str | None:
    check_cancelled(cancel)
    url = _ASSET_URL + nasa_id
    payload, _ = _read_response(
        url, timeout=timeout, max_bytes=_MAX_API_BYTES, hosts=_ALLOWED_API_HOSTS,
    )
    try:
        document = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise NASAVideoProviderError("NASA asset manifest is not valid JSON") from exc
    items = document.get("collection", {}).get("items")
    if not isinstance(items, list):
        raise NASAVideoProviderError("NASA asset manifest has no items list")
    candidates = []
    for item in items:
        href = item.get("href") if isinstance(item, dict) else None
        try:
            href = _validated_url(href, _ALLOWED_MEDIA_HOSTS)
        except NASAVideoProviderError:
            continue
        suffix = Path(urlsplit(href).path).suffix.casefold()
        if suffix in _VIDEO_EXTENSIONS:
            candidates.append(href)
    # Prefer MP4 for the existing FFmpeg validation/compositor path.
    candidates.sort(key=lambda href: (Path(urlsplit(href).path).suffix.casefold() != ".mp4", href))
    return candidates[0] if candidates else None


class NASAVideoFootageProvider:
    """Search NASA's public no-key API and stage one approved video candidate."""

    provider_id = "nasa-images-video"

    def __init__(self, *, timeout: float = 20.0) -> None:
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise NASAVideoProviderError("timeout must be positive")
        self.timeout = float(timeout)

    def search(
        self, query: str, constraints: VideoSearchConstraints,
        *, allow_network: bool = False, cancel=None,
    ) -> tuple[VideoFootageCandidate, ...]:
        if allow_network is not True:
            raise NASAVideoProviderError("Explicit network consent is required for NASA search")
        if not isinstance(constraints, VideoSearchConstraints):
            raise NASAVideoProviderError("constraints must be VideoSearchConstraints")
        if not isinstance(query, str) or not query.strip():
            raise NASAVideoProviderError("query must be non-empty")
        if len(query.strip()) > 180:
            raise NASAVideoProviderError("query exceeds 180 characters")
        check_cancelled(cancel)
        params = urlencode({
            "q": query.strip(),
            "media_type": "video",
            "page_size": str(min(constraints.max_results * 3, 30)),
        })
        try:
            payload, _ = _read_response(
                _SEARCH_URL + "?" + params, timeout=self.timeout,
                max_bytes=_MAX_API_BYTES, hosts=_ALLOWED_API_HOSTS,
            )
            document = json.loads(payload.decode("utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise NASAVideoProviderError(f"NASA video search failed: {exc}") from exc
        collection = document.get("collection", {})
        items = collection.get("items", []) if isinstance(collection, dict) else []
        if not isinstance(items, list):
            raise NASAVideoProviderError("NASA search response has an invalid items list")

        results: list[VideoFootageCandidate] = []
        seen: set[str] = set()
        for item in items:
            check_cancelled(cancel)
            if not isinstance(item, dict):
                continue
            data_items = item.get("data")
            if not isinstance(data_items, list) or not data_items or not isinstance(data_items[0], dict):
                continue
            data = data_items[0]
            nasa_id = data.get("nasa_id")
            if not isinstance(nasa_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", nasa_id) or nasa_id in seen:
                continue
            seen.add(nasa_id)
            rights_status, creator, rights_note = _rights_status(data)
            if rights_status != "approved":
                continue
            try:
                media_url = _asset_video_url(nasa_id, timeout=self.timeout, cancel=cancel)
            except (OSError, NASAVideoProviderError):
                continue
            if not media_url:
                continue
            title = str(data.get("title") or nasa_id).strip()
            description = str(data.get("description") or "").strip()
            results.append(VideoFootageCandidate(
                provider_id=self.provider_id,
                candidate_id=nasa_id,
                title=title,
                description=description,
                source_page_url=f"https://images.nasa.gov/details/{nasa_id}",
                download_url=media_url,
                creator=creator,
                credit=creator,
                license_name="NASA media — public-use eligibility screened",
                license_url="https://www.nasa.gov/nasa-brand-center/images-and-media/",
                rights_status=rights_status,
                media_type=_VIDEO_EXTENSIONS[Path(urlsplit(media_url).path).suffix.casefold()],
                width=0,
                height=0,
                duration_s=None,
                metadata={
                    "nasa_id": nasa_id,
                    "center": str(data.get("center") or ""),
                    "date_created": str(data.get("date_created") or ""),
                    "keywords": list(data.get("keywords") or [])[:30],
                    "rights_note": rights_note,
                    "search_query": query.strip(),
                },
            ))
            if len(results) >= constraints.max_results:
                break
        return tuple(results)

    def download(
        self, candidate: VideoFootageCandidate, destination: Path,
        *, allow_network: bool = False, max_bytes: int = 500 * 1024 * 1024, cancel=None,
        progress: Callable[[int, int | None], None] | None = None,
    ) -> Path:
        if allow_network is not True:
            raise NASAVideoProviderError("Explicit network consent is required for NASA download")
        if not isinstance(candidate, VideoFootageCandidate) or candidate.provider_id != self.provider_id:
            raise NASAVideoProviderError("candidate does not belong to the NASA provider")
        if not candidate.auto_eligible:
            raise NASAVideoProviderError("candidate has not passed NASA rights screening")
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
            raise NASAVideoProviderError("max_bytes must be positive")
        url = _validated_url(candidate.download_url, _ALLOWED_MEDIA_HOSTS)
        destination = Path(destination)
        if destination.exists() or destination.is_symlink():
            raise NASAVideoProviderError("refusing to overwrite an existing download destination")
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(destination.name + ".part")
        if temporary.exists() or temporary.is_symlink():
            raise NASAVideoProviderError("download staging path already exists")
        received = 0
        try:
            check_cancelled(cancel)
            request = Request(url, headers={"User-Agent": _USER_AGENT, "Accept": "video/*"})
            with urlopen(request, timeout=self.timeout) as response:
                _validated_url(response.geturl(), _ALLOWED_MEDIA_HOSTS)
                content_type = str(response.headers.get("Content-Type", "")).split(";", 1)[0].strip().casefold()
                if content_type and not content_type.startswith("video/") and content_type != "application/octet-stream":
                    raise NASAVideoProviderError("NASA download returned a non-video content type")
                raw_length = response.headers.get("Content-Length")
                try:
                    total = int(raw_length) if raw_length is not None else None
                except (TypeError, ValueError):
                    total = None
                if total is not None and (total <= 0 or total > max_bytes):
                    raise NASAVideoProviderError("NASA video exceeds the configured download size")
                with temporary.open("xb") as output:
                    while True:
                        check_cancelled(cancel)
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        received += len(chunk)
                        if received > max_bytes:
                            raise NASAVideoProviderError("NASA video exceeds the configured download size")
                        output.write(chunk)
                        if progress:
                            progress(received, total)
                    output.flush()
            if received <= 0:
                raise NASAVideoProviderError("NASA returned an empty video")
            if total is not None and received != total:
                raise NASAVideoProviderError("NASA video download was incomplete")
            check_cancelled(cancel)
            temporary.replace(destination)
            return destination
        except Exception:
            temporary.unlink(missing_ok=True)
            raise


__all__ = ["NASAVideoFootageProvider", "NASAVideoProviderError"]
