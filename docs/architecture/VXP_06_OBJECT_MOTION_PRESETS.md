# VXP-06 — Reusable single-visual object-motion presets

## Status
IN PROGRESS — implementation branch; CI and target-PC visual acceptance pending.

## Purpose
Extend the existing renderer-neutral `SceneMotion` contract with reusable object animation for a resolved, single visual in the existing Cinematic Skill Auto Produce path. Camera choreography remains owned by `director_motion.py`; this increment does not duplicate camera presets or create a second renderer.

## Implemented in this increment
- A bounded preset catalogue: `gentle_reveal`, `focus_push`, `horizontal_drift`, `document_reveal`, and `gentle_float`.
- Deterministic intent mapping for the existing Director intents.
- Presets append element tracks for the stable single-visual target ID `visual`: normalized x/width, opacity and rotation.
- Existing camera tracks, shot provenance, frame duration and unknown motion metadata are preserved.
- Auto Produce applies the selected preset only after a single visual asset has been resolved and attached.
- Independently layered PNG groups retain their existing per-layer parallax motion and are not flattened or given conflicting single-visual tracks.
- Existing supplied narration timings, scene order, asset provenance, Cinematic Skill renderer and FFmpeg mux path remain unchanged.

## Boundaries
- These are restrained 2D object transforms over a single resolved visual, not generated footage, 3D object animation, physics or 4D simulation.
- Map/timeline/evidence objects are only animated when their resolver supplies a single visual asset. Procedural scenes continue to use their existing camera motion.
- The Film adapter's single visual uses its current 2500/3200 world-width convention. This is not a universal renderer geometry contract.
- Character walk-cycle overlays and layered 2.5D parallax remain separate existing systems.
- No new dependency, network call, paid provider, model, project schema migration or UI control is introduced.

## Validation
Unit tests cover intent selection, deterministic tracks, short-shot frame bounds, duplicate-target rejection, Auto Produce single-asset integration and layered-parallax isolation. Windows/Ubuntu CI and target-PC render review remain separate acceptance gates.
