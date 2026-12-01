# VXP-06 — Director-driven cinematic camera presets (increment)

## Status
IN PROGRESS — implementation branch; CI and real-render acceptance pending.

## Scope
Connect the existing deterministic Production Director intent to the existing Cinematic Skill camera choreography. This is a narrow 2.5D camera-direction increment; it does not claim a general 2D/3D/4D motion engine.

## Implemented in this increment
- Add a finite, allowlisted camera-preset field to the existing `CinematicSkillShot` contract.
- Map the existing Director intents to conservative camera presets: reveal, map-wide, diagram-focus, evidence-detail, timeline-wide, action, environment-wide, and standard.
- Apply preset zoom, focus radius, and focus strength at the narration line's measured start time.
- Preserve the supplied narration timing, shot order, Director plan provenance, existing Film builder, and FFmpeg render/mux path.
- Reject unknown camera presets rather than accepting arbitrary renderer parameters.

## Deliberate boundaries
- No new renderer, dependency, model, provider, network call, or paid service.
- No changes to narration timestamps or audio.
- This is not yet 3D modeling, character animation, physics, 4D simulation, or Hybrid media production.
- Camera motion is evaluated by the existing Cinematic Skill camera spline between measured shot start keys; no target-PC performance or visual-quality claim is made.

## Validation
Focused tests cover intent-to-preset mapping, deterministic zoom/focus values, and rejection of unknown presets. Windows + Ubuntu CI remains the merge gate. A real Skia render and target-PC visual review remain separate acceptance gates.


## Layered 2.5D parallax foundation (PR #170 merged; CI VERIFIED)

- Adds `add_layered_parallax_tracks`, an adapter that augments an existing camera pan with per-element translations derived from explicit depth values.
- Depth is normalized from 0 (background) to 1 (foreground). Every visible composition layer must have exactly one depth value; at least two distinct depths are required.
- Reuses the existing `SceneComposition`, `SceneMotion`, and `MotionRasterRenderer` contracts. It does not introduce a second renderer or alter the supplied narration/audio timeline.
- Inputs must already be independently separated image layers (typically transparent PNGs). Automatic photo segmentation, alpha-mask creation, depth estimation, and subject recognition are explicitly out of scope for this foundation.
- This is a tested composition/motion adapter, not yet wired into the Auto Produce Film pipeline or desktop UI. CI and target-PC visual/performance acceptance remain pending.


## Film-builder parallax integration (PR #171 merged; CI VERIFIED)

- Adds a typed `CinematicSkillVisualLayer` input to the existing `CinematicSkillShot` contract.
- The existing Film builder stages each supplied layer as PNG with alpha preserved, orders layers deterministically, builds a shared `SceneComposition`, and applies the existing `add_layered_parallax_tracks` adapter to the Director's camera pan.
- Each Film `Print` layer receives only its own element motion tracks; the existing Film camera spline continues to supply the shared camera movement and narration timestamps remain unchanged.
- Layer geometry is normalized and bounded; IDs must be unique, depth values must include at least two distinct levels, source images must match their declared aspect/bounds, and the parallax adapter rejects missing camera pan or conflicting tracks.
- The Auto Produce integration accepts a complete typed layer group while preserving the Director shot's semantic kind and existing single-image behavior.

## Automatic VisualAssetCatalog layer-group discovery (active follow-up; CI pending)

- The existing resolver recognizes an explicit `metadata.visual_layer_group` object on asset records: `group_id`, `role` (background/midground/foreground), `depth`, `layer_order`, and normalized `bounds` (`x`, `y`, `width`, `height`).
- A group is eligible only when it contains exactly one background, at least one foreground, unique layer orders, at least two depths, background depth behind foreground, and every member is profile-eligible, provenance-eligible, content-hash verified and safely resolvable.
- Every member must be PNG. Non-background members must have an alpha-capable PNG IHDR. The group is selected as a unit; incomplete or invalid members are never used as a flattened still.
- The resolver ranks a complete group against the best eligible standalone still using existing deterministic subject/intent/style signals. It does not infer pixel content or invent missing layers.
- Auto Produce converts the discovered records into `CinematicSkillVisualLayer` values. The visual-source manifest records provenance/licensing for every layer and continues to omit local paths.
- No segmentation, depth estimation, alpha-mask generation, generation provider, new registry, dependency or network request is added. If no group qualifies, existing single-still and procedural fallbacks remain unchanged.
- Target-PC Skia render, visual quality and memory/performance acceptance remain separate from CI.
