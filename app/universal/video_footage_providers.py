"""Shared contracts for automatic remote video-footage providers.

Providers only search and stage candidate bytes. The acquisition coordinator owns
rights policy, FFprobe validation, asset import, caching and render integration.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping, Protocol, runtime_checkable


class VideoFootageProviderError(ValueError):
    """Raised when a provider response or staged download is unsafe or invalid."""


@dataclass(frozen=True)
class VideoSearchConstraints:
    max_results: int = 5
    min_duration_s: float = 1.0
    min_width: int = 320
    max_bytes: int = 500 * 1024 * 1024

    def __post_init__(self) -> None:
        if isinstance(self.max_results, bool) or not isinstance(self.max_results, int) or not 1 <= self.max_results <= 10:
            raise VideoFootageProviderError("max_results must be between 1 and 10")
        if isinstance(self.min_duration_s, bool) or not isinstance(self.min_duration_s, (int, float)) or self.min_duration_s <= 0:
            raise VideoFootageProviderError("min_duration_s must be positive")
        if isinstance(self.min_width, bool) or not isinstance(self.min_width, int) or self.min_width < 1:
            raise VideoFootageProviderError("min_width must be positive")
        if isinstance(self.max_bytes, bool) or not isinstance(self.max_bytes, int) or self.max_bytes <= 0:
            raise VideoFootageProviderError("max_bytes must be positive")


@dataclass(frozen=True)
class VideoFootageCandidate:
    provider_id: str
    candidate_id: str
    title: str
    description: str
    source_page_url: str
    download_url: str
    creator: str
    credit: str
    license_name: str
    license_url: str
    rights_status: str
    media_type: str
    width: int
    height: int
    duration_s: float | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    @property
    def auto_eligible(self) -> bool:
        return self.rights_status == "approved"


@runtime_checkable
class VideoFootageProvider(Protocol):
    provider_id: str

    def search(
        self, query: str, constraints: VideoSearchConstraints, *, allow_network: bool = False, cancel=None,
    ) -> tuple[VideoFootageCandidate, ...]: ...

    def download(
        self, candidate: VideoFootageCandidate, destination: Path,
        *, allow_network: bool = False, max_bytes: int = 500 * 1024 * 1024, cancel=None,
        progress: Callable[[int, int | None], None] | None = None,
    ) -> Path: ...


def check_cancelled(cancel) -> None:
    if cancel is not None:
        check = getattr(cancel, "raise_if_cancelled", None)
        if not callable(check):
            raise VideoFootageProviderError("cancel must provide raise_if_cancelled()")
        check()


__all__ = [
    "VideoFootageCandidate", "VideoFootageProvider",
    "VideoFootageProviderError", "VideoSearchConstraints",
]
