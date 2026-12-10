from __future__ import annotations

import json

import pytest

from app.universal.director_visual_acquisition import DirectorVisualResolution, ShotVisualLayerResolution, ShotVisualResolution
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


def test_manifest_records_every_discovered_visual_layer_source():
    background = VisualAsset(
        asset_id="layer-background", kind="image", location="assets/background.png",
        content_sha256="c" * 64, media_type="image/png", width=1920, height=1080,
        provenance=AssetProvenance(source="user-upload", attribution="Background artist"),
    )
    foreground = VisualAsset(
        asset_id="layer-foreground", kind="image", location="assets/foreground.png",
        content_sha256="d" * 64, media_type="image/png", width=1920, height=1080,
        provenance=AssetProvenance(source="user-upload", attribution="Foreground artist"),
    )
    resolution = DirectorVisualResolution(
        plan_id="layered-plan", source_fingerprint="e" * 64, profile_id="quasivanta",
        shots=(ShotVisualResolution(
            shot_id="shot-layered", scene_id="scene-layered", status="selected",
            asset_id=background.asset_id, asset_path="private/background.png",
            source="visual-layer-group",
            visual_layers=(
                ShotVisualLayerResolution(background.asset_id, "private/background.png", 0.0, 0.0, 0.0, 1.0, 1.0, 0),
                ShotVisualLayerResolution(foreground.asset_id, "private/foreground.png", 1.0, 0.1, 0.1, 0.8, 0.8, 1),
            ),
        ),),
    )
    catalog = VisualAssetCatalog(
        catalog_id="layered-catalog", assets=(background, foreground),
    )

    manifest = build_visual_attribution_manifest(resolution, catalog)

    layers = manifest["shots"][0]["visual_layers"]
    assert [item["asset_id"] for item in layers] == [
        "layer-background", "layer-foreground",
    ]
    assert [item["depth"] for item in layers] == [0.0, 1.0]
    assert [item["attribution"] for item in layers] == [
        "Background artist", "Foreground artist",
    ]
    assert "private/foreground.png" not in json.dumps(manifest)


def test_manifest_serialization_is_deterministic_and_valid_json():
    resolution, catalog = _fixture()

    first = serialize_visual_attribution_manifest(resolution, catalog)
    second = serialize_visual_attribution_manifest(resolution, catalog)

    assert first == second
    assert json.loads(first)["schema_version"] == 1


def test_manifest_reports_footage_and_fallback_coverage_per_shot():
    video = VisualAsset(
        asset_id="short-video", kind="video", location="assets/short-video.mp4",
        content_sha256="f" * 64, media_type="video/mp4", width=1280, height=720,
        provenance=AssetProvenance(source="wikimedia-commons", license="CC BY 4.0"),
    )
    resolution = DirectorVisualResolution(
        plan_id="coverage-plan", source_fingerprint="1" * 64, profile_id="quasivanta",
        shots=(
            ShotVisualResolution(
                shot_id="shot-footage", scene_id="scene-1", status="selected",
                asset_id=video.asset_id, asset_path="private/short-video.mp4",
                source="wikimedia-commons", media_kind="video",
                shot_duration_s=4.0, media_duration_s=2.0,
                diagnostic="2 seconds of footage; fallback resumes after clip end.",
            ),
            ShotVisualResolution(
                shot_id="shot-fallback", scene_id="scene-2", status="unresolved",
                shot_duration_s=3.0, diagnostic="No eligible footage; procedural fallback.",
            ),
        ),
    )
    catalog = VisualAssetCatalog(catalog_id="coverage-catalog", assets=(video,))

    report = build_visual_attribution_manifest(resolution, catalog)["coverage"]

    assert report[0]["visual_kind"] == "video-footage"
    assert report[0]["footage_coverage_ratio"] == 0.5
    assert report[0]["footage_duration_s"] == 2.0
    assert report[1]["visual_kind"] == "unresolved"
    assert report[1]["footage_coverage_ratio"] == 0.0
    assert "procedural fallback" in report[1]["diagnostic"]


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
