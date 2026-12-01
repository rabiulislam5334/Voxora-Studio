from __future__ import annotations

import json

import pytest

from app.universal.director_visual_acquisition import DirectorVisualResolution, ShotVisualResolution
from app.universal.visual_assets import AssetProvenance, VisualAsset, VisualAssetCatalog
from app.universal.visual_attribution_manifest import (
    build_visual_attribution_manifest,
    serialize_visual_attribution_manifest,
)


def _fixture():
    asset = VisualAsset(
        asset_id="commons-voyager",
        kind="image",
        location="assets/commons-voyager.png",
        content_sha256="a" * 64,
        media_type="image/jpeg",
        width=1600,
        height=900,
        provenance=AssetProvenance(
            source="wikimedia-commons",
            license="CC BY-SA 4.0",
            attribution="NASA / Wikimedia Commons",
            source_uri="https://commons.wikimedia.org/wiki/File:Voyager.jpg",
            metadata={
                "creator": "NASA",
                "credit": "NASA/JPL",
                "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
                "usage_terms": "Attribution required",
                "file_title": "File:Voyager.jpg",
                "description": "Voyager spacecraft",
                "original_media_url": "https://upload.wikimedia.org/example.jpg",
            },
        ),
    )
    catalog = VisualAssetCatalog(catalog_id="test-catalog", assets=(asset,))
    resolution = DirectorVisualResolution(
        plan_id="director-plan-1",
        source_fingerprint="b" * 64,
        profile_id="quasivanta",
        shots=(
            ShotVisualResolution(
                shot_id="shot-1", scene_id="scene-1", status="selected",
                asset_id=asset.asset_id, asset_path="private/local/path.png",
                source="wikimedia-commons", diagnostic="subject matched",
            ),
            ShotVisualResolution(
                shot_id="shot-2", scene_id="scene-2", status="unresolved",
                diagnostic="procedural fallback",
            ),
        ),
    )
    return resolution, catalog


def test_manifest_preserves_commons_attribution_and_omits_local_paths():
    resolution, catalog = _fixture()

    manifest = build_visual_attribution_manifest(resolution, catalog)

    assert manifest["plan_id"] == "director-plan-1"
    assert len(manifest["shots"]) == 1
    shot = manifest["shots"][0]
    assert shot["shot_id"] == "shot-1"
    assert shot["source"] == "wikimedia-commons"
    assert shot["license"] == "CC BY-SA 4.0"
    assert shot["attribution"] == "NASA / Wikimedia Commons"
    assert shot["source_page"] == "https://commons.wikimedia.org/wiki/File:Voyager.jpg"
    assert shot["license_url"] == "https://creativecommons.org/licenses/by-sa/4.0/"
    assert shot["creator"] == "NASA"
    assert "private/local/path.png" not in json.dumps(manifest)


def test_manifest_serialization_is_deterministic_and_valid_json():
    resolution, catalog = _fixture()

    first = serialize_visual_attribution_manifest(resolution, catalog)
    second = serialize_visual_attribution_manifest(resolution, catalog)

    assert first == second
    assert json.loads(first)["schema_version"] == 1


def test_manifest_rejects_missing_asset_record():
    resolution, catalog = _fixture()
    broken = DirectorVisualResolution(
        plan_id=resolution.plan_id,
        source_fingerprint=resolution.source_fingerprint,
        profile_id=resolution.profile_id,
        shots=(replace_shot_asset(resolution.shots[0], "missing-asset"),),
    )

    with pytest.raises(ValueError, match="missing from the asset catalog"):
        build_visual_attribution_manifest(broken, catalog)


def replace_shot_asset(shot, asset_id):
    from dataclasses import replace
    return replace(shot, asset_id=asset_id)
