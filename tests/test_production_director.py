from __future__ import annotations

import pytest

from app.universal.production_director import (
    DirectorIntent,
    ProductionDirector,
    ProductionDirectorConfig,
    SceneRole,
)
from app.universal.profiles.models import ChannelProfile
from app.universal.storyboard import StoryboardValidationError, TimingBasis
from app.universal.narration_segmentation import segment_narration


def profile(profile_id="quasivanta", style="cinematic_scientific_visualization", tags=("infographics",)):
    return ChannelProfile.from_dict({
        "schema_version": 1,
        "profile_id": profile_id,
        "display_name": profile_id.title(),
        "visual_defaults": {
            "style_family": style,
            "style_tags": list(tags),
            "mood": ["curious"],
            "composition_guidance": ["Keep visual claims proportional to the narration."],
        },
    })


def test_director_creates_stable_profile_aware_scene_and_shot_plan():
    source = segment_narration(
        "Why does the planet move? Its orbit follows gravity.",
        source_id="script-01",
        total_duration_ms=8000,
    )
    director = ProductionDirector()
    first = director.create_plan(source, profile())
    second = director.create_plan(source, profile())

    assert first.to_dict() == second.to_dict()
    assert first.plan_id.startswith("director-")
    assert first.profile_id == "quasivanta"
    assert first.profile_style_family == "cinematic_scientific_visualization"
    assert len(first.shots) == len(source.units)
    assert first.shots[0].intent is DirectorIntent.QUESTION_REVEAL
    assert first.shots[1].intent is DirectorIntent.DIAGRAM
    assert all("cinematic_scientific_visualization" in shot.visual_prompt for shot in first.shots)
    assert all(shot.timing.basis is TimingBasis.ESTIMATED for shot in first.shots)
    assert first.requires_review is True


def test_director_preserves_measured_timing_and_narration_unit_mapping():
    from app.universal.storyboard import TimingInterval
    source = segment_narration(
        "The ship crossed the ocean. The archive preserved a handwritten manuscript.",
        source_id="script-02",
        measured_timings={
            "unit-0001": TimingInterval(200, 1900, TimingBasis.MEASURED),
            "unit-0002": TimingInterval(2100, 4100, TimingBasis.MEASURED),
        },
    )
    plan = ProductionDirector().create_plan(source, profile("veltracis", "documentary_collage_2_5d"))
    assert [shot.timing for shot in plan.shots] == [unit.timing for unit in source.units]
    assert [shot.narration_unit_ids for shot in plan.shots] == [
        (unit.unit_id,) for unit in source.units
    ]
    assert plan.shots[0].intent is DirectorIntent.MAP
    assert plan.shots[1].intent is DirectorIntent.EVIDENCE


def test_scene_roles_follow_recovered_intro_outro_rule():
    source = segment_narration(
        "A question begins.\n\nA map shows the route.\n\nA document reveals the answer.",
        source_id="roles",
        total_duration_ms=9000,
    )
    plan = ProductionDirector().create_plan(source, profile("veltracis", "documentary_collage_2_5d"))
    assert len(plan.scenes) == 3
    assert [scene.role for scene in plan.scenes] == [
        SceneRole.INTRO, SceneRole.BODY, SceneRole.OUTRO
    ]

    two_scene_source = segment_narration(
        "A question begins.\n\nA map shows the route.",
        source_id="two-scenes",
        total_duration_ms=6000,
    )
    two_scene_plan = ProductionDirector().create_plan(
        two_scene_source, profile("veltracis", "documentary_collage_2_5d")
    )
    assert len(two_scene_plan.scenes) == 2
    assert all(scene.role is SceneRole.BODY for scene in two_scene_plan.scenes)


def test_director_applies_rihvaya_sensitive_visual_constraints():
    source = segment_narration(
        "The story describes a journey through the desert.",
        source_id="faith-story",
    )
    plan = ProductionDirector().create_plan(
        source, profile("rihvaya", "respectful_islamic_documentary")
    )
    prompt = plan.shots[0].visual_prompt
    assert "Never depict Prophets or Sahaba with identifiable facial features." in prompt
    assert "Do not invent religious dialogue" in prompt


def test_director_groups_shots_within_configured_bound():
    source = segment_narration(
        "A quiet forest appeared. Birds moved above the trees. The wind crossed the valley. A storm approached.",
        source_id="bounded",
        total_duration_ms=12000,
    )
    plan = ProductionDirector(ProductionDirectorConfig(max_shots_per_scene=2)).create_plan(
        source, profile("sizzjin", "cinematic_illustration_2_5d")
    )
    assert all(len(scene.shot_ids) <= 2 for scene in plan.scenes)


def test_director_rejects_empty_script_and_invalid_config():
    empty = segment_narration("", source_id="empty")
    with pytest.raises(StoryboardValidationError, match="non-empty script"):
        ProductionDirector().create_plan(empty, profile())
    with pytest.raises(StoryboardValidationError, match="from 1 to 12"):
        ProductionDirectorConfig(max_shots_per_scene=13)



def test_director_only_routes_explicit_walking_verbs_to_walk_cycle():
    walked = segment_narration("The explorer walked slowly.", source_id="walk-action")
    walked_plan = ProductionDirector().create_plan(walked, profile())
    assert walked_plan.shots[0].intent is DirectorIntent.CHARACTER_ACTION
    assert "walk_cycle" in walked_plan.shots[0].action_cues

    opened = segment_narration("The explorer opened the heavy door.", source_id="non-walk-action")
    opened_plan = ProductionDirector().create_plan(opened, profile())
    assert opened_plan.shots[0].intent is not DirectorIntent.CHARACTER_ACTION



def test_director_extracts_exact_script_subject_for_visual_prompt():
    source = segment_narration(
        "Voyager 1 carried a message beyond the solar system.",
        source_id="voyager-subject",
    )
    shot = ProductionDirector().create_plan(source, profile()).shots[0]

    assert shot.visual_subject == "Voyager 1"
    assert "Primary visual subject (exact phrase from narration): Voyager 1." in shot.visual_prompt
    assert shot.to_dict()["visual_subject"] == "Voyager 1"


def test_director_prefers_specific_subject_phrase_and_does_not_invent_one():
    deep_ocean = segment_narration(
        "Strange creatures survive in the deep ocean.",
        source_id="deep-ocean-subject",
    )
    ocean_shot = ProductionDirector().create_plan(deep_ocean, profile()).shots[0]
    assert ocean_shot.visual_subject == "deep ocean"

    unknown = segment_narration(
        "An unfamiliar signal crossed the silent distance.",
        source_id="unknown-subject",
    )
    unknown_shot = ProductionDirector().create_plan(unknown, profile()).shots[0]
    assert unknown_shot.visual_subject is None
    assert "Primary visual subject" not in unknown_shot.visual_prompt


def test_director_carries_one_unambiguous_named_subject_into_opening_hook():
    source = segment_narration(
        "Imagine sending a machine into the darkness. "
        "Years later, Voyager 1 crossed the edge of interstellar space.",
        source_id="voyager-script-context",
        total_duration_ms=9000,
    )
    plan = ProductionDirector().create_plan(source, profile())

    assert len(plan.shots) >= 2
    assert plan.shots[0].visual_subject == "Voyager 1"
    assert "exact phrase from script context" in plan.shots[0].visual_prompt
    assert plan.shots[1].visual_subject == "Voyager 1"
    assert "exact phrase from narration" in plan.shots[1].visual_prompt


def test_director_does_not_propagate_when_script_has_multiple_named_subjects():
    source = segment_narration(
        "Imagine sending a machine into the darkness. "
        "Voyager 1 left Earth. Later, James Webb observed distant galaxies.",
        source_id="ambiguous-script-context",
        total_duration_ms=9000,
    )
    plan = ProductionDirector().create_plan(source, profile())

    assert plan.shots[0].visual_subject is None
    assert plan.shots[1].visual_subject == "Voyager 1"
    assert plan.shots[2].visual_subject == "James Webb"


@pytest.mark.parametrize("narration", [
    "Neptune and Triton are connected by gravity.",
    "The solar system consists of planets and a central star.",
    "The signal causes a change in the receiver.",
    "The two forces interact with each other.",
    "The process depends on energy and pressure.",
    "The two measurements are compared versus the baseline.",
])
def test_director_routes_explicit_relationship_language_to_diagram(narration):
    source = segment_narration(narration, source_id="diagram-relationship")
    shot = ProductionDirector().create_plan(source, profile()).shots[0]

    assert shot.intent is DirectorIntent.DIAGRAM
    assert shot.shot_type == "diagram"
    assert "highlight relationship" in shot.action_cues
    assert any(
        rationale.startswith("matched keyword: ")
        for rationale in shot.rationale
    )


@pytest.mark.parametrize("narration", [
    "The witness account describes a light above the ocean.",
    "The court filing contains a signed statement.",
    "The testimony appears in the official transcript.",
    "An archival record documents the discovery.",
    "The case file includes a letter and a photograph.",
    "The deposition records show what the witness stated.",
])
def test_director_routes_evidence_specific_language_to_evidence(narration):
    source = segment_narration(narration, source_id="evidence-language")
    shot = ProductionDirector().create_plan(source, profile()).shots[0]

    assert shot.intent is DirectorIntent.EVIDENCE
    assert shot.shot_type == "evidence"
    assert "document reveal" in shot.action_cues
    assert any(
        rationale.startswith("matched keyword: ")
        for rationale in shot.rationale
    )
