from __future__ import annotations

import json
import struct
from dataclasses import replace
from pathlib import Path

import pytest

from app.universal.asset_library import VisualAssetLibrary
from app.universal.director_visual_acquisition import (
    ShotVisualAcquisitionError,
    resolve_director_plan_visuals,
)
from app.universal.narration_segmentation import segment_narration
from app.universal.production_director import ProductionDirector
from app.universal.profiles.models import ChannelProfile
from app.universal.visual_assets import AssetProvenance
from app.universal.visual_generation import (
    VisualGenerationProviderCapabilities,
    VisualGenerationProviderDescriptor,
)
from app.universal.visual_generation_runtime import VisualGenerationRuntime
from app.universal.wikimedia_commons import CommonsImageResult, WikimediaCommonsAcquirer


def _profile():
    return ChannelProfile.from_dict({
        "schema_version": 1,
        "profile_id": "quasivanta",
        "display_name": "Quasivanta",
        "visual_defaults": {
            "style_family": "cinematic_scientific_visualization",
            "style_tags": ["infographics"],
            "mood": ["curious"],
            "composition_guidance": ["Keep visual claims proportional to narration."],
        },
    })


def _plan():
    script = "Why does the planet move? Its orbit follows gravity."
    source = segment_narration(script, source_id="vxp105-test", total_duration_ms=8000)
    profile = _profile()
    return script, source, profile, ProductionDirector().create_plan(source, profile)


def _png_bytes(width=32, height=24):
    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", 13) + b"IHDR"
        + struct.pack(">II", width, height)
        + b"\x08\x06\x00\x00\x00"
        + b"\x00\x00\x00\x00"
        + b"test-image-payload"
    )


def _import_asset(
    library, tmp_path, *, asset_id, tags, provenance, width=32, height=24,
):
    source = tmp_path / f"{asset_id}.png"
    source.write_bytes(_png_bytes(width, height))
    return library.import_file(
        source, asset_id=asset_id, tags=tags, provenance=provenance
    )


class _FakeProvider:
    def __init__(self):
        self.descriptor = VisualGenerationProviderDescriptor(
            provider_id="fake-local",
            display_name="Fake Local",
            version="test",
            capabilities=VisualGenerationProviderCapabilities(
                output_formats=("png",),
                max_width=512,
                max_height=512,
                max_images_per_request=1,
                requires_network=False,
                requires_api_key=False,
            ),
            available=True,
            unavailable_reason="",
        )
        self.calls = []

    def generate(self, request, output_dir: Path, cancel_event, progress):
        self.calls.append(request)
        path = output_dir / "shot.png"
        path.write_bytes(_png_bytes(64, 64))
        progress(1, 1, "fixture generated")
        return (path,)


def _import_layer_group(library, tmp_path, *, group_id="voyager-scene", incomplete=False):
    members = (
        ("layer-background", "background", 0.0, 0, (0.05, 0.05, 0.90, 0.90)),
        ("layer-midground", "midground", 0.5, 1, (0.10, 0.10, 0.80, 0.80)),
        ("layer-foreground", "foreground", 1.0, 2, (0.15, 0.15, 0.70, 0.70)),
    )
    if incomplete:
        members = members[:1]
    imported = []
    for asset_id, role, depth, order, bounds in members:
        asset = _import_asset(
            library, tmp_path, asset_id=asset_id, tags=("Voyager 1", "spacecraft"),
            provenance=AssetProvenance(source="user-upload"),
        )
        imported.append((asset, role, depth, order, bounds))
    payload = json.loads(library.catalog_path.read_text(encoding="utf-8"))
    by_id = {asset_id: (role, depth, order, bounds) for asset_id, role, depth, order, bounds in members}
    for item in payload["assets"]:
        if item["asset_id"] not in by_id:
            continue
        role, depth, order, bounds = by_id[item["asset_id"]]
        x, y, width, height = bounds
        item["metadata"] = {
            "keywords": "Voyager 1 spacecraft",
            "visual_layer_group": {
                "group_id": group_id,
                "role": role,
                "depth": depth,
                "layer_order": order,
                "bounds": {"x": x, "y": y, "width": width, "height": height},
            },
        }
    library.catalog_path.write_text(
        json.dumps(payload, ensure_ascii=False, sort_keys=True), encoding="utf-8",
    )
    return tuple(asset for asset, *_rest in imported)


def test_discovers_complete_verified_layer_group_for_director_shot(tmp_path):
    script = "Why did Voyager 1 travel beyond the solar system?"
    narration_source = segment_narration(script, source_id="voyager-layer-group", total_duration_ms=5000)
    profile = _profile()
    plan = ProductionDirector().create_plan(narration_source, profile)
    library = VisualAssetLibrary(tmp_path / "library")
    assets = _import_layer_group(library, tmp_path)

    result = resolve_director_plan_visuals(
        plan, script=script, narration_source=narration_source, profile=profile,
        asset_library=library, approved=True,
    )

    shot = result.shots[0]
    assert shot.status == "selected"
    assert shot.source == "visual-layer-group"
    assert len(shot.visual_layers) == 3
    assert {layer.asset_id for layer in shot.visual_layers} == {asset.asset_id for asset in assets}
    assert [layer.layer_order for layer in shot.visual_layers] == [0, 1, 2]
    assert [layer.depth for layer in shot.visual_layers] == [0.0, 0.5, 1.0]


def test_incomplete_layer_group_is_not_selected_as_a_flat_still(tmp_path):
    script = "Why did Voyager 1 travel beyond the solar system?"
    narration_source = segment_narration(script, source_id="voyager-incomplete-group", total_duration_ms=5000)
    profile = _profile()
    plan = ProductionDirector().create_plan(narration_source, profile)
    library = VisualAssetLibrary(tmp_path / "library")
    _import_layer_group(library, tmp_path, incomplete=True)

    result = resolve_director_plan_visuals(
        plan, script=script, narration_source=narration_source, profile=profile,
        asset_library=library, approved=True,
    )

    assert result.shots[0].status == "unresolved"
    assert result.shots[0].visual_layers == ()


def test_selects_best_verified_local_asset_before_generation(tmp_path):
    script, narration_source, profile, plan = _plan()
    library = VisualAssetLibrary(tmp_path / "library")
    _import_asset(
        library, tmp_path, asset_id="unverified-match", tags=("gravity",),
        provenance=None,
    )
    _import_asset(
        library, tmp_path, asset_id="unknown-license", tags=("gravity",),
        provenance=AssetProvenance(source="commons", license="All rights reserved"),
    )
    _import_asset(
        library, tmp_path, asset_id="planet-question", tags=("planet", "question_reveal"),
        provenance=AssetProvenance(source="user-upload"),
    )
    selected = _import_asset(
        library, tmp_path, asset_id="gravity-diagram", tags=("gravity", "diagram"),
        provenance=AssetProvenance(source="user-upload"),
    )
    provider = _FakeProvider()
    runtime = VisualGenerationRuntime(library, [provider])

    result = resolve_director_plan_visuals(
        plan, script=script, narration_source=narration_source, profile=profile, asset_library=library,
        generation_runtime=runtime, provider_id="fake-local", approved=True,
    )

    diagram = next(item for item in result.shots if item.shot_id == plan.shots[1].shot_id)
    assert diagram.status == "selected"
    assert diagram.asset_id == selected.asset_id
    assert diagram.source == "user-upload"
    assert provider.calls == []


def test_generates_one_image_for_each_unmatched_shot_with_explicit_provider(tmp_path):
    script, narration_source, profile, plan = _plan()
    library = VisualAssetLibrary(tmp_path / "library")
    provider = _FakeProvider()
    runtime = VisualGenerationRuntime(library, [provider])
    events = []

    result = resolve_director_plan_visuals(
        plan, script=script, narration_source=narration_source, profile=profile, asset_library=library,
        generation_runtime=runtime, provider_id="fake-local", approved=True,
        progress=events.append,
    )

    assert len(result.shots) == len(plan.shots)
    assert all(item.status == "generated" for item in result.shots)
    assert all(item.asset_id and item.asset_path for item in result.shots)
    assert len(provider.calls) == len(plan.shots)
    assert all(call.metadata["rights_review_required"] is True for call in provider.calls)
    assert result.is_complete


def test_does_not_generate_or_claim_success_without_provider(tmp_path):
    script, narration_source, profile, plan = _plan()
    library = VisualAssetLibrary(tmp_path / "library")

    result = resolve_director_plan_visuals(
        plan, script=script, narration_source=narration_source, profile=profile, asset_library=library, approved=True,
    )

    assert not result.is_complete
    assert all(item.status == "unresolved" for item in result.shots)
    assert all("no generation provider" in item.diagnostic for item in result.shots)


def test_requires_explicit_approval_and_rejects_stale_script_or_profile(tmp_path):
    script, narration_source, profile, plan = _plan()
    library = VisualAssetLibrary(tmp_path / "library")
    with pytest.raises(ShotVisualAcquisitionError, match="explicit approval"):
        resolve_director_plan_visuals(
            plan, script=script, narration_source=narration_source, profile=profile, asset_library=library, approved=False,
        )
    with pytest.raises(ShotVisualAcquisitionError, match="stale"):
        resolve_director_plan_visuals(
            plan, script=script + " changed", narration_source=narration_source, profile=profile,
            asset_library=library, approved=True,
        )
    other_profile = ChannelProfile.from_dict({
        "schema_version": 1, "profile_id": "veltracis", "display_name": "Veltracis",
        "visual_defaults": {
            "style_family": "documentary_collage_2_5d",
            "style_tags": ["sketch"], "mood": ["mysterious"],
            "composition_guidance": ["Do not invent historical evidence."],
        },
    })
    with pytest.raises(ShotVisualAcquisitionError, match="active channel profile"):
        resolve_director_plan_visuals(
            plan, script=script, narration_source=narration_source, profile=other_profile,
            asset_library=library, approved=True,
        )


def test_rejects_scene_plan_that_does_not_reference_every_shot_once(tmp_path):
    script, narration_source, profile, plan = _plan()
    broken_scene = replace(plan.scenes[0], shot_ids=())
    broken_plan = replace(plan, scenes=(broken_scene,) + plan.scenes[1:])
    with pytest.raises(ShotVisualAcquisitionError, match="every shot exactly once"):
        resolve_director_plan_visuals(
            broken_plan, script=script, narration_source=narration_source, profile=profile,
            asset_library=VisualAssetLibrary(tmp_path / "library"), approved=True,
        )


def test_generation_runtime_must_share_the_same_asset_library(tmp_path):
    script, narration_source, profile, plan = _plan()
    library = VisualAssetLibrary(tmp_path / "library")
    other_library = VisualAssetLibrary(tmp_path / "other")
    runtime = VisualGenerationRuntime(other_library, [_FakeProvider()])
    with pytest.raises(ShotVisualAcquisitionError, match="same VisualAssetLibrary"):
        resolve_director_plan_visuals(
            plan, script=script, narration_source=narration_source, profile=profile, asset_library=library,
            generation_runtime=runtime, provider_id="fake-local", approved=True,
        )


def test_exact_script_subject_outweighs_generic_keyword_overlap(tmp_path):
    script = "Why did Voyager 1 travel beyond the solar system?"
    narration_source = segment_narration(script, source_id="voyager-ranking", total_duration_ms=5000)
    profile = _profile()
    plan = ProductionDirector().create_plan(narration_source, profile)
    assert plan.shots[0].visual_subject == "Voyager 1"

    library = VisualAssetLibrary(tmp_path / "library")
    generic = _import_asset(
        library, tmp_path, asset_id="generic-space",
        tags=("solar", "system", "question_reveal"),
        provenance=AssetProvenance(source="user-upload"),
        width=3840, height=2160,
    )
    exact = _import_asset(
        library, tmp_path, asset_id="voyager-one",
        tags=("Voyager 1",),
        provenance=AssetProvenance(source="user-upload"),
        width=512, height=512,
    )

    result = resolve_director_plan_visuals(
        plan, script=script, narration_source=narration_source, profile=profile,
        asset_library=library, approved=True,
    )

    assert result.shots[0].status == "selected"
    assert result.shots[0].asset_id == exact.asset_id
    assert result.shots[0].asset_id != generic.asset_id



def test_prefers_higher_resolution_asset_for_equal_semantic_matches(tmp_path):
    script, narration_source, profile, plan = _plan()
    library = VisualAssetLibrary(tmp_path / "library")
    low_resolution = _import_asset(
        library, tmp_path, asset_id="planet-low-resolution",
        tags=("planet", "gravity"),
        provenance=AssetProvenance(source="user-upload"),
        width=320, height=180,
    )
    high_resolution = _import_asset(
        library, tmp_path, asset_id="planet-high-resolution",
        tags=("planet", "gravity"),
        provenance=AssetProvenance(source="user-upload"),
        width=1920, height=1080,
    )

    result = resolve_director_plan_visuals(
        plan, script=script, narration_source=narration_source, profile=profile,
        asset_library=library, approved=True, output_width=1280, output_height=720,
    )

    assert result.shots[0].status == "selected"
    assert result.shots[0].asset_id == high_resolution.asset_id
    assert result.shots[0].asset_id != low_resolution.asset_id


def test_commons_acquisition_is_never_called_without_explicit_consent(tmp_path, monkeypatch):
    script = "Why did Voyager 1 travel beyond the solar system?"
    narration_source = segment_narration(script, source_id="voyager-commons-off", total_duration_ms=5000)
    profile = _profile()
    plan = ProductionDirector().create_plan(narration_source, profile)
    library = VisualAssetLibrary(tmp_path / "library")

    def unexpected_search(*args, **kwargs):
        raise AssertionError("Commons search must remain disabled without consent")

    monkeypatch.setattr(WikimediaCommonsAcquirer, "search", unexpected_search)
    result = resolve_director_plan_visuals(
        plan, script=script, narration_source=narration_source, profile=profile,
        asset_library=library, approved=True, commons_acquirer=WikimediaCommonsAcquirer(),
        allow_commons_acquisition=False,
    )
    assert all(item.status == "unresolved" for item in result.shots)


def test_commons_import_requires_exact_director_subject_match(tmp_path, monkeypatch):
    script = "Why did Voyager 1 travel beyond the solar system?"
    narration_source = segment_narration(script, source_id="voyager-commons-on", total_duration_ms=5000)
    profile = _profile()
    plan = ProductionDirector().create_plan(narration_source, profile)
    assert plan.shots[0].visual_subject == "Voyager 1"
    library = VisualAssetLibrary(tmp_path / "library")
    irrelevant = CommonsImageResult(
        title="File:Solar system illustration.png", description="Planets orbiting the Sun",
        creator="Artist", credit="Archive", license_short_name="CC BY 4.0",
        license_url="https://creativecommons.org/licenses/by/4.0/", usage_terms="CC BY 4.0",
        attribution="Artist — Archive",
        file_page_url="https://commons.wikimedia.org/wiki/File:Solar_system_illustration.png",
        download_url="https://upload.wikimedia.org/wikipedia/commons/a/a.png",
        media_type="image/png", width=32, height=24, search_query="Voyager 1",
    )
    matching = CommonsImageResult(
        title="File:Voyager 1 spacecraft.jpg", description="Voyager 1 spacecraft probe",
        creator="NASA", credit="NASA/JPL", license_short_name="Public domain",
        license_url="https://creativecommons.org/publicdomain/mark/1.0/",
        usage_terms="Public domain", attribution="NASA — NASA/JPL",
        file_page_url="https://commons.wikimedia.org/wiki/File:Voyager_1_spacecraft.jpg",
        download_url="https://upload.wikimedia.org/wikipedia/commons/a/a.png",
        media_type="image/png", width=32, height=24, search_query="Voyager 1",
    )
    searched = []

    def fake_search(self, query, *, allow_network=False, limit=8):
        searched.append((query, allow_network, limit))
        return (irrelevant, matching)

    monkeypatch.setattr(WikimediaCommonsAcquirer, "search", fake_search)
    monkeypatch.setattr(
        "app.universal.wikimedia_commons._read_url",
        lambda url, *, timeout, max_bytes: _png_bytes(),
    )
    result = resolve_director_plan_visuals(
        plan, script=script, narration_source=narration_source, profile=profile,
        asset_library=library, approved=True, commons_acquirer=WikimediaCommonsAcquirer(),
        allow_commons_acquisition=True,
    )
    first = result.shots[0]
    assert searched[0] == ("Voyager 1", True, 8)
    assert first.status == "selected"
    assert first.source == "wikimedia-commons"
    assert first.asset_id is not None and first.asset_path is not None
    imported = next(asset for asset in library.load_catalog().assets if asset.asset_id == first.asset_id)
    assert imported.provenance is not None
    assert imported.provenance.source == "wikimedia-commons"
    assert imported.provenance.attribution == "NASA — NASA/JPL"


def test_prefers_distinct_verified_local_visuals_across_director_shots(tmp_path):
    script, narration_source, profile, plan = _plan()
    assert len(plan.shots) >= 2
    library = VisualAssetLibrary(tmp_path / "library")
    first = _import_asset(
        library, tmp_path, asset_id="a-planet-visual", tags=("planet", "gravity"),
        provenance=AssetProvenance(source="user-upload"),
    )
    second = _import_asset(
        library, tmp_path, asset_id="b-planet-visual", tags=("planet", "gravity"),
        provenance=AssetProvenance(source="user-upload"),
    )

    result = resolve_director_plan_visuals(
        plan, script=script, narration_source=narration_source, profile=profile,
        asset_library=library, approved=True,
    )

    selected_ids = [item.asset_id for item in result.shots if item.status == "selected"]
    assert selected_ids[:2] == [first.asset_id, second.asset_id]
    assert len(selected_ids) == len(set(selected_ids))


def test_does_not_reuse_one_still_across_unmatched_director_shots(tmp_path):
    script, narration_source, profile, plan = _plan()
    assert len(plan.shots) >= 2
    library = VisualAssetLibrary(tmp_path / "library")
    only_asset = _import_asset(
        library, tmp_path, asset_id="only-planet-visual", tags=("planet", "gravity"),
        provenance=AssetProvenance(source="user-upload"),
    )

    result = resolve_director_plan_visuals(
        plan, script=script, narration_source=narration_source, profile=profile,
        asset_library=library, approved=True,
    )

    assert result.shots[0].status == "selected"
    assert result.shots[0].asset_id == only_asset.asset_id
    assert all(item.status == "unresolved" for item in result.shots[1:])
    assert all(item.asset_id is None for item in result.shots[1:])
    assert all("procedural fallback" in item.diagnostic for item in result.shots[1:])
