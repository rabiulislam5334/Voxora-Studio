# VXP-10.6 — Director shot motion in the rendered Film

## Status
IMPLEMENTATION IN PROGRESS — this slice connects the renderer-independent Director motion tracks from PR #157 to the existing Cinematic Skill Film camera spline. Windows/Ubuntu CI and target-PC visual acceptance remain pending.

## Plan mapping
- VXP-10.6: Production Director → real cinematic scene production.
- Master stage: R-7 script-to-video and audio-to-video; R-12 basic motion graphics.
- Reuses PR #113 Cinematic Skill Film builder/Skia renderer and PR #157 Director SceneMotion adapter.
- Reuses the existing narration alignment, visual acquisition, FFmpeg encoder, audio mux and validation path.

## Delivered in this slice
- Film camera integration now preserves every authored camera keyframe (including intermediate zoom/pan beats) instead of collapsing each SceneMotion track to only its start/end values. Each keyframe is evaluated through Voxora's motion contract and emitted as a real Film camera spline key.
- The approved Director handoff now builds a deterministic `SceneMotion` for each narration-backed shot using the actual output FPS.
- The validated motion is attached to the existing `CinematicSkillShot` contract with shot provenance.
- The Film builder evaluates the start/end camera tracks and converts normalized pan/zoom into Cinematic Skill world-space camera coordinates.
- Camera keys are inserted inside each measured narration interval; the end key is kept at least one output frame before the next shot boundary to avoid duplicate spline timestamps.
- Existing camera presets remain the fallback for non-Director/manual shots.
- The current Skia Film renderer consumes those camera keys, so this is an actual rendered camera move rather than metadata-only motion.

## Safety and scope boundaries
- No new renderer, provider, dependency, network request or paid API.
- Narration timestamps and supplied audio remain unchanged.
- The adapter only controls camera zoom and pan; it does not create assets, geometry, maps, routes, diagrams or character rigs.
- Director plans still require explicit approval and every visual still requires the existing verified acquisition path.
- Motion is bounded by the existing `SceneMotion` validation and deterministic presets.
- A CI pass does not establish visual-quality or performance acceptance on the user's Windows PC.

## Focused acceptance
- Intermediate camera keyframes survive the Director → Film handoff with their frame timing and evaluated zoom/pan values.
- Handoff attaches deterministic motion tracks to each Director shot and rejects invalid FPS.
- Film builder evaluates motion and emits distinct start/end camera keys with normalized pan translated to world-space offsets.
- Adjacent shot boundaries do not receive duplicate camera timestamps.
- Wrong shot provenance is rejected.
- Existing manual camera-preset behavior remains unchanged when no SceneMotion is supplied.
- Windows and Ubuntu CI must pass on the exact PR head.

## Remaining work
- Extend beyond camera-only motion: route supported element animation tracks to actual Film primitives (position/opacity/rotation/scale) where a safe semantic target mapping exists; keep unsupported targets explicit rather than pretending a still image is animated.
- Review a short real render on the target PC for direction, crop safety, and motion smoothness.
- Extend the same renderer handoff to profile-specific shot treatments only after visual acceptance; do not claim automatic artwork generation or full animation from this camera-motion increment.
