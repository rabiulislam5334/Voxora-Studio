"""Per-shot visual resolution for approved Production Director plans.

This coordinator reuses the existing VisualAssetLibrary and
VisualGenerationRuntime. It ranks verified, rights-described local assets first,
then optionally invokes one explicitly selected generation provider. It does
not fetch stock media, apply Project bindings, or render scenes.
"""
from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Mapping, Optional
from uuid import uuid4

from app.universal.asset_library import AssetImportError, VisualAssetLibrary
from app.universal.production_director import DirectorIntent, DirectorPlan, DirectorShot
from app.universal.profiles.models import ChannelProfile
from app.universal.storyboard import NarrationSource
from app.universal.visual_assets import VisualAsset, VisualAssetCatalog
from app.universal.visual_generation import VisualGenerationRequest
from app.universal.visual_generation_runtime import (
    VisualGenerationCancelled,
    VisualGenerationRuntime,
    VisualGenerationRuntimeError,
)
from app.universal.video_footage_auto_produce import MIN_VIDEO_FOOTAGE_SECONDS
from app.universal.wikimedia_commons import WikimediaCommonsAcquirer, WikimediaCommonsError

_STOP_WORDS = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "into", "over",
    "under", "about", "what", "why", "how", "when", "where", "which",
    "visual", "image", "scene", "shot", "style", "family", "profile",
    "cinematic", "illustrative", "illustration", "show", "shows", "showing",
    "depict", "depicts", "depicting", "create", "make", "use", "using",
})


class ShotVisualAcquisitionError(ValueError):
    """Raised when an approved Director plan cannot be safely resolved."""


@dataclass(frozen=True)
class ShotVisualLayerResolution:
    """One verified member of an explicitly authored visual-layer group."""

    asset_id: str
    asset_path: str
    depth: float
    x: float
    y: float
    width: float
    height: float
    layer_order: int


@dataclass(frozen=True)
class ShotVisualResolution:
    shot_id: str
    scene_id: str
    status: str
    asset_id: Optional[str] = None
    asset_path: Optional[str] = None
    source: Optional[str] = None
    match_score: int = 0
    provider_id: Optional[str] = None
    diagnostic: str = ""
    visual_layers: tuple[ShotVisualLayerResolution, ...] = ()
    # "image" (still or layer group) or "video" (a real, non-generated clip).
    media_kind: str = "image"
    shot_duration_s: Optional[float] = None
    media_duration_s: Optional[float] = None


@dataclass(frozen=True)
class DirectorVisualResolution:
    plan_id: str
    source_fingerprint: str
    profile_id: str
    shots: tuple[ShotVisualResolution, ...]

    @property
    def is_complete(self) -> bool:
        return bool(self.shots) and all(item.asset_id is not None for item in self.shots)


def _tokens(value: str) -> set[str]:
    return {
        token for token in re.findall(r"[a-z0-9]{3,}", value.casefold())
        if token not in _STOP_WORDS
    }


def _metadata_terms(asset: VisualAsset) -> set[str]:
    parts = list(asset.tags)
    for key in ("keywords", "subjects", "description", "subject", "prompt", "style_tags"):
        value = asset.metadata.get(key)
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, (list, tuple)) and all(isinstance(item, str) for item in value):
            parts.extend(value)
    return set().union(*(_tokens(part) for part in parts)) if parts else set()


def _rights_eligible(asset: VisualAsset) -> bool:
    provenance = asset.provenance
    if provenance is None:
        return False
    source = provenance.source.casefold()
    if source in {"user-upload", "user_upload", "user-import", "user_import"} or source.startswith("generated:"):
        return True
    license_name = re.sub(r"[^a-z0-9]+", " ", (provenance.license or "").casefold()).strip()
    if license_name.startswith(("public domain", "cc0", "cc 0")):
        return True
    if license_name.startswith(("cc by ", "cc by sa ")):
        license_tokens = set(license_name.split())
        return not bool(license_tokens.intersection({"nc", "nd", "noncommercial", "non-commercial", "non"}))
    return False


def _profile_eligible(asset: VisualAsset, profile_id: str) -> bool:
    profile_ids = asset.metadata.get("profile_ids")
    if profile_ids is None:
        return True
    if isinstance(profile_ids, str):
        profile_ids = (profile_ids,)
    return isinstance(profile_ids, (list, tuple)) and profile_id in profile_ids


def _shot_scene_map(plan: DirectorPlan) -> dict[str, str]:
    shot_ids = tuple(shot.shot_id for shot in plan.shots)
    if not shot_ids or len(set(shot_ids)) != len(shot_ids):
        raise ShotVisualAcquisitionError("Director plan must contain unique shots")
    scene_ids = tuple(scene.scene_id for scene in plan.scenes)
    if not scene_ids or len(set(scene_ids)) != len(scene_ids):
        raise ShotVisualAcquisitionError("Director plan must contain unique scenes")
    mapping: dict[str, str] = {}
    for scene in plan.scenes:
        for shot_id in scene.shot_ids:
            if shot_id in mapping:
                raise ShotVisualAcquisitionError("A Director shot is referenced by multiple scenes")
            mapping[shot_id] = scene.scene_id
    if set(mapping) != set(shot_ids):
        raise ShotVisualAcquisitionError("Director scenes must reference every shot exactly once")
    return mapping


def _asset_subject_match(asset: VisualAsset, subject: str) -> bool:
    """Match a Director's exact script phrase against declared asset metadata."""
    values: list[str] = list(asset.tags)
    for metadata in (asset.metadata, asset.provenance.metadata if asset.provenance else {}):
        for key in ("keywords", "subjects", "description", "subject", "prompt"):
            value = metadata.get(key)
            if isinstance(value, str):
                values.append(value)
            elif isinstance(value, (list, tuple)):
                values.extend(item for item in value if isinstance(item, str))
    pattern = r"(?<!\w)" + re.escape(subject) + r"(?!\w)"
    return any(re.search(pattern, value, flags=re.IGNORECASE) for value in values)


def _resolution_bonus(asset: VisualAsset, target_width: int, target_height: int) -> int:
    """Prefer sources with enough pixels after the output aspect-ratio crop.

    This is a deterministic raster-suitability signal, not image-content or
    perceptual-quality recognition. Missing dimensions receive no bonus.
    """
    width, height = asset.width, asset.height
    if (
        isinstance(width, bool) or not isinstance(width, int) or width <= 0
        or isinstance(height, bool) or not isinstance(height, int) or height <= 0
        or isinstance(target_width, bool) or not isinstance(target_width, int) or target_width <= 0
        or isinstance(target_height, bool) or not isinstance(target_height, int) or target_height <= 0
    ):
        return 0
    source_ratio = width / height
    target_ratio = target_width / target_height
    retained_fraction = min(source_ratio / target_ratio, target_ratio / source_ratio)
    effective_pixels = width * height * retained_fraction
    target_pixels = target_width * target_height
    return int(round(12 * min(1.0, effective_pixels / target_pixels)))


def _rank_local_assets(
    shot: DirectorShot,
    narration_text: str,
    catalog: VisualAssetCatalog,
    library: VisualAssetLibrary,
    profile: ChannelProfile,
    *,
    exclude_asset_ids: frozenset[str] = frozenset(),
    exclude_source_uris: frozenset[str] = frozenset(),
    media: str = "image",
    min_duration_s: float = 0.0,
    target_width: int = 1280,
    target_height: int = 720,
) -> tuple[Optional[tuple[VisualAsset, int]], tuple[str, ...]]:
    prompt_terms = _tokens(narration_text)
    intent = getattr(shot.intent, "value", str(shot.intent))
    profile_style_tags = set(profile.visual_defaults.style_tags)
    ranked: list[tuple[int, str, VisualAsset]] = []
    diagnostics: list[str] = []
    subject = shot.visual_subject.strip() if isinstance(shot.visual_subject, str) else ""
    for asset in catalog.assets:
        # A layer member is meaningful only as part of its complete group. Never
        # select one foreground/midground PNG as if it were a full-scene still.
        source_uri = asset.provenance.source_uri if asset.provenance else None
        if (
            asset.asset_id in exclude_asset_ids
            or (source_uri and source_uri in exclude_source_uris)
            or "visual_layer_group" in asset.metadata
        ):
            continue
        if (asset.kind == "video") != (media == "video"):
            continue
        if not _rights_eligible(asset) or not _profile_eligible(asset, profile.profile_id):
            continue
        if media == "video":
            # Only genuine, non-generated footage may enter this path. A useful
            # clip may cover the opening portion of a longer shot; it is never
            # looped, slowed or frozen.
            if asset.provenance.source.startswith("generated:"):
                continue
            duration = asset.metadata.get("duration_s")
            if (
                isinstance(duration, bool) or not isinstance(duration, (int, float))
                or duration < min_duration_s
            ):
                continue
        try:
            if not library.verify_asset(asset):
                diagnostics.append(f"Asset {asset.asset_id} failed content verification.")
                continue
            library.resolve_asset_path(asset)
        except AssetImportError:
            diagnostics.append(f"Asset {asset.asset_id} is missing or unsafe.")
            continue
        asset_terms = _metadata_terms(asset)
        overlap = prompt_terms.intersection(asset_terms)
        subject_match = bool(subject and _asset_subject_match(asset, subject))
        intent_match = intent in asset.tags or asset.metadata.get("intent") == intent
        raw_style_tags = asset.metadata.get("style_tags", ())
        if isinstance(raw_style_tags, str):
            raw_style_tags = (raw_style_tags,)
        asset_style_tags = {tag for tag in raw_style_tags if isinstance(tag, str)} if isinstance(raw_style_tags, (list, tuple)) else set()
        style_match = bool(profile_style_tags.intersection(asset_style_tags))
        if not overlap and not intent_match and not subject_match:
            continue
        # An exact subject from the narration outweighs generic keyword overlap;
        # intent/style remain tie-breakers rather than replacing subject identity.
        semantic_score = (
            len(overlap) * 2 + (20 if subject_match else 0)
            + (4 if intent_match else 0) + (1 if style_match else 0)
        )
        score = semantic_score + _resolution_bonus(asset, target_width, target_height)
        ranked.append((score, asset.asset_id, asset))
    if not ranked:
        return None, tuple(diagnostics)
    ranked.sort(key=lambda item: (-item[0], item[1]))
    score, _, asset = ranked[0]
    return (asset, score), tuple(diagnostics)


def _png_has_alpha(path: Path) -> bool:
    """Check the PNG IHDR colour type without decoding or rewriting the image."""
    try:
        with path.open("rb") as stream:
            header = stream.read(26)
    except OSError:
        return False
    return (
        len(header) >= 26
        and header[:8] == b"\x89PNG\r\n\x1a\n"
        and header[12:16] == b"IHDR"
        and header[25] in {4, 6}
    )


def _layer_metadata(asset: VisualAsset):
    value = asset.metadata.get("visual_layer_group")
    if not isinstance(value, dict):
        return None
    group_id = value.get("group_id")
    role = value.get("role")
    depth = value.get("depth")
    bounds = value.get("bounds")
    order = value.get("layer_order")
    if not isinstance(group_id, str) or not group_id.strip() or len(group_id) > 128:
        return None
    if not isinstance(role, str) or role not in {"background", "midground", "foreground"}:
        return None
    if isinstance(depth, bool) or not isinstance(depth, (int, float)) or not math.isfinite(float(depth)) or not 0 <= depth <= 1:
        return None
    if not isinstance(bounds, dict) or set(bounds) != {"x", "y", "width", "height"}:
        return None
    values = {}
    for key in ("x", "y", "width", "height"):
        number = bounds.get(key)
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(float(number)):
            return None
        values[key] = float(number)
    if (
        values["width"] <= 0 or values["height"] <= 0
        or values["x"] < 0 or values["y"] < 0
        or values["x"] + values["width"] > 1
        or values["y"] + values["height"] > 1
    ):
        return None
    if isinstance(order, bool) or not isinstance(order, int) or order < 0:
        return None
    return {
        "group_id": group_id, "role": role, "depth": float(depth),
        "x": values["x"], "y": values["y"],
        "width": values["width"], "height": values["height"],
        "layer_order": order,
    }


def _rank_layer_groups(
    shot: DirectorShot,
    narration_text: str,
    catalog: VisualAssetCatalog,
    library: VisualAssetLibrary,
    profile: ChannelProfile,
    *,
    exclude_group_ids: frozenset[str] = frozenset(),
    exclude_source_uris: frozenset[str] = frozenset(),
) -> tuple[Optional[tuple[tuple[ShotVisualLayerResolution, ...], int, str]], tuple[str, ...]]:
    """Discover only complete, verified, explicitly authored layer groups.

    Asset metadata contract:
      visual_layer_group = {
        group_id, role, depth, layer_order,
        bounds: {x, y, width, height}  # normalized canvas coordinates
      }
    Non-background members must be PNGs with an alpha-capable IHDR.
    """
    groups: dict[str, list[tuple[VisualAsset, dict]]] = {}
    diagnostics: list[str] = []
    for asset in catalog.assets:
        if "visual_layer_group" not in asset.metadata:
            continue
        metadata = _layer_metadata(asset)
        if metadata is None:
            diagnostics.append(f"Asset {asset.asset_id} has invalid visual-layer metadata.")
            continue
        groups.setdefault(metadata["group_id"], []).append((asset, metadata))

    prompt_terms = _tokens(narration_text)
    intent = getattr(shot.intent, "value", str(shot.intent))
    profile_style_tags = set(profile.visual_defaults.style_tags)
    subject = shot.visual_subject.strip() if isinstance(shot.visual_subject, str) else ""
    ranked = []
    for group_id, members in groups.items():
        if group_id in exclude_group_ids or any(
            asset.provenance and asset.provenance.source_uri in exclude_source_uris
            for asset, _metadata in members
        ):
            continue
        if len(members) < 2:
            diagnostics.append(f"Layer group {group_id} has fewer than two members.")
            continue
        roles = [metadata["role"] for _asset, metadata in members]
        depths = [metadata["depth"] for _asset, metadata in members]
        orders = [metadata["layer_order"] for _asset, metadata in members]
        if (
            roles.count("background") != 1
            or roles.count("foreground") < 1
            or len(set(depths)) < 2
            or len(set(orders)) != len(orders)
        ):
            diagnostics.append(f"Layer group {group_id} has incomplete roles, depths or layer order.")
            continue
        background_depth = next(
            metadata["depth"] for _asset, metadata in members
            if metadata["role"] == "background"
        )
        foreground_depths = [
            metadata["depth"] for _asset, metadata in members
            if metadata["role"] == "foreground"
        ]
        if background_depth >= min(foreground_depths):
            diagnostics.append(f"Layer group {group_id} has inconsistent depth ordering.")
            continue

        resolved_members = []
        group_terms: set[str] = set()
        subject_match = False
        valid = True
        for asset, metadata in members:
            if not _rights_eligible(asset) or not _profile_eligible(asset, profile.profile_id):
                valid = False
                break
            if asset.media_type != "image/png" or not library.verify_asset(asset):
                valid = False
                break
            try:
                path = library.resolve_asset_path(asset)
            except AssetImportError:
                valid = False
                break
            if metadata["role"] != "background" and not _png_has_alpha(path):
                valid = False
                break
            group_terms.update(_metadata_terms(asset))
            subject_match = subject_match or bool(subject and _asset_subject_match(asset, subject))
            resolved_members.append(ShotVisualLayerResolution(
                asset_id=asset.asset_id,
                asset_path=str(path),
                depth=metadata["depth"],
                x=metadata["x"], y=metadata["y"],
                width=metadata["width"], height=metadata["height"],
                layer_order=metadata["layer_order"],
            ))
        if not valid:
            diagnostics.append(f"Layer group {group_id} contains an unverified, ineligible or non-alpha layer.")
            continue
        overlap = prompt_terms.intersection(group_terms)
        intent_match = any(
            intent in asset.tags or asset.metadata.get("intent") == intent
            for asset, _metadata in members
        )
        style_match = False
        for asset, _metadata in members:
            raw_style_tags = asset.metadata.get("style_tags", ())
            if isinstance(raw_style_tags, str):
                raw_style_tags = (raw_style_tags,)
            asset_style_tags = (
                {tag for tag in raw_style_tags if isinstance(tag, str)}
                if isinstance(raw_style_tags, (list, tuple)) else set()
            )
            if profile_style_tags.intersection(asset_style_tags):
                style_match = True
                break
        if not overlap and not intent_match and not subject_match:
            continue
        score = len(overlap) * 2 + (20 if subject_match else 0) + (4 if intent_match else 0) + (1 if style_match else 0)
        resolved_members.sort(key=lambda item: item.layer_order)
        ranked.append((score, group_id, tuple(resolved_members)))
    if not ranked:
        return None, tuple(diagnostics)
    ranked.sort(key=lambda item: (-item[0], item[1]))
    score, group_id, layers = ranked[0]
    return (layers, score, group_id), tuple(diagnostics)


def _commons_result_matches_shot(result, shot: DirectorShot, narration_text: str) -> bool:
    """Require visible title/description evidence before importing a Commons result."""
    haystack = f"{result.title} {result.description}"
    subject = shot.visual_subject.strip() if isinstance(shot.visual_subject, str) else ""
    if subject:
        return bool(re.search(
            r"(?<!\w)" + re.escape(subject) + r"(?!\w)",
            haystack,
            flags=re.IGNORECASE,
        ))
    return len(_tokens(narration_text).intersection(_tokens(haystack))) >= 2


def _acquire_commons_still(
    shot: DirectorShot,
    narration_text: str,
    *,
    acquirer: WikimediaCommonsAcquirer,
    library: VisualAssetLibrary,
    profile: ChannelProfile,
    cancel=None,
    exclude_source_uris: frozenset[str] = frozenset(),
) -> Optional[VisualAsset]:
    """Search by a narrow subject and import only a title/description-matched result."""
    subject = shot.visual_subject.strip() if isinstance(shot.visual_subject, str) else ""
    tokens = [
        token for token in re.findall(r"[a-z0-9]{3,}", narration_text.casefold())
        if token not in _STOP_WORDS
    ]
    query = subject or " ".join(dict.fromkeys(tokens[:4]))
    if not query:
        return None
    try:
        if cancel is not None:
            cancel.raise_if_cancelled()
        candidates = acquirer.search(query, allow_network=True, limit=8)
        if cancel is not None:
            cancel.raise_if_cancelled()
        for candidate in candidates:
            if cancel is not None:
                cancel.raise_if_cancelled()
            if (
                candidate.file_page_url in exclude_source_uris
                or not _commons_result_matches_shot(candidate, shot, narration_text)
            ):
                continue
            asset = acquirer.import_result(candidate, library, allow_network=True)
            if cancel is not None:
                cancel.raise_if_cancelled()
            if (
                not library.verify_asset(asset)
                or not _rights_eligible(asset)
                or not _profile_eligible(asset, profile.profile_id)
            ):
                continue
            library.resolve_asset_path(asset)
            return asset
    except (WikimediaCommonsError, AssetImportError):
        return None
    return None


def _acquire_commons_video(
    shot: DirectorShot,
    narration_text: str,
    measured_duration: float,
    *,
    acquirer: WikimediaCommonsAcquirer,
    library: VisualAssetLibrary,
    profile: ChannelProfile,
    cancel=None,
    exclude_source_uris: frozenset[str] = frozenset(),
) -> Optional[VisualAsset]:
    """Acquire genuine Commons footage only when metadata matches and duration validates."""
    if not 1.0 <= measured_duration <= 600.0:
        return None
    subject = shot.visual_subject.strip() if isinstance(shot.visual_subject, str) else ""
    tokens = [
        token for token in re.findall(r"[a-z0-9]{3,}", narration_text.casefold())
        if token not in _STOP_WORDS
    ]
    query = subject or " ".join(dict.fromkeys(tokens[:4]))
    if not query:
        return None
    try:
        if cancel is not None:
            cancel.raise_if_cancelled()
        candidates = acquirer.search_videos(query, allow_network=True, limit=8)
        if cancel is not None:
            cancel.raise_if_cancelled()
    except (WikimediaCommonsError, OSError, ValueError):
        return None

    for candidate in candidates:
        if cancel is not None:
            cancel.raise_if_cancelled()
        if (
            candidate.file_page_url in exclude_source_uris
            or not _commons_result_matches_shot(candidate, shot, narration_text)
        ):
            continue
        try:
            asset = acquirer.import_video_result(
                candidate, library, allow_network=True,
                min_duration_s=min(measured_duration, MIN_VIDEO_FOOTAGE_SECONDS),
            )
        except (WikimediaCommonsError, AssetImportError, OSError, ValueError):
            # A corrupt or too-short result must not prevent trying later candidates.
            continue
        if (
            asset.kind != "video"
            or not library.verify_asset(asset)
            or not _rights_eligible(asset)
            or not _profile_eligible(asset, profile.profile_id)
            or float(asset.metadata.get("duration_s", 0.0)) < min(measured_duration, MIN_VIDEO_FOOTAGE_SECONDS)
        ):
            continue
        library.resolve_asset_path(asset)
        return asset
    return None


def resolve_director_plan_visuals(
    plan: DirectorPlan,
    *,
    script: str,
    narration_source: NarrationSource,
    profile: ChannelProfile,
    asset_library: VisualAssetLibrary,
    approved: bool,
    generation_runtime: Optional[VisualGenerationRuntime] = None,
    provider_id: Optional[str] = None,
    width: int = 512,
    height: int = 512,
    output_width: int = 1280,
    output_height: int = 720,
    allow_network: bool = False,
    allow_api_key: bool = False,
    commons_acquirer: Optional[WikimediaCommonsAcquirer] = None,
    allow_commons_acquisition: bool = False,
    shot_durations: Optional[Mapping[str, float]] = None,
    cancel=None,
    progress=None,
) -> DirectorVisualResolution:
    """Resolve every approved Director shot to a verified asset or diagnostic.

    Existing local assets are preferred. Generation is attempted only when the
    caller supplies both an injected runtime and an exact provider ID; network
    and credential consent are forwarded explicitly and default to false.
    """
    if not isinstance(plan, DirectorPlan):
        raise ShotVisualAcquisitionError("plan must be a DirectorPlan")
    if approved is not True:
        raise ShotVisualAcquisitionError("explicit approval of the Director prompts is required")
    if not isinstance(script, str) or not script.strip():
        raise ShotVisualAcquisitionError("script must be non-empty")
    fingerprint = hashlib.sha256(script.encode("utf-8")).hexdigest()
    if plan.source_fingerprint != fingerprint:
        raise ShotVisualAcquisitionError("Director plan is stale: script fingerprint does not match")
    if not isinstance(narration_source, NarrationSource):
        raise ShotVisualAcquisitionError("narration_source must be the exact NarrationSource used by the Director")
    if narration_source.text != script or narration_source.source_fingerprint != fingerprint:
        raise ShotVisualAcquisitionError("NarrationSource does not match the supplied script")
    if narration_source.source_id != plan.source_id:
        raise ShotVisualAcquisitionError("NarrationSource does not match the Director source ID")
    if tuple(unit.unit_id for unit in narration_source.units) != tuple(
        unit_id for shot in plan.shots for unit_id in shot.narration_unit_ids
    ):
        raise ShotVisualAcquisitionError("Director shots must cover every narration unit exactly once and in order")
    if not isinstance(profile, ChannelProfile):
        raise ShotVisualAcquisitionError("profile must be a ChannelProfile")
    if plan.profile_id != profile.profile_id or plan.profile_style_family != profile.visual_defaults.style_family:
        raise ShotVisualAcquisitionError("Director plan does not match the active channel profile")
    if not isinstance(asset_library, VisualAssetLibrary):
        raise ShotVisualAcquisitionError("asset_library must be a VisualAssetLibrary")
    if generation_runtime is not None:
        if not isinstance(generation_runtime, VisualGenerationRuntime):
            raise ShotVisualAcquisitionError("generation_runtime must be a VisualGenerationRuntime")
        if generation_runtime.asset_library is not asset_library:
            raise ShotVisualAcquisitionError("generation runtime must use the same VisualAssetLibrary")
    if provider_id is not None and (not isinstance(provider_id, str) or not provider_id.strip()):
        raise ShotVisualAcquisitionError("provider_id must be a non-empty string or null")
    if provider_id is not None and generation_runtime is None:
        raise ShotVisualAcquisitionError("provider_id requires an injected generation_runtime")
    if progress is not None and not callable(progress):
        raise ShotVisualAcquisitionError("progress must be callable or null")
    if not isinstance(allow_commons_acquisition, bool):
        raise ShotVisualAcquisitionError("allow_commons_acquisition must be a boolean")
    if commons_acquirer is not None and not isinstance(commons_acquirer, WikimediaCommonsAcquirer):
        raise ShotVisualAcquisitionError("commons_acquirer must be a WikimediaCommonsAcquirer or null")
    if allow_commons_acquisition and commons_acquirer is None:
        raise ShotVisualAcquisitionError("Commons acquisition requires an injected acquirer")
    if cancel is not None and not callable(getattr(cancel, "raise_if_cancelled", None)):
        raise ShotVisualAcquisitionError("cancel must provide raise_if_cancelled() or be null")
    for name, value in (("allow_network", allow_network), ("allow_api_key", allow_api_key)):
        if not isinstance(value, bool):
            raise ShotVisualAcquisitionError(f"{name} must be a boolean")

    for name, value in (("output_width", output_width), ("output_height", output_height)):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ShotVisualAcquisitionError(f"{name} must be a positive integer")
    if shot_durations is not None and not isinstance(shot_durations, Mapping):
        raise ShotVisualAcquisitionError("shot_durations must be a mapping of shot ID to seconds or null")
    scene_by_shot = _shot_scene_map(plan)
    catalog = asset_library.load_catalog()
    resolved: list[ShotVisualResolution] = []
    # Prefer a different verified visual for each shot. Reuse remains a last
    # resort when no distinct asset can be acquired or generated.
    used_asset_ids: set[str] = set()
    used_layer_group_ids: set[str] = set()
    used_source_uris: set[str] = set()
    assets_by_id = {asset.asset_id: asset for asset in catalog.assets}
    units_by_id = {unit.unit_id: unit for unit in narration_source.units}
    for shot in plan.shots:
        if cancel is not None:
            cancel.raise_if_cancelled()
        if not isinstance(shot.visual_prompt, str) or not shot.visual_prompt.strip():
            raise ShotVisualAcquisitionError(f"Director shot {shot.shot_id} has no approved visual prompt")
        scene_id = scene_by_shot[shot.shot_id]
        narration_text = " ".join(
            narration_source.text_for_unit(units_by_id[unit_id]).strip()
            for unit_id in shot.narration_unit_ids
        )
        group_match, group_diagnostics = _rank_layer_groups(
            shot, narration_text, catalog, asset_library, profile,
            exclude_group_ids=frozenset(used_layer_group_ids),
            exclude_source_uris=frozenset(used_source_uris),
        )
        match, match_diagnostics = _rank_local_assets(
            shot, narration_text, catalog, asset_library, profile,
            exclude_asset_ids=frozenset(used_asset_ids),
            exclude_source_uris=frozenset(used_source_uris),
            target_width=output_width, target_height=output_height,
        )
        # Real footage is considered only when the caller supplied measured shot
        # timing (so the clip can be proven long enough) and never for a
        # CHARACTER_ACTION shot, which has its own overlay path.
        video_match = None
        measured = (shot_durations or {}).get(shot.shot_id)
        if (
            measured is not None and not isinstance(measured, bool)
            and isinstance(measured, (int, float)) and measured > 0
            and shot.intent is not DirectorIntent.CHARACTER_ACTION
        ):
            video_match, _ = _rank_local_assets(
                shot, narration_text, catalog, asset_library, profile,
                exclude_asset_ids=frozenset(used_asset_ids),
                exclude_source_uris=frozenset(used_source_uris),
                media="video", min_duration_s=min(float(measured), MIN_VIDEO_FOOTAGE_SECONDS),
                target_width=output_width, target_height=output_height,
            )
        if video_match is not None and (
            group_match is None or video_match[1] > group_match[1] + 5
        ) and (match is None or video_match[1] >= match[1]):
            asset, score = video_match
            used_asset_ids.add(asset.asset_id)
            if asset.provenance and asset.provenance.source_uri:
                used_source_uris.add(asset.provenance.source_uri)
            resolved.append(ShotVisualResolution(
                shot_id=shot.shot_id,
                scene_id=scene_id,
                status="selected",
                asset_id=asset.asset_id,
                asset_path=str(asset_library.resolve_asset_path(asset)),
                source=asset.provenance.source if asset.provenance else None,
                match_score=score,
                media_kind="video",
                diagnostic=(
                    "Selected a content-verified, non-generated local video clip. "
                    f"It covers {min(float(asset.metadata.get('duration_s', 0.0)), float(measured)):.2f}s "
                    f"of the {float(measured):.2f}s shot; the Film fallback resumes when footage ends. "
                    "The clip is never looped, slowed or frozen. Source and licence review remains required."
                ),
            ))
            continue
        # Search opted-in Commons footage before still-image fallbacks. The measured
        # shot span is mandatory, and CHARACTER_ACTION uses its dedicated rig path.
        if (
            video_match is None
            and allow_commons_acquisition
            and commons_acquirer is not None
            and measured is not None
            and not isinstance(measured, bool)
            and isinstance(measured, (int, float))
            and measured > 0
            and shot.intent is not DirectorIntent.CHARACTER_ACTION
        ):
            asset = _acquire_commons_video(
                shot, narration_text, float(measured),
                acquirer=commons_acquirer, library=asset_library, profile=profile,
                cancel=cancel, exclude_source_uris=frozenset(used_source_uris),
            )
            if asset is not None:
                used_asset_ids.add(asset.asset_id)
                if asset.provenance and asset.provenance.source_uri:
                    used_source_uris.add(asset.provenance.source_uri)
                resolved.append(ShotVisualResolution(
                    shot_id=shot.shot_id, scene_id=scene_id, status="selected",
                    asset_id=asset.asset_id,
                    asset_path=str(asset_library.resolve_asset_path(asset)),
                    source="wikimedia-commons", match_score=25, media_kind="video",
                    diagnostic=(
                        "Automatically acquired and validated a subject-matched Wikimedia Commons video "
                        f"clip ({float(asset.metadata.get('duration_s', 0.0)):.2f}s) covering part or all of a "
                        f"{float(measured):.2f}s shot. The Film fallback resumes at clip end; footage is never "
                        "looped, slowed or frozen. Review the file page, attribution and factual context."
                    ),
                ))
                continue
        if group_match is not None and (
            match is None or group_match[1] + 5 >= match[1]
        ):
            layers, score, group_id = group_match
            first_layer = layers[0]
            used_layer_group_ids.add(group_id)
            used_asset_ids.update(layer.asset_id for layer in layers)
            used_source_uris.update(
                assets_by_id[layer.asset_id].provenance.source_uri
                for layer in layers
                if layer.asset_id in assets_by_id
                and assets_by_id[layer.asset_id].provenance
                and assets_by_id[layer.asset_id].provenance.source_uri
            )
            resolved.append(ShotVisualResolution(
                shot_id=shot.shot_id,
                scene_id=scene_id,
                status="selected",
                asset_id=first_layer.asset_id,
                asset_path=first_layer.asset_path,
                source="visual-layer-group",
                match_score=score,
                diagnostic=(
                    f"Discovered verified layer group {group_id} with {len(layers)} "
                    "independently authored PNG layers; no image segmentation was inferred."
                ),
                visual_layers=layers,
            ))
            continue
        if match is not None:
            asset, score = match
            used_asset_ids.add(asset.asset_id)
            if asset.provenance and asset.provenance.source_uri:
                used_source_uris.add(asset.provenance.source_uri)
            resolved.append(ShotVisualResolution(
                shot_id=shot.shot_id,
                scene_id=scene_id,
                status="selected",
                asset_id=asset.asset_id,
                asset_path=str(asset_library.resolve_asset_path(asset)),
                source=asset.provenance.source if asset.provenance else None,
                match_score=score,
                diagnostic=("Selected the highest-scoring content-verified local asset." + (" Model/media rights review remains required." if asset.provenance and asset.provenance.source.startswith("generated:") else "")),
            ))
            continue

        if allow_commons_acquisition and commons_acquirer is not None:
            asset = _acquire_commons_still(
                shot, narration_text, acquirer=commons_acquirer,
                library=asset_library, profile=profile, cancel=cancel,
                exclude_source_uris=frozenset(used_source_uris),
            )
            if asset is not None:
                used_asset_ids.add(asset.asset_id)
                if asset.provenance and asset.provenance.source_uri:
                    used_source_uris.add(asset.provenance.source_uri)
                resolved.append(ShotVisualResolution(
                    shot_id=shot.shot_id,
                    scene_id=scene_id,
                    status="selected",
                    asset_id=asset.asset_id,
                    asset_path=str(asset_library.resolve_asset_path(asset)),
                    source="wikimedia-commons",
                    match_score=20,
                    diagnostic=(
                        "Imported a subject-matched Wikimedia Commons still; verify its file page, "
                        "attribution and factual context before publication."
                    ),
                ))
                continue

        if generation_runtime is None or provider_id is None:
            # If acquisition is unavailable, reuse a verified visual rather than
            # leave a shot unresolved; only do this after trying distinct matches.
            reuse_group, _ = _rank_layer_groups(
                shot, narration_text, catalog, asset_library, profile,
            )
            reuse_match, _ = _rank_local_assets(
                shot, narration_text, catalog, asset_library, profile,
            )
            if reuse_group is not None and (
                reuse_match is None or reuse_group[1] + 5 >= reuse_match[1]
            ):
                layers, score, group_id = reuse_group
                first_layer = layers[0]
                used_layer_group_ids.add(group_id)
                used_asset_ids.update(layer.asset_id for layer in layers)
                used_source_uris.update(
                    assets_by_id[layer.asset_id].provenance.source_uri
                    for layer in layers
                    if layer.asset_id in assets_by_id
                    and assets_by_id[layer.asset_id].provenance
                    and assets_by_id[layer.asset_id].provenance.source_uri
                )
                resolved.append(ShotVisualResolution(
                    shot_id=shot.shot_id, scene_id=scene_id, status="selected",
                    asset_id=first_layer.asset_id, asset_path=first_layer.asset_path,
                    source="visual-layer-group", match_score=score,
                    diagnostic=(
                        f"Reused verified layer group {group_id} because no distinct "
                        "eligible visual was available for this shot."
                    ),
                    visual_layers=layers,
                ))
                continue
            if reuse_match is not None:
                asset, score = reuse_match
                used_asset_ids.add(asset.asset_id)
                if asset.provenance and asset.provenance.source_uri:
                    used_source_uris.add(asset.provenance.source_uri)
                resolved.append(ShotVisualResolution(
                    shot_id=shot.shot_id, scene_id=scene_id, status="selected",
                    asset_id=asset.asset_id,
                    asset_path=str(asset_library.resolve_asset_path(asset)),
                    source=asset.provenance.source if asset.provenance else None,
                    match_score=score,
                    diagnostic=(
                        "Reused a verified local visual because no distinct eligible "
                        "asset, Commons still or generation provider was available."
                    ),
                ))
                continue
            detail = " ".join(match_diagnostics)
            resolved.append(ShotVisualResolution(
                shot_id=shot.shot_id,
                scene_id=scene_id,
                status="unresolved",
                diagnostic=("No suitable verified still or complete visual-layer group and no generation provider was selected. "
                            "Use a profile-compatible procedural fallback or configure a provider. "
                            + " ".join(group_diagnostics) + " " + detail).strip(),
            ))
            continue

        request_id = "vxp105-" + uuid4().hex
        request = VisualGenerationRequest(
            request_id=request_id,
            scene_id=scene_id,
            prompt=shot.visual_prompt,
            width=width,
            height=height,
            output_format="png",
            image_count=1,
            style_tags=tuple(dict.fromkeys((shot.intent.value, shot.style_family) + tuple(profile.visual_defaults.style_tags))),
            metadata={
                "plan_id": plan.plan_id,
                "shot_id": shot.shot_id,
                "profile_id": profile.profile_id,
                "intent": shot.intent.value,
                "visual_subject": shot.visual_subject,
                "timing": shot.timing.to_dict(),
                "rights_review_required": True,
            },
        )
        try:
            generated = generation_runtime.generate(
                request,
                provider_id,
                allow_network=allow_network,
                allow_api_key=allow_api_key,
                progress=progress,
            )
        except VisualGenerationCancelled:
            raise
        except VisualGenerationRuntimeError as exc:
            resolved.append(ShotVisualResolution(
                shot_id=shot.shot_id,
                scene_id=scene_id,
                status="unresolved",
                provider_id=provider_id,
                diagnostic=f"Visual generation failed [{exc.code}]: {exc}",
            ))
            continue

        if len(generated.assets) != 1:
            raise ShotVisualAcquisitionError("generation runtime did not return exactly one image for the shot")
        asset = generated.assets[0]
        if asset.kind != "generated-image" or not asset.provenance or not asset.provenance.source.startswith("generated:"):
            raise ShotVisualAcquisitionError("generation runtime returned an asset without generated-image provenance")
        if not asset_library.verify_asset(asset):
            raise ShotVisualAcquisitionError("generated image failed content verification")
        used_asset_ids.add(asset.asset_id)
        if asset.provenance and asset.provenance.source_uri:
            used_source_uris.add(asset.provenance.source_uri)
        resolved.append(ShotVisualResolution(
            shot_id=shot.shot_id,
            scene_id=scene_id,
            status="generated",
            asset_id=asset.asset_id,
            asset_path=str(asset_library.resolve_asset_path(asset)),
            source=asset.provenance.source,
            provider_id=provider_id,
            diagnostic="Generated and imported one still image; model/media rights review remains required.",
        ))

    # Refresh after optional Commons imports, then attach measured per-shot
    # durations so the attribution manifest can report actual footage coverage.
    final_assets = {asset.asset_id: asset for asset in asset_library.load_catalog().assets}
    coverage_resolutions = []
    for item in resolved:
        measured = (shot_durations or {}).get(item.shot_id)
        if (
            isinstance(measured, bool) or not isinstance(measured, (int, float))
            or not math.isfinite(float(measured)) or float(measured) <= 0
        ):
            measured = None
        asset = final_assets.get(item.asset_id) if item.asset_id else None
        media_duration = None
        if item.media_kind == "video" and asset is not None:
            value = asset.metadata.get("duration_s")
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value)):
                media_duration = float(value)
        coverage_resolutions.append(replace(
            item,
            shot_duration_s=float(measured) if measured is not None else None,
            media_duration_s=media_duration,
        ))

    return DirectorVisualResolution(
        plan_id=plan.plan_id,
        source_fingerprint=plan.source_fingerprint,
        profile_id=plan.profile_id,
        shots=tuple(coverage_resolutions),
    )
