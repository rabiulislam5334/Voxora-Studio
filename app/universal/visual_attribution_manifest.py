"""Export per-shot visual source and licence records for Auto Produce outputs."""
from __future__ import annotations

import json
from typing import Any

from app.universal.director_visual_acquisition import DirectorVisualResolution
from app.universal.visual_assets import VisualAssetCatalog


def build_visual_attribution_manifest(
    resolution: DirectorVisualResolution,
    catalog: VisualAssetCatalog,
) -> dict[str, Any]:
    """Build a stable, privacy-conscious source manifest for selected shot assets."""
    if not isinstance(resolution, DirectorVisualResolution):
        raise TypeError("resolution must be a DirectorVisualResolution")
    if not isinstance(catalog, VisualAssetCatalog):
        raise TypeError("catalog must be a VisualAssetCatalog")
    assets = {asset.asset_id: asset for asset in catalog.assets}
    def asset_record(asset):
        provenance = asset.provenance
        metadata = dict(provenance.metadata) if provenance else {}
        return {
            "asset_id": asset.asset_id,
            "asset_sha256": asset.content_sha256,
            "media_type": asset.media_type,
            "width": asset.width,
            "height": asset.height,
            "source": provenance.source if provenance else "unknown",
            "license": provenance.license if provenance else None,
            "attribution": provenance.attribution if provenance else None,
            "source_page": provenance.source_uri if provenance else None,
            "creator": metadata.get("creator"),
            "credit": metadata.get("credit"),
            "license_url": metadata.get("license_url"),
            "usage_terms": metadata.get("usage_terms"),
            "file_title": metadata.get("file_title"),
            "description": metadata.get("description"),
            "original_media_url": metadata.get("original_media_url"),
        }

    shots = []
    for shot in resolution.shots:
        if shot.status not in {"selected", "generated"}:
            continue
        if not shot.asset_id:
            raise ValueError(f"resolved shot {shot.shot_id} has no asset ID")
        asset = assets.get(shot.asset_id)
        if asset is None:
            raise ValueError(f"resolved asset {shot.asset_id} is missing from the asset catalog")
        record = {
            "shot_id": shot.shot_id,
            "scene_id": shot.scene_id,
            **asset_record(asset),
        }
        if shot.visual_layers:
            layer_records = []
            for layer in shot.visual_layers:
                layer_asset = assets.get(layer.asset_id)
                if layer_asset is None:
                    raise ValueError(
                        f"resolved layer asset {layer.asset_id} is missing from the asset catalog"
                    )
                layer_records.append({
                    **asset_record(layer_asset),
                    "depth": layer.depth,
                    "bounds": {
                        "x": layer.x, "y": layer.y,
                        "width": layer.width, "height": layer.height,
                    },
                    "layer_order": layer.layer_order,
                })
            record["visual_layers"] = layer_records
        shots.append(record)
    coverage = []
    for shot in resolution.shots:
        shot_duration = shot.shot_duration_s
        footage_duration = shot.media_duration_s if shot.media_kind == "video" else None
        footage_used = (
            min(shot_duration, footage_duration)
            if shot_duration is not None and footage_duration is not None else 0.0
        )
        coverage.append({
            "shot_id": shot.shot_id,
            "scene_id": shot.scene_id,
            "status": shot.status,
            "visual_kind": (
                "video-footage" if shot.media_kind == "video" and shot.asset_id
                else "still-or-layer" if shot.asset_id else "unresolved"
            ),
            "shot_duration_s": shot_duration,
            "footage_duration_s": footage_duration,
            "footage_coverage_ratio": (
                round(footage_used / shot_duration, 4)
                if shot_duration is not None and shot_duration > 0 else 0.0
            ),
            "diagnostic": shot.diagnostic,
        })
    return {
        "schema_version": 1,
        "plan_id": resolution.plan_id,
        "script_sha256": resolution.source_fingerprint,
        "profile_id": resolution.profile_id,
        "shots": shots,
        "coverage": coverage,
    }


def serialize_visual_attribution_manifest(
    resolution: DirectorVisualResolution,
    catalog: VisualAssetCatalog,
) -> str:
    """Serialize the manifest as deterministic UTF-8 JSON text."""
    return json.dumps(
        build_visual_attribution_manifest(resolution, catalog),
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    ) + "\n"
