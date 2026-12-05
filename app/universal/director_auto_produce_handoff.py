"""Validated handoff from an approved DirectorPlan to the existing Film builder.

This adapter deliberately reuses the current Cinematic Skill renderer. It does
not acquire assets, call providers, or claim that a card is a semantic renderer
for every Director intent. Narration alignment remains the timing authority.
"""
from __future__ import annotations

import hashlib

from app.universal.cinematic_skill_builder import CinematicSkillShot, derive_scene_label
from app.universal.production_director import DirectorIntent, DirectorPlan
from app.universal.director_motion import build_director_shot_motion
from app.universal.storyboard import NarrationSource


class DirectorHandoffError(ValueError):
    """Raised when a Director plan cannot safely enter Auto Produce."""


# The handoff describes visual intent only. Actual media must be acquired by
# VXP-10.5 before the Film is built; unresolved shots are rejected by the
# Auto Produce workflow rather than silently becoming narration text cards.
_INTENT_KIND = {
    DirectorIntent.QUESTION_REVEAL: "motion",
    DirectorIntent.MAP: "map",
    DirectorIntent.DIAGRAM: "diagram",
    DirectorIntent.EVIDENCE: "evidence",
    DirectorIntent.TIMELINE: "timeline",
    DirectorIntent.CHARACTER_ACTION: "character_action",
    DirectorIntent.ENVIRONMENT: "image",
    DirectorIntent.ILLUSTRATIVE: "image",
}

# Map semantic Director intents to bounded camera motion presets. These are
# configuration keys consumed by the existing Cinematic Skill camera spline.
_INTENT_CAMERA_PRESET = {
    DirectorIntent.QUESTION_REVEAL: "reveal",
    DirectorIntent.MAP: "map_wide",
    DirectorIntent.DIAGRAM: "diagram_focus",
    DirectorIntent.EVIDENCE: "evidence_detail",
    DirectorIntent.TIMELINE: "timeline_wide",
    DirectorIntent.CHARACTER_ACTION: "action",
    DirectorIntent.ENVIRONMENT: "environment_wide",
    DirectorIntent.ILLUSTRATIVE: "standard",
}


def build_cinematic_skill_handoff(
    plan: DirectorPlan,
    *,
    script: str,
    profile_id: str,
    narration_doc,
    narration_source: NarrationSource,
    approved: bool,
    fps: int = 30,
) -> tuple[CinematicSkillShot, ...]:
    """Validate plan provenance/coverage and map its ordered shots to aligned lines.

    `source_unit_ids` must be the exact ordered IDs from the NarrationSource
    used to create the DirectorPlan. The current aligner emits one line for
    each non-empty script line; therefore a count/coverage mismatch fails
    closed instead of guessing how multiple source units map to a line.
    """
    if not isinstance(plan, DirectorPlan):
        raise DirectorHandoffError("director_plan must be a DirectorPlan")
    if approved is not True:
        raise DirectorHandoffError("Director plan requires explicit user approval")
    if not isinstance(script, str) or not script.strip():
        raise DirectorHandoffError("script must be non-empty")
    if not isinstance(profile_id, str) or not profile_id.strip():
        raise DirectorHandoffError("profile_id is required")
    fingerprint = hashlib.sha256(script.encode("utf-8")).hexdigest()
    if plan.source_fingerprint != fingerprint:
        raise DirectorHandoffError("Director plan is stale: script fingerprint does not match")
    if plan.profile_id != profile_id:
        raise DirectorHandoffError("Director plan profile does not match the active channel profile")
    if isinstance(fps, bool) or not isinstance(fps, int) or not 1 <= fps <= 60:
        raise DirectorHandoffError("fps must be an integer from 1 to 60")
    if not hasattr(narration_doc, "lines"):
        raise DirectorHandoffError("narration_doc must expose measured aligned lines")

    if not isinstance(narration_source, NarrationSource):
        raise DirectorHandoffError("narration_source must be the exact NarrationSource used by the Director")
    if narration_source.text != script or narration_source.source_fingerprint != fingerprint:
        raise DirectorHandoffError("NarrationSource text does not match the supplied script")
    unit_ids = tuple(unit.unit_id for unit in narration_source.units)
    if not unit_ids or len(set(unit_ids)) != len(unit_ids):
        raise DirectorHandoffError("NarrationSource must contain unique narration units")

    shots = tuple(plan.shots)
    if not shots:
        raise DirectorHandoffError("Director plan contains no shots")
    flattened = tuple(unit_id for shot in shots for unit_id in shot.narration_unit_ids)
    if flattened != unit_ids:
        raise DirectorHandoffError(
            "Director shot coverage must match every narration unit exactly once and in order"
        )
    scene_shot_ids = tuple(shot_id for scene in plan.scenes for shot_id in scene.shot_ids)
    shot_ids = tuple(shot.shot_id for shot in shots)
    if scene_shot_ids != shot_ids or len(set(shot_ids)) != len(shot_ids):
        raise DirectorHandoffError("Director scenes must reference every shot exactly once and in order")

    lines = tuple(narration_doc.lines.values())
    if len(lines) != len(unit_ids):
        raise DirectorHandoffError(
            "aligned narration line count does not match Director narration-unit count; "
            "no timing or scene mapping was guessed"
        )

    shot_by_unit = {
        unit_id: shot
        for shot in shots
        for unit_id in shot.narration_unit_ids
    }
    result = []
    for line, unit in zip(lines, narration_source.units):
        shot = shot_by_unit[unit.unit_id]
        exact_unit_text = narration_source.text_for_unit(unit).strip()
        if line.spoken_text != exact_unit_text:
            raise DirectorHandoffError(
                f"aligned narration line {line.line_id} does not exactly match source unit {unit.unit_id}"
            )
        try:
            kind = _INTENT_KIND[shot.intent]
        except (KeyError, TypeError):
            raise DirectorHandoffError(f"unsupported Director intent: {shot.intent!r}") from None
        # Preserve the exact spoken script in the visual card. The Director
        # prompt remains available in plan metadata for a future richer adapter.
        # CinematicSkillNarrationDoc normally provides measured line seconds.
        # Lightweight/legacy callers may only carry the exact source-unit interval;
        # use that interval as the explicit fallback rather than assuming attributes.
        line_start = getattr(line, "start_seconds", None)
        line_end = getattr(line, "end_seconds", None)
        if (
            isinstance(line_start, (int, float))
            and not isinstance(line_start, bool)
            and isinstance(line_end, (int, float))
            and not isinstance(line_end, bool)
            and line_end > line_start
        ):
            duration_seconds = line_end - line_start
        else:
            duration_seconds = (
                unit.timing.end_ms - unit.timing.start_ms
            ) / 1000.0
        if duration_seconds <= 0:
            raise DirectorHandoffError(
                f"narration unit {unit.unit_id} has no positive motion interval"
            )
        duration_frames = max(2, int(round(duration_seconds * fps)) + 1)
        scene_id = "director-" + hashlib.sha256(
            shot.shot_id.encode("utf-8")
        ).hexdigest()[:16]
        scene_motion = build_director_shot_motion(
            shot,
            scene_id=scene_id,
            duration_frames=duration_frames,
        )
        result.append(CinematicSkillShot(
            line_id=line.line_id,
            kind=kind,
            title=shot.shot_type.replace("_", " ").title(),
            body=(line.caption or line.spoken_text,),
            director_shot_id=shot.shot_id,
            camera_preset=_INTENT_CAMERA_PRESET[shot.intent],
            scene_motion=scene_motion,
            procedural_theme=shot.intent.value,
            visual_subject=shot.visual_subject,
            # Script-derived caption; the generic shot type is only a fallback
            # for blank or non-Latin lines (the fallback font has no such glyphs).
            subject=(
                shot.visual_subject
                or derive_scene_label(line.spoken_text)
                or shot.shot_type.replace("_", " ")
            ),
        ))
    return tuple(result)
