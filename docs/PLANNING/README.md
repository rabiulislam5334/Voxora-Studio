# Voxora Studio — Master Product Plan & Delivery Registry

> Status: Active planning baseline (registry reconciled against `main` at `da15c8a` after PRs #186 and #189 on 2026-12-09; VXP-00.4 reconciliation PR; previous registry baseline `de82294`)
> Canonical location: docs/PLANNING/README.md
> Last reconciled: 2026-12-09 (previously 2026-12-08). Change control: [CHANGE_REQUESTS.md](./CHANGE_REQUESTS.md)

## 0. Non-negotiable product identity and outcome

Voxora is an **AI Video Generator / automated video production application — NOT a video editing application or NLE**. Its primary job is to transform a supplied narration voice track and its matching script into a complete, professional-standard video. The user should not have to manually edit a timeline, attach media scene by scene, or assemble transitions.

### Primary user inputs

1. **Script:** the complete text spoken in the video.
2. **Narration audio:** the user's already-generated voice track. This is the primary timing and synchronization source.
3. **Optional visual-direction package:** scene breakdowns, visual prompts, image/video prompts, camera/motion directions, visual references and style guidance. This may be authored by Claude or another assistant and supplied alongside the script/audio.
4. **Channel profile and output preferences:** visual language, aspect ratio, resolution, frame rate and other production defaults.

Voxora must also support a fallback path when the optional visual-direction package is absent: its own Script Intelligence and AI Production Director derive a scene/shot plan and visual prompts from the script and narration. Claude is a supported upstream planning assistant/workflow, not a mandatory runtime dependency.

The defining action is **Generate Video / Auto Produce**. The output is a complete synchronized video, not an editable project that expects the user to finish editing. Internal timelines, tracks and composition data are implementation details used by the generator and may support optional review/corrections, but they do not redefine Voxora as an editor.

### Target user workflow: supplied voice + script → finished video

    User supplies:
    Script + Narration Audio
    + optional Claude visual-direction package
    + Channel Profile / Output Preferences
                       |
                       v
          Input Validation & Script/Audio Match
      language / duration / text-audio consistency
                       |
                       v
            Narration Audio Analysis
       waveform / silence / sentence boundaries /
       word timestamps when available / pacing
                       |
                       v
         Visual-Direction Package Ingestion
       scene prompts / shot prompts / references /
          camera movement / style / constraints
                       |
              (if not supplied)
                       |
                       v
          Script Intelligence + AI Director
       derive scenes, shots and visual prompts
                       |
                       v
            Voice-led Scene & Shot Timing
       map every scene/shot to narration intervals
                       |
                       v
            Automatic Visual Production
       select / generate / compose images, clips,
           diagrams, maps and motion graphics
                       |
                       v
              Motion & Sound Direction
       camera motion / animation / transitions /
          optional SFX, ambience and BGM
                       |
                       v
            Automatic Video Composition
       narration-led visuals + captions + sound
                       |
                       v
                Render Orchestrator
       dependencies / cache / progress / cancel
                       |
                       v
          FFmpeg Final Assembly, Mix and Mux
                       |
                       v
             Automated Quality Validation
       voice sync / duration / visual coverage /
         missing media / black frames / audio
                       |
                       v
                 Finished Video.mp4

**The supplied narration audio is the timing master; the script is the semantic master.** Voxora does not need to generate a replacement voice when the user has supplied narration. It analyses the audio, aligns it with the script, detects pauses and sentence/phrase boundaries, and maps scenes/shots to the real spoken intervals. Use word timestamps when available; otherwise combine audio analysis, forced alignment where practical, and measured segment boundaries. Clearly label uncertain timing. If script and audio materially disagree, report the mismatch and ask for correction or offer a reviewable alignment proposal rather than silently producing an unrelated video.

### Automation requirements

- The primary path starts from user-supplied narration audio + matching script; TTS generation is optional, not a required first step.
- Auto Produce creates the complete video without requiring manual timeline editing or scene-by-scene media attachment.
- Accept an optional structured visual-direction package from Claude/another assistant (scene and shot breakdown, per-shot visual prompts, image/video prompts, camera/motion directions, style references and constraints). Validate and map it to the script/audio rather than blindly trusting it.
- When that package is absent, the internal Director generates equivalent scene/shot directions and prompts.
- The Director may use user assets, managed libraries, deterministic templates, procedural graphics and configured generation providers.
- If a suitable visual cannot be found or generated, use a deliberate profile-compatible fallback (map, diagram, typography, sketch, neutral illustration or clearly marked placeholder), never a silent missing-media gap.
- Factual visuals retain source/provenance and license notes. AI reconstructions must never be represented as genuine archival footage.
- Optional AI providers are adapters. No mandatory paid API, cloud account, subscription or hidden upload. Remote calls require explicit setup/consent and cost/network disclosure.
- Review checkpoints remain available, but review must not force the user to hand-build every scene.
- Manual production remains first-class. Automation must not overwrite explicit manual edits without a reviewable proposal.
- “Fully automatic” means end-to-end orchestration and assembly. It does not promise photorealistic generative video for every shot on the baseline PC.

## 1. Architecture and engineering principles

One local-first desktop application; one Universal Core; specialized production engines; capability-declared providers; one Render Orchestrator.

- **Universal Core:** project/session, scenes/shots, assets, profiles, timeline/timebase, audio contracts, cache, jobs, persistence, diagnostics and export.
- **AI Production Director:** interprets script/profile, creates a reviewable plan, routes shots to engines, coordinates asset/sound choices and collects results.
- **Specialized engines:** narration, planning, motion graphics, documentary, cartoon/character, hybrid media, sound design, colorization, etc.
- **Provider registries:** TTS/voice, visual generation, media acquisition and optional AI. Capabilities must be declared; unsupported controls must not be displayed as functional.
- **Motion adapters:** framework integrations; distinct from scene-segment engines and still composition renderers.
- **Render Orchestrator:** dependency graph, resource-aware scheduling, cache, cancellation, progress, temporary-file ownership, retries and validation.
- **FFmpeg:** remains the final encoding, audio mix/mux and media assembly backbone unless a separately approved decision changes it.

Principles: no duplicated shared infrastructure; deterministic and reproducible core behavior; local-first and low-memory operation; provider capability checks; backward-compatible .voxora files; preview/final-render parity; truthful completion reporting; every implementation phase maps to this plan and the Master Specification.

### Permanent visual capabilities (CR-0.4-01, D1 — APPROVED 2026-12-05)

**2D, 2.5D, 3D, 4D (time-based, i.e. time-evolving 3D) and Hybrid are permanent first-class architectural capabilities.** Individual rendering adapters may be unavailable or optional on specific hardware; that does not make the underlying capability optional. Channel profiles decide which visual production style each scene needs; no channel is forced into one dimension or one universal template. Mandatory for every dimension: (1) capability declarations; (2) Production Director routing; (3) explicit unsupported-capability diagnostics with a profile-compatible fallback — never silent substitution or fake success; (4) profile-aware scene selection. Hardware gates are unchanged: no promise of heavy 3D, 4D or local video diffusion on the baseline PC. This records the requirement only; implementation status per dimension is in [IMPLEMENTATION_TRACEABILITY_AUDIT.md](./IMPLEMENTATION_TRACEABILITY_AUDIT.md) §8 and no dimension is claimed complete.

## 2. Master Specification structure — inventory distinction

The recovered Rev 0.4 Master Specification defines:
- **19 Universal Core responsibilities**.
- **12 Specialized Engines**: Script Intelligence, Narration, Scene Planning, Director, Universal Motion Graphics, Audio/Sound Design, Cartoon/Character, Documentary Production, Colorization/Artwork, Hybrid Media, Import/Export, Optional AI Integration.
- **R-1 through R-11**, with **R-12 Basic Motion Graphics** and **R-13 Advanced Motion Graphics** added in Rev 0.3.
- Shared contracts SC-01 through SC-10 and technical spikes TS-01 through TS-11.

**Important discrepancy:** previous planning notes also refer to “29 Modular Systems”. Rev 0.4 explicitly says the 12-engine catalogue and the broader modular-system inventory are different decomposition levels. The exact original 29 names/definitions are not reproduced in the recovered Rev 0.4 text. Therefore:
- Do not call 19 + 12 = 29 (it is 31 entries across two categories).
- Do not rename the 12 engines as the 29 systems.
- Keep MS-01…MS-29 as **source transcription pending** until the exact original list is located.
- The VXP phases below organize recovered requirements; they do not invent canonical MS IDs.

### Master roadmap stage mapping (original R IDs preserved)

| Master stage | Original scope | Main VXP mapping |
|---|---|---|
| R-1 | Existing verified foundations / first usable video | VXP-01, VXP-02, VXP-09 baseline |
| R-2 | Core reliability and data integrity | VXP-01 |
| R-3 | Profiles, assets and Script Intelligence | VXP-02, VXP-03, VXP-04 |
| R-4 | Scene Planning and Director | VXP-05 |
| R-5 | Timeline and manual editing foundations | VXP-12 |
| R-6 | Audio and Sound Design Studio | VXP-07 |
| R-7 | Script-to-video and audio-to-video | VXP-09, VXP-10 |
| R-8 | Hybrid media and colorization | VXP-08, VXP-11 |
| R-9 | Cartoon, story and short-film engines | VXP-11 |
| R-10 | Documentary and prompt/code production engines | VXP-08, VXP-11 |
| R-11 | Advanced optional AI integrations and higher-end features | VXP-08.8, VXP-11.8, future provider work |
| R-12 | Basic Motion Graphics foundation | VXP-06, VXP-08 |
| R-13 | Advanced Motion Graphics | VXP-06, VXP-08, VXP-11 |

R-stage numbers are Master Specification IDs, not an instruction that every later stage must wait for every earlier stage. Follow the dependency column and the original Rev 0.4 workstream rules. The automatic first-video path must not wait for a complete manual NLE or advanced 3D.

## 3. Status vocabulary and delivery rules

| Status | Meaning |
|---|---|
| NOT STARTED | No implementation started |
| PLANNED | Scope and dependencies defined |
| IN PROGRESS | Active on a named branch/PR |
| IMPLEMENTED | Code exists; acceptance incomplete |
| CI VERIFIED | Exact latest PR head passed required CI |
| PC VERIFIED | Target Windows PC acceptance reported |
| DONE | Phase acceptance and evidence recorded |
| BLOCKED | Named decision/authorization/dependency prevents work |
| DEFERRED | Intentionally postponed with reason |

A merged PR does not mean the whole product capability is complete. Synthetic fixtures do not prove real model inference. A renderer benchmark does not equal renderer integration.

## 4. Small-phase roadmap — dependency-aware sequence

R-stage IDs remain those of the Master Specification. **VXP IDs** are proposed small implementation phases. They do not replace R-n or GitHub PR numbers.

### VXP-00 — Planning governance and source recovery

| Subphase | Deliverable | Current status |
|---|---|---|
| 00.1 | Recover Rev 0.3/0.4, R-1…R-13, SC/TS decisions | PARTIAL — Rev 0.4 recovered |
| 00.2 | Transcribe exact 29 Modular Systems | DEFERRED — product owner confirmed not required for active product delivery (2026-11-21) |
| 00.3 | Establish phase/PR/completion registry | IN PROGRESS — this document |
| 00.4 | Map merged PRs to requirements, tests and remaining gaps | PARTIAL — PRs #80–#185 mapped to merge commits and tests in §5.1a (#174–#183 added 2026-12-08; #185 added 2026-12-09 with its Ubuntu + Windows CI run recorded); T-01…T-73 and PC-1…PC-13 reconciled against Rev 0.4 in traceability §8 (close-out PR 2026-12-05). Not DONE: PRs #117, #122, #126, #132, #139, #143, #145, #152, #154, #155 UNVERIFIED; per-PR CI for most rows not independently verified; D3–D5 undecided |
| 00.5 | Freeze duplicate-work/change-control rules | PARTIAL — [CHANGE_REQUESTS.md](./CHANGE_REQUESTS.md) records Rev 0.4 provenance, CR-0.4-01 (D1) and CR-0.4-02 (D2) APPROVED, and CR-0.4-03…05 (D3–D5) PROPOSED only; §7 rules unchanged |

Historical inventory deferral: do not spend further work recovering the 29 Modular Systems list unless the product owner explicitly reopens it. This historical transcription is not a dependency for active VXP product delivery.

Exit: approved product requirements are traceable; no phase starts from an isolated chat idea.

### VXP-01 — Universal Core and project integrity (R-2a; SC-01/02/05/06/10)

01.1 Shared project/session ownership across workspaces.  
01.2 Canonical project/scene/shot/asset/character contracts and stable IDs.  
01.3 Schema migration, unknown-field preservation and backward compatibility.  
01.4 Asset references, path resolution, relinking and provenance.  
01.5 Job contract: progress, cancellation, retry and temporary-file cleanup.  
01.6 Cache identity and selective invalidation.  
01.7 Persistence/recovery audit and Windows-specific authorization gate.

**Already delivered in part:** project save/load, atomic writes, backups, conflict detection, revision/dirty tracking, cross-process save serialization, shared ProjectSession, schema and snapshot work on merged branches. Reuse these. Do not rebuild them.

**Blocked boundary:** Windows Lock Spike, Fix-A, autosave/session recovery remain separately gated where required by R10. Do not make blocked Windows-only work a dependency for unrelated engines.

### VXP-02 — Script Intelligence and narration foundation (R-3; Engines 1 & 2)

02.1 Script parser/markup contract.  
02.2 Deterministic Script Intelligence issue model and diagnostics.  
02.3 Mixed-language and pronunciation analysis for Bengali/English.  
02.4 Narration jobs: chunking, retry, cache, cancellation and per-scene audio.  
02.5 Actual narration timing extraction (audio duration and provider word timestamps).  
02.6 Script-assisted caption pipeline: supplied script is the text source; supplied narration is the timing master. Use forced alignment/word timestamps, sentence-aware segmentation, ASR discrepancy verification and uncertainty flags; export SRT/VTT and burned-in captions.
02.7 Multilingual caption correctness: Bengali Unicode/যুক্তাক্ষর, English and mixed-language text; Arabic/English parallel tracks where a profile requires them.
02.8 Caption layout/readability: profile-aware typography, line length, reading speed, safe margins, speaker labels/highlight modes and configurable caption-off export.
02.9 Caption QC: missing/duplicated words, overlap, timing drift, punctuation, clipping and font fallback.

**Existing foundation:** Edge TTS provider, voice discovery/preview, narration parsing, pause handling, chunking, narration generation and audio assembly. Do not rewrite these. First inventory exact gaps and preserve tested behavior. **Scheduling boundary:** keep the current Edge TTS implementation available, but defer advanced Bengali TTS quality work (Bangladesh-accented male voice tuning, Bengali text normalization, pronunciation dictionary, narration presets, long-form voice quality controls and dedicated Bengali audio QC) to the final VXP-14 stage. Do not pull this work forward into VXP-02 or make it a dependency of automatic video generation.

### VXP-03 — Channel profiles and creative rules (R-3; SC-08)

03.1 Versioned profile registry.  
03.2 Profile precedence: built-in → user → project override.  
03.3 Capability preferences and fallback policy.  
03.4 Per-profile narration, visual, motion, audio and export defaults.  
03.5 Profile editor, validation, import/export and compatibility tests.  
03.6 Profile catalogue and creative rules for all 14 planned channels (CP-01–CP-14); detailed definitions live in [Channel & Visual Production Profiles](./CHANNEL_VISUAL_PRODUCTION_PROFILES.md).

Profiles are data, not hard-coded branches in the Universal Core. A profile cannot require a paid provider. The 14 profiles cover Quasivanta, Veltracis, Sizzjin, Drowsehaven, Rihvaya, Niq Exposed, Deep Ocean Creatures, Crime Documentary, Educational Explainer, Inventions & Discoveries, Cartoon & Animated Stories, Biography & Famous Personalities, Animals & Wildlife, and Science & Discovery. Current and future channels share the same Universal Core and production engines.

### VXP-04 — Asset library and provenance (R-3; SC-02)

04.1 Unified media asset registry and capability metadata.  
04.2 Import, probe, validation, hashing and duplicate detection.  
04.3 Missing-media detection and safe relinking.  
04.4 License/source/provenance metadata and attribution.  
04.5 Search, tags, favorites, preview and reusable collections.  
04.6 Scene/shot asset binding and continuity diagnostics.

**Already delivered in part:** Visual Asset/Character library, scene asset preview/binding, managed import, generated-image provenance checks and explicit binding/apply workflows. Extend these; do not create a second asset registry.

### VXP-05 — Scene planning, shot planning and deterministic Director (R-4; Engines 3 & 4)

05.1 Script-to-scene segmentation and intro/body/outro roles.  
05.2 Scene purpose, narrative beat and duration proposal.  
05.3 Scene-to-shot breakdown (wide/medium/detail/diagram/map/etc.).  
05.4 Narration-aware timing using actual audio boundaries.  
05.5 Deterministic profile-based Director defaults.  
05.6 Continuity rules for characters, locations, visual motifs and repeated facts.  
05.7 Proposal review, accept/reject/edit and selective regeneration.

Preserve recovered rules: first scene role is intro; last scene is outro only with at least 3 scenes; otherwise all roles are body; known narration duration overrides estimates; Director fills only unset fields; user values are preserved. Unrecovered formulas stay unresolved—not invented.

### VXP-06 — Motion framework decision and animation adapter (R-12; TS-02)

| Subphase | Deliverable | Status |
|---|---|---|
| 06.1 | Motion Canvas / HyperFrames / Remotion comparative benchmark | DONE — user evaluation, 14–15 Nov 2026 |
| 06.2 | Formal matrix: quality, speed, memory, Bengali typography, portability, license, determinism | IN PROGRESS — original workspace recovered; Motion Canvas (112-entry) and Remotion (407-entry) lockfiles inventoried; HyperFrames 0.9.46 source release workflow and 18 exact Fontsource build-package pins recorded; exact tarball SHA-512/SHA-1 and 774-file archive verified; raw npm publish + SLSA attestations subject-digest-matched; 15 embedded font families lack matching notices, package Apache licence text absent, native LGPL/browser/FFmpeg/offline and target-PC gates remain open |
| 06.3 | Select primary adapter and document limitations | BLOCKED — HyperFrames registry integrity and raw attestation subject/source identity are matched, but published font/package licence notices, native LGPL review, browser/FFmpeg redistribution, telemetry/update opt-out, offline/local-only operation and target-PC validation remain unresolved; candidate binary/browser closure, local-only verification and Remotion product-redistribution eligibility remain unresolved |
| 06.4 | Renderer-neutral motion scene/animation contract | IMPLEMENTED — existing versioned `SceneMotion`/`MotionTrack`/`MotionKeyframe`/`EvaluatedMotionFrame` contracts, deterministic integer-frame evaluation, allowlisted element/camera properties, serialization and unknown-field preservation are present (`app/universal/motion.py`; original domain-contract delivery PR #87). This reconciles the stale PLANNED label; it does not imply a selected framework adapter or 3D/4D runtime |
| 06.5 | Implement selected adapter in isolation | BLOCKED by 06.3 |
| 06.6 | Preview/render parity and deterministic tests | BLOCKED by 06.5 |
| 06.7 | FFmpeg handoff, cache, cancellation and resource limits | BLOCKED by 06.5 |
| 06.8 | Audit and adapt [Cinematic Skill](https://github.com/Moh4696/cinematic-skill): beat tables, word-cued visuals, camera choreography, Skia drawing, maps/cards/archive layouts, sound cues, captions and render review | UPSTREAM ENGINE + VOXORA ADAPTER + DETERMINISTIC NARRATION-TO-FILM BUILDER ADDED — real Skia render and target-PC verification pending |
| 06.9 | Advanced animation grammar: keyframes, easing, camera rigs, parallax/depth layers, masks, particles, shape/text animation, 2D character/Stickman rigs, transitions and reusable motion presets | IN PROGRESS — PR #177/#178 merged: bounded Stickman and articulated satellite 2D fallbacks; PR #179 forwards renderer-neutral camera rotation to the Cinematic Skill Film camera; PR #180 adds deterministic cubic-Bezier easing. Current increment adds reusable, intent-selected object-motion presets for resolved single visuals in Auto Produce, while preserving existing camera choreography and layered parallax. See [VXP-06 Object Motion Presets](../architecture/VXP_06_OBJECT_MOTION_PRESETS.md). These remain incremental 2D motion capabilities, not a complete animation system, full cartoon engine or 3D/4D simulation |
| 06.10 | Render-quality tiers and benchmark: draft/proxy/final, resolution/FPS, anti-aliasing, typography, frame pacing, memory ceiling, deterministic output and preview/final parity | PLANNED |
| 06.11 | Cinematic Skill adapter/prototype using Voxora's existing project, script and supplied-audio contracts; no duplicate project, audio or render pipeline | IN PROGRESS — upstream Film-to-MP4 adapter, original narration mux, exact Unicode timing bridge, deterministic line-to-Film builder and optional Stable-ts local script/audio word-aligner added with constrained two-pass word-timing refinement; real model accuracy, semantic AI shot planning and target-PC render remain open |

**TS-02 completed evidence (user workload, not universal benchmark):**
- Motion Canvas: 29-second animation rendered in 39 seconds; visual quality judged weak.
- HyperFrames CLI 0.9.46: 93 seconds; visual result judged good; 3D elements added successfully.
- Remotion 4.0.543: 1920×1080, 30 FPS, 870 frames; 175,486 ms frame capture, 708 ms stitching; 7.2 MB H.264 MP4 without audio; software rendering; initial Chrome Headless Shell timeout, retry succeeded.
- Hardware: Windows, i5-8250U, 8 GB RAM, NVIDIA 940MX 4 GB; memory pressure is material.
- Isolated workspace: D:\Voxora-TS02-Benchmark. Voxora source/dependencies were not changed.
- **No winner declared.** Do not rerun the same benchmark. Fill only missing decision-matrix evidence. FFmpeg remains final encoding/mux.

### VXP-07 — ElevenLabs-inspired Sound & Voice System (R-6; Engine 6)

This is a major product pillar, not a cosmetic audio panel.

07.1 Provider capability model and searchable voice catalog.  
07.2 Voice preview, favorites and reusable voice profiles.  
07.3 Expressive controls (emotion/style/intensity/stability/pace/emphasis) only where genuinely supported.  
07.4 Pronunciation dictionary and per-project/profile overrides.  
07.5 Character voice assignment and multi-voice narration.  
07.6 SFX/BGM/ambience/non-verbal vocal library with tags, audition and licensing.  
07.7 Multitrack audio model and mixer; narration, dialogue/vocals, SFX, BGM and ambience remain separate.  
07.8 Smart Audio Director for scene/action cue proposals.  
07.9 Ducking, fades, gain/pan and automation; ducking opt-in.  
07.10 Loudness, clipping, silence and synchronization QC.  
07.11 Mixdown/mastering presets and final mux.  
07.12 Offline/local voice and non-verbal vocal feasibility benchmark.

Edge TTS does not currently provide expressive style/emotion controls through the existing adapter. Never fake unsupported ElevenLabs-like controls. Evaluate free/local and optional remote providers as separate adapters with cost/privacy disclosure.

### VXP-08 — Visual production and composition (R-8/R-12; Engines 5, 9, 10)

08.1 Unified shot visual brief and engine capability matching.  
08.2 Still/layer composition contract and persistence.  
08.3 Raster still renderer (PNG) and preview validation.  
08.4 Motion composition and animation through the selected adapter.  
08.5 Maps, charts, timelines, diagrams and data-driven graphics.  
08.6 Sketch/whiteboard/hand-drawn illustration, 2D cartoon, 2.5D parallax and layered camera movement.  
08.7 First-class character and Stickman animation: reusable character identity, rigs/poses/expressions/actions, multi-character interaction, continuity and narration/dialogue synchronization.  
08.8 Optional local image/video generation providers.  
08.9 Visual continuity, provenance, licensing, source attribution and factual/illustrative/reconstruction labels.  
08.10 Profile-aware style selection across documentary photography, animation, maps, sketch, infographic, scientific/3D visualization and procedural graphics.
08.11 Advanced 2D animation: keyframed transforms, easing curves, camera choreography, layered parallax, depth staging, masks, shape morphs, kinetic typography, animated maps, diagrams, particles and compositing.
08.12 Character animation: reusable 2D rigs, pose libraries, expression/action systems, multi-character blocking, lip-sync where supported and narration-beat synchronization.
08.13 Cinematic code-rendering toolkit: evaluate/adapt Skia-based drawing, designed-world/evidence-board layouts, continuous camera journeys, word-timed highlights, stamps, routes, counters and spotlight cues from Cinematic Skill.
08.14 Render finishing: anti-aliasing, motion blur where affordable, colour/look pipeline, typography/font fallback, frame pacing, caption-safe composition, sound cue alignment and final-frame validation.
08.15 Animation/render quality tiers: low-memory preview, draft and final profiles with deterministic settings and capability-aware graceful degradation.

**Already delivered in part:** composition domain/editor, CPU raster PNG renderer, motion/camera contracts and frame rendering, motion-to-MP4 bridge, transitions, generated-image provider and binding. PNG still composition is not animated video; motion-framework selection remains separate.

### VXP-09 — Render Orchestrator and production graph (R-1/R-5/R-7)

09.1 Canonical render graph for narration, visuals, motion, sound and captions.  
09.2 Resource-aware sequential scheduler with bounded memory/concurrency.  
09.3 Per-stage progress, cancellation and safe temporary-file ownership.  
09.4 Dependency-aware cache and selective invalidation.  
09.5 Frame/video adapters and FFmpeg encoding/mux.  
09.6 Resume/retry policy for failed jobs.  
09.7 Automated output validation and actionable diagnostics.  
09.8 Export profiles and reproducibility manifest.
09.9 Render quality controls: output resolution, FPS, codec/bitrate, pixel format, scaling/anti-aliasing, audio loudness and caption burn-in; expose only validated capabilities.
09.10 Frame-level QC and visual review artifacts: contact sheets/keyframes, blank/black/frozen-frame checks, dropped/duplicate frames, text clipping, caption safe area and scene transition integrity.
09.11 Memory-aware render scheduling: bounded concurrency, sequential fallback on the target PC, per-stage resource estimates, resumable frame batches and safe cleanup; parallel render only when measured headroom allows.

Do not introduce parallel rendering or silent engine fallback without a separate measured design. Extend the existing sequential Universal Produce pipeline.

**Initial sequential graph implementation (active branch `feat/vxp09-render-orchestrator-auto-produce`):** a shared dependency-aware `RenderGraph` and `SequentialRenderOrchestrator` are being introduced, and the supplied-narration Auto Produce service is being split into validation, narration/visual preparation, render/mux and result stages. The first slice is intentionally sequential and forwards the existing cancellation token with monotonic progress. It does not yet claim cache/retry, resource estimation, resume, frame-level QC, or orchestration of every other production workflow.

### VXP-10 — AI Production Director and Auto Produce (R-7; orchestration layer)

**10.2 implementation update (PR #127 merged; importer CI VERIFIED):** A local JSON interchange foundation uses the existing DirectorPlan schema. Packages are bound to the active normalized spoken-script fingerprint, narration source and channel profile; imported plans require explicit review. The Auto Produce UI integration is now in progress: optional JSON selection, active-input validation, plan preview and explicit approval. This does not add a Claude-specific generator or remote provider.


This is the main automation milestone. It integrates existing engines; it must not duplicate them.

10.1 Production-plan schema: scenes, shots, narration audio ranges, visual prompts, motion directions, audio cues and engine choice.  
10.2 Import and validate external visual-direction packages (Claude-generated or compatible structured input).  
10.3 Script/audio alignment and narration-led scene/shot timing.  
10.4 Internal Script Intelligence fallback: derive scene/shot plan and prompts when no external package is supplied.  
10.5 Automatic visual selection/acquisition/generation per shot from approved prompts.  
10.6 Automatic motion/animation/graphics direction per shot.  
10.7 Automatic SFX/BGM/ambience cue placement and mix intent, respecting the supplied narration track.  
10.8 Build the internal composition/timeline automatically; no manual per-shot assembly required.  
10.9 One-action Generate Video: validate inputs → align voice/script → plan → visuals → motion → sound → render → QC.  
10.10 Optional review and selective regeneration of a scene/shot; never make editing a prerequisite.  
10.11 Failure recovery and deterministic rerun from cached successful stages.
10.12 Automatic cinematic direction: convert narration beats into camera paths, visual focal points, timed highlights, map/document/card reveals, kinetic typography and sound/caption cues.
10.13 Select the best compatible animation/render adapter per shot (2D, Stickman, map, infographic, 2.5D, code-drawn cinematic scene or optional 3D); keep one unified production graph.
10.14 Auto-select render quality tier from output request and measured hardware budget; render proxy for review if useful, then final MP4 without user timeline assembly.
10.15 Integrate caption alignment, caption styling, SRT/VTT sidecars and burned-in caption QC into the same Auto Produce job.

**10.6 implementation update (PR #158 and PR #160 merged; CI VERIFIED, PC visual review NOT STARTED):** Director camera motion is applied to the existing Cinematic Skill Film spline with intermediate keyframes preserved. PR #160 adds a narrow Film adapter for the single primary still visual in a shot: stable element target ID `visual`, normalized top-left x/y placement, uniform width scaling, rotation and opacity. Unsupported element targets/properties fail explicitly rather than being silently ignored. Evidence-frame overlays share the animated visual transform. This does not implement multi-layer composition, independent height/anchor transforms, parallax, particles, character rigs or profile-specific motion grammar.

**10.3 implementation update (PR #114 merged):** `app/universal/cinematic_skill_auto_produce.py` orchestrates supplied script + supplied audio → FFprobe duration validation → optional local Stable-ts alignment → Cinematic Skill Film → H.264 render → supplied-audio AAC mux. The initial implementation used deterministic timed cards; the active procedural-fallback follow-up replaces the default card output with narration-timed abstract motion scenes and adds a no-verified-still fallback for approved Director shots. This remains a vertical-slice renderer, not a semantic generative-video engine. See [VXP-10.3 implementation notes](../architecture/VXP_10_3_SUPPLIED_SCRIPT_NARRATION_AUTO_PRODUCE.md).

**Visual-QC failure diagnostics (active PR candidate):** A sustained blank/washed-out-frame rejection now preserves a compact local diagnostic bundle (silent video stream, sampled JPEG frames and a JSON timestamp report) under the project diagnostics directory before temporary workspace cleanup. The failed MP4 is still not published, narration audio is not retained in the bundle, and the QC threshold is unchanged.

**10.4 implementation update (PR #115 merged):** The first deterministic Production Director core is implemented in app/universal/production_director.py. It consumes exact narration units plus the selected ChannelProfile and emits stable, reviewable scene/shot proposals with timing provenance, conservative visual-intent classification, profile style/constraints, bounded scene grouping and the recovered intro/body/outro rule. This is a local, dependency-free planning foundation—not an LLM or a claim of human-level semantic understanding. It does not acquire/generate assets or render. See [VXP-10.4 implementation notes](../architecture/VXP_10_4_PRODUCTION_DIRECTOR_CORE.md).

**Director diagram-intent refinement (PR #201 merged as `e3301c6`; CI VERIFIED on Ubuntu + Windows):** deterministic classification recognizes explicit narrated relationship/structure phrases (for example, compared, versus, connected, consists of, causes, depends on and interaction verb forms) as diagram intent. This routes those shots through the existing Cinematic Skill `ScriptScene` diagram layouts when the line contains extractable script-grounded content; it does not infer missing relationships or guarantee a diagram when the narration supplies no safe structure.

**Director evidence-language refinement (active implementation branch):** deterministic classification is being extended with explicit evidence-source phrases such as witness account, court filing, official/archival record, testimony, transcript, deposition and affidavit. This only routes narration to the existing evidence visual path; it does not verify the source, authenticate a document or establish that a narrated claim is true.

**Director → Auto Produce handoff (PR #118 merged; supporting integration, no new VXP subphase ID):** The adapter validates an explicitly approved DirectorPlan against the exact script fingerprint, active profile, ordered narration-unit coverage and aligned-line count, then maps supported intents to existing Film shot contracts with profile-safe camera and visual-theme metadata. Verified stills use the native Film Print path; the procedural-fallback follow-up supplies abstract motion scenes when no verified still is available. Unsupported visual complexity is not represented as a completed map, animation rig, evidence asset or 3D scene.

**10.5 implementation update (PR #119 merged; CI VERIFIED, PC verification NOT STARTED):** `app/universal/director_visual_acquisition.py` resolves each explicitly approved Director shot against the existing Visual Asset Library, verifies content/provenance/profile eligibility, deterministically ranks local matches, and can request one still image from an explicitly injected/selected VisualGenerationRuntime provider when no local match exists. Network/API-key consent remains explicit and off by default. Unresolved shots return diagnostics rather than fake assets.

**Director visual variety refinement (2026-12-07; proposed PR):** the existing per-shot resolver now excludes already-selected local asset IDs, explicit layer groups and repeated source URIs while resolving later shots in the same plan. Opt-in Commons acquisition skips file pages already selected earlier in that plan. If no distinct verified visual can be acquired or generated, the resolver may reuse a verified local visual and records that reason in the shot diagnostic; it does not silently invent a replacement. This is a bounded VXP-05 continuity / VXP-10.5 acquisition refinement, not a new renderer or a guarantee that every shot has unique media.



**Automatic Commons video-footage acquisition (PR #186 merged as `1b2fcd8`; CI VERIFIED on Ubuntu + Windows; target-PC verification NOT STARTED):** The existing Wikimedia Commons acquirer is extended to search video file metadata, accept only bounded `.webm`, `.ogv`, `.mp4`, `.mov` or `.mkv` video containers with Public Domain, CC0, CC BY or CC BY-SA licence metadata, preserve creator/credit/licence/file-page provenance, stream downloads to disk (never buffer full video bytes in RAM), verify the downloaded bytes against the API-reported SHA-1, and validate the exact clip with FFprobe + FFmpeg before importing it into the existing content-addressed VisualAssetLibrary. When the user explicitly enables Commons acquisition, Auto Produce supplies measured shot spans; the Director tries a subject-matched real clip before still-image fallback, rejects generated/too-short/unlicensed/unsupported footage, and the existing FFmpeg shot compositor preserves the supplied narration as timing master. Full script and narration audio are not uploaded. This is one free, keyless source adapter—not a claim of broad stock-web coverage, semantic/factual verification, or PC acceptance. Pexels is not a current dependency: its official API page currently reports that new API-key issuance is paused. Target-PC verification remains NOT STARTED.

**Script-subject context continuity (PR #189 merged as `da15c8a`; CI VERIFIED on Ubuntu + Windows, workflow run `48355647671`):** The Production Director now carries one unambiguous script-wide named subject into narration shots that omit the subject locally. This improves the specificity of visual prompts for single-subject scripts; multi-subject scripts remain conservative. It does not verify retrieved media or guarantee footage availability.

**Output-resolution-aware asset ranking (PR #190 merged as `10ac97a`; CI VERIFIED on Ubuntu + Windows, workflow run `48359613614`):** The per-shot resolver adds a bounded source-pixel suitability score using stored media dimensions, requested output dimensions and aspect-ratio crop retention. It prefers sharper eligible local images/video when semantic relevance is otherwise equal; exact subject relevance remains stronger. This does not sharpen assets, assess blur/compression or guarantee that a suitable high-resolution source exists.

**Partial real-footage coverage (implementation branch `feat/vxp10-partial-footage-coverage`; CI PENDING):** Existing local or explicitly acquired licensed video clips can cover the opening portion of a longer Director shot when at least 2 seconds are available (or the full shot when shorter). FFmpeg's existing `eof_action=pass` returns to the Film fallback when the clip ends; no looping, slowing or frozen-frame extension is used. The visual-source manifest adds per-shot duration, footage coverage ratio, visual kind/status and fallback diagnostics, including unresolved shots. Supplied narration remains the timing master; Commons network access remains disabled unless the user explicitly opts in. Target-PC visual acceptance remains NOT STARTED.

**Director still-image → Film bridge (PR #123 merged; service-level integration):** `CinematicSkillAutoProduceWorkflow` accepts the active `ChannelProfile` and existing `VisualAssetLibrary`, calls the per-shot resolver after explicit plan approval, and passes selected/generated stills to the Cinematic Skill Film builder. The active procedural-fallback follow-up keeps verified stills as the preferred visual and routes unresolved shots to clearly labelled abstract motion graphics rather than fabricated documentary evidence. No Project scene binding is persisted. See [VXP-10.5 shot visual acquisition notes](../architecture/VXP_10_5_SHOT_VISUAL_ACQUISITION.md).

**Procedural visual fallback (PR #161 merged; PC visual review NOT STARTED):** The default no-plan Film path builds narration-timed procedural scenes instead of text cards. Approved Director shots keep verified local/generated stills when available; unresolved stills route to a Skia animated abstract visual using the Director intent theme. The fallback is visibly labelled ILLUSTRATIVE and must not be mistaken for a real map, archival image, factual diagram or documentary reconstruction. The Film camera follows narration timing and the original supplied narration remains the mux source. Character-action overlays remain separately validated. This is not full character animation, multi-layer parallax, generated video, or a replacement for verified factual media.

**Script-grounded visual subjects (PR #163 merged; CI VERIFIED):** The Director extracts a conservative exact subject phrase from narration (for example, Voyager 1 or deep ocean) and preserves it in the shot prompt/serialized plan. It is a deterministic hint, not semantic verification or proof that a visual is factually correct.

**Exact-subject asset ranking (PR #164 merged; CI VERIFIED):** The existing local visual resolver gives a strong deterministic preference to verified assets whose declared tags or subject metadata contain the exact Director subject phrase, above generic keyword overlap. The phrase is also forwarded as generation-request metadata. This is metadata matching only; it does not inspect image pixels or verify documentary claims. Target-PC visual acceptance remains NOT STARTED.

**Scene coverage and washed-out-frame QC (PR #162 merged into main as `68056d0`; PC visual review NOT STARTED):** The regression render `test3.mp4` contained 12.0 s (27%) of blank washed-out board frames in 9 runs (longest 2.0 s) that passed the existing black/freeze QC. Root causes, reproduced with the real Skia engine: (1) Film items covered only each line's own start–end window, so narration pauses and lead-in silence exposed the light board while the camera drifted toward the next scene; (2) the no-plan path keyed the camera only at line starts, so it glided off the scene for the whole line (49% of sampled instants washed out under the default `studio` look); (3) procedural backdrops did not cover zoom ≤ 0.92 plus pan; (4) the on-frame label was the generic Director `shot_type` and only three motif families existed. Fixes: scenes and camera now hold from their own start until the next line starts (and from t=0 for the first scene); scenes sit 6000 world units apart with enlarged 5400-wide backdrops; six procedural motifs (orbit, route, network, bars, rings, wave) and three accent palettes are chosen deterministically from the Director intent plus script keywords and never repeat the previous scene's motif; the on-screen label is an excerpt of the spoken line (omitted for non-Latin text because the fallback font lacks those glyphs). `app/audio/visual_qc.py` now also detects sustained washed-out frames in the same FFmpeg pass (`signalstats` at 5 fps; 10th-percentile luma ≥ 100 and mean saturation ≤ 3, longer than 0.75 s), and the existing Supplied-Narration mux gate rejects such output on the temporary file before the final `os.replace`, so no invalid or partial MP4 is published and existing files are never overwritten. Thresholds were calibrated against `test3.mp4` (all 9 runs detected; no content frame above YLOW 98) and checked against dark, mid-grey, saturated-bright, black and high-contrast clips. Motif choice is cosmetic variety inside the Director's intent, not semantic understanding; the abstract motifs carry no factual data. Not addressed: scene transitions remain hard cuts, motifs are still generic abstract graphics rather than script-specific illustrations, the engine's 2.2 s global fade-out could exceed the 0.75 s black gate depending on the final scene (a real 720p render was rejected for this after #162; resolved by the edge-fade rule recorded under "Script-content scenes" below), and a plain light slide with no dark content would also be flagged (Film output is not expected to contain one). The real-engine regression tests require the optional skia-python/numpy runtime and are skipped in CI. See [VXP-10.3 notes](../architecture/VXP_10_3_SUPPLIED_SCRIPT_NARRATION_AUTO_PRODUCE.md).

**Script-content scenes (VXP-10.13 first slice; merged as PR #173, commit `1911f94`, 2026-12-05; CI not independently verified in the 2026-12-05 reconciliation; PC verification NOT STARTED):** For shots with no verified still, the Film previously drew one of six generic abstract motifs that carried none of the script's content; the Director intent only chose which abstract motif. `app/universal/script_scene_content.py` now extracts each line's own years, quantities, same-unit comparisons, ordinal steps and named terms (deterministic, local, dependency-free, Latin-script English only) and `engine.ScriptScene` draws them as a timeline, stats, proportional bar comparison, concept diagram, journey chain or step flow on the existing backdrop. Every label and value is copied from the line; bar heights are proportional to the extracted values only; comparisons are refused for different units or scale ratios above 25; concept diagrams are only built for diagram/evidence shots and journey chains only for map shots, so atmospheric shots stay atmospheric. Items appear on the measured start of the exact spoken word when Stable-ts word alignment exists; without it they use an explicit even schedule (no interpolated word times). Verified stills and layer groups still win; lines with no extractable structure keep the abstract fallback. The black-frame gate now ignores only the Film's own fade-in (black touching the start, up to 1.2 s) and fade-out (touching the end, up to 2.5 s); interior black, longer edge black, a fully black video, or an unparsed black interval are still rejected. Evidence: unit, builder-routing, real-engine and QC tests (mutation-checked) and one real end-to-end 720p render recorded in the VXP-10.3 architecture note. Not done: 2.5D/3D/4D/Hybrid are not part of this slice (unchanged, not removed); concept and journey layouts are mention-order schematics, not maps (no geodata); extraction is lexical, not semantic; non-Latin scripts and lines without structure still get abstract graphics (including a generic planet for lines such as "Neptune is the farthest planet"); transitions remain hard cuts; no target-PC benchmark. See [VXP-10.3 notes](../architecture/VXP_10_3_SUPPLIED_SCRIPT_NARRATION_AUTO_PRODUCE.md).

**Supplied-narration Auto Produce UI (PR #124 merged; CI VERIFIED, local regression suite passed):** a dedicated Auto Produce workspace now exists alongside the legacy TTS-first Produce workflow. It reads the current project script and applied profile snapshot, accepts a user-supplied narration file, derives a deterministic Director plan for explicit approval, resolves eligible local library images by default, and invokes the supplied-audio workflow through the existing AsyncBridge/cancellation path. Output is rendered to a staging MP4 and replaces an existing target only after successful completion. This UI-to-service bridge does not by itself satisfy full VXP-10 acceptance. Stable-ts alignment and Cinematic Skill remain optional local runtime dependencies; captions, sound design, full visual QC (black, freeze and washed-out frame detection exist; provenance, missing-media and semantic coverage QC do not), stock acquisition, full 2D/2.5D/3D/4D/Hybrid production and target-PC end-to-end acceptance remain open.

**Generate Video acceptance:** with a matching script + supplied narration audio + profile, and optionally a Claude visual-direction package, one user action produces a playable final MP4. The narration track is preserved as the primary voice track; visuals, scene changes, motion, captions and optional sound design align to its actual timing. Without an external prompt package, Voxora creates the scene/shot prompts itself. No manual timeline editing or per-scene asset attachment is required. Missing providers/assets yield explicit profile-compatible fallback or actionable errors, never fake success.

**Auto Produce caption sidecars (VXP-02.6 / 02.9 / 10.15 first slice; implementation branch `feat/vxp10-auto-produce-caption-sidecars`; PR CI pending; PC verification NOT STARTED; burn-in NOT IMPLEMENTED):** `app/universal/auto_produce_captions.py` builds SRT and WebVTT sidecars plus a `*.captions.json` report from the existing alignment output, opt-in per run (`captions=True`; default off, so a caption-off run is unchanged and writes no extra file). The supplied **script text** is the only caption text (cue text is rebuilt from the script's own tokens, never from recognised words, and is not Unicode-normalised); the supplied **narration is the timing master** (cue boundaries are measured word-cue boundaries from the Stable-ts stage; no word position is interpolated). A line without word-level cues becomes one line-level cue flagged `line_level_timing`; measured words shorter than 30 ms flag a cue `instant_word_timing`. Segmentation is sentence-first with line/duration/width limits and merging of sub-0.6 s fragments. QC re-parses the *serialized* SRT/VTT and reports missing, duplicated and extra words, SRT/VTT mismatch, overlap, non-monotonic or out-of-audio cues, timing drift beyond 1 ms, invalid characters, and clipping-risk (line width/count), reading-speed and cue-length warnings. The report records the timing master, aligner class and model size, audio and script SHA-256, per-cue timing provenance and QC results, and states no accuracy claim. Sidecars are published atomically after the MP4, never overwrite an existing file (the run is refused before any work) and are removed if the UI cannot commit the final MP4. No project schema is touched (CR-0.4-05 remains a proposal; the report carries its own `format_version`). The UI adds an unchecked "Write caption files" option; sidecars are named after the final video, not the staging file. `probe_burn_in_support` reports whether FFmpeg lists the `subtitles` filter and a Bengali-capable font is installed, and always records `enabled: false` and `verified_on_target: false`. Evidence: `tests/test_auto_produce_captions.py` (28 tests, Bengali/English mixed-script fixture, fault-injected QC, atomic publication, workflow integration, caption-off equivalence) and an independent FFmpeg 6.1 parse of both sidecars. Not done: burn-in, caption styling/layout, speaker labels, ASR discrepancy verification, a caption timing-quality benchmark on real narration, `tkinter` UI tests in CI-less environments, and any target-PC run.

**Director still-image camera choreography (merged as PR #169, `d6b0f3b`; CI not independently verified):** The existing `SceneMotion` camera adapter now emits an intent-specific establish → motivated middle move → settle path for each Director shot, with the middle beat adjusted by explicit Director action cues (for example route tracing, chronology, evidence detail, or environment reveal). It reuses the existing camera spline and preserves measured narration timing. This is controlled 2D camera motion over a still, not depth-aware 2.5D parallax, generated video, or character animation; CI and target-PC visual acceptance remain pending.

### VXP-11 — Hybrid media, documentary, cartoon and specialized workflows (R-8/R-9/R-10)

11.1 Hybrid stills, clips, graphics, overlays and optional 2.5D.  
11.2 Documentary research, real-photo/footage acquisition, source/license/provenance tracking and factual review.  
11.3 Maps, archival material, timelines, evidence/document graphics and clearly labelled reconstructions.  
11.4 Cartoon/character library, reusable poses, props, locations, character identity and continuity.  
11.5 First-class Stickman animation and reusable pose/action/expression systems.  
11.6 Dialogue-free-but-not-silent comedy with non-verbal vocals.  
11.7 Story/short-film continuity, multi-character interaction, lip-sync where supported and narration-synchronized beat timing.  
11.8 Biography production: verified real-person portraits/archives, chronological life timelines, achievements/legacy graphics and labelled illustrative reconstruction.  
11.9 Animal/wildlife production: species-accurate illustration, anatomy/behavior visualization, habitats and documentary footage.  
11.10 Scientific visualization: 2D/3D concepts, diagrams, simulations, units/data and evidence-vs-hypothesis labelling.  
11.11 Colorization/artwork tools and non-destructive layers.  
11.12 Optional advanced 3D/AI integrations (future research).

All these workflows reuse the same Core and render/audio systems; they are not separate applications.

### VXP-12 — Internal timeline/composition model and optional production review (R-5)

12.1 Internal timeline/timebase model using canonical project timebase.  
12.2 Internal video/image/graphics/audio/caption tracks for synchronization and rendering.  
12.3 Optional shot-list/storyboard review and limited corrections where useful.  
12.4 Selective regeneration, accept/reject and non-destructive production proposals.  
12.5 Low-resolution proxy preview and memory-aware playback.  
12.6 UI toolkit prototype/decision if Tkinter becomes a bottleneck.

**Explicit product boundary:** Voxora is an automated video generator, not a user-facing NLE. Internal tracks and composition data are implementation details. A full manual multitrack timeline editor, clip trim/split/move workflow, and manual assembly are not planned acceptance requirements. Auto Produce must create a finished MP4 without the user opening or editing a timeline. Optional review/corrections must never become a prerequisite.

> **Change control — CR-0.4-02 (D2, APPROVED 2026-12-05; see [CHANGE_REQUESTS.md](./CHANGE_REQUESTS.md)):** the sentences above are retained as history and are refined as follows. R-5 and the timeline foundation **remain in the architecture and planning**. Manual timeline editing is never a prerequisite for Auto Produce, and R-5 stays deferred according to its dependencies (R-2a readiness, TS-05, TS-10 and the open UD items). Whether a user-facing timeline editor is built is decided by those dependencies, not by this boundary note.

### VXP-13 — Reliability, performance, security and distribution

13.1 Target-Windows-PC acceptance for full Auto Produce.  
13.2 Memory/performance budgets and graceful degradation.  
13.3 Project recovery, render-job recovery and crash-safe cleanup.  
13.4 Security review: paths, subprocesses, imported projects and secrets.  
13.5 Licensing/redistribution audit for FFmpeg, fonts, media and engines.  
13.6 Installer, first-run setup, logs, diagnostics and updates.  
13.7 Release regression matrix and reproducible build.

Target hardware: Windows 10, Intel i5-8250U, 8 GB RAM, NVIDIA 940MX 4 GB + Intel UHD 620, 1 TB HDD. Prefer sequential jobs, low-resolution previews, lazy loading, bounded caches and CPU fallback. Do not promise high-end 3D or local video diffusion on this machine.

### VXP-14 — Advanced Bengali TTS and natural male narration (FINAL DEFERRED WORKSTREAM)

**Priority rule: this is the final planned enhancement workstream, not a prerequisite for the core video generator.** Do not begin VXP-14 until the end-to-end Auto Produce path, AI Production Director, required visual production/animation adapters, final rendering and their target-PC acceptance priorities have been addressed. This workstream must not delay or block the script + supplied narration audio → finished video outcome.

14.1 Preserve and reuse the existing Edge TTS provider, voice discovery/preview, narration parser, pause handling, chunking and audio assembly; no duplicate narration engine.  
14.2 Evaluate the free bn-BD-PradeepNeural Bangladesh-accented male voice as the primary candidate, subject to availability and listening-based quality acceptance.  
14.3 Bengali script normalization for numbers, dates, abbreviations, punctuation, sentence boundaries and mixed Bengali/English terms.  
14.4 User-editable Bengali pronunciation dictionary for names, places, scientific terms and Islamic/Arabic vocabulary.  
14.5 Narration presets for documentary, storytelling, educational and respectful Islamic narration; expose only controls supported by the provider.  
14.6 Long-form narration reliability: sentence-aware chunking, stable joins, natural pauses, selective retry, cache and export validation.  
14.7 Bengali speech quality checks and a repeatable listening benchmark for pronunciation, prosody, pacing, clipping, omissions and long-form consistency.  
14.8 Keep the solution free-first and API-key-free where practical; disclose online-service dependence, access limits and policy changes. Do not assume Edge TTS is a guaranteed unlimited or permanent public API.  
14.9 Treat offline/local Bengali models as optional future research only after license, commercial-use rights, memory use and target-PC performance are verified.

**Acceptance boundary:** existing Edge TTS workflows remain functional throughout the project. VXP-14 is complete only when the enhanced Bengali male narration is measurably better on a representative listening set, long-form generation is reliable, and no paid API is required for the accepted free-first path.

## 4A. Candidate open-source integrations — audit before adoption

This is a **candidate registry**, not an implementation commitment. These projects must not be installed wholesale or treated as production-ready Voxora dependencies merely because they are open source. The goal is to extract reusable capabilities through narrow adapters while preserving Voxora's supplied-script + supplied-narration → finished-MP4 product workflow and its existing project/audio/render contracts.

### Candidate catalogue

| Candidate | Potential Voxora capability | Proposed treatment | Status / constraints |
|---|---|---|---|
| [Cinematic Skill](https://github.com/Moh4696/cinematic-skill) | Python/Skia designed-world renderer: continuous camera, spotlight, maps, cards, prints, counters, word-cued visual events, procedural SFX and captions | Vendored upstream engine + procedural board textures; Voxora single-worker adapter encodes through its FFmpeg pipeline and can mux the original narration through CompositionAudioMuxer | ADAPTER + EXACT TIMING BRIDGE + DETERMINISTIC NARRATION-TO-FILM BUILDER ADDED — optional runtime/binary notices and exact wheel packaging still require review; semantic shot planner, real Stable-ts model accuracy, semantic shot planning, real Skia MP4 and target-PC acceptance remain open; see [audit report](./CINEMATIC_SKILL_AUDIT.md) |
| [OpenMontage](https://github.com/OpenMontageInc/OpenMontage) | Agentic production workflow, pipeline manifests, tool/skill orchestration, documentary footage acquisition and quality gates | Study architecture and reusable workflow patterns; do not replace Voxora's Core, project model or user-supplied narration flow | AUDIT FIRST; official repository currently identifies AGPL-3.0. No code copying/linking/distribution decision until licence and dependency review |
| [ComfyUI](https://github.com/Comfy-Org/ComfyUI) | Node-based image/video generation workflows and model/provider orchestration | Optional external visual-generation adapter; keep model execution optional and resource-aware | RESEARCH; repository is GPL-3.0; review redistribution/integration implications and each model/weight licence separately |
| [Synfig Studio](https://github.com/synfig/synfig) | 2D vector animation, interpolation and reusable character motion | Evaluate whether its rendering/animation capabilities can be driven headlessly or via a narrow interchange adapter | CANDIDATE; inspect current licence, automation surface, export and Windows resource use |
| [Animate / StykAnimate](https://github.com/abubakrabdulahadov/Animate) | Stick-figure posing, keyframes, motion paths, camera movement and frame/video export | Evaluate as a specialized Stickman asset/animation workflow; verify project format and headless automation before integration | CANDIDATE; confirm upstream identity, licence, project-format stability and export automation |
| [OpenToonz](https://github.com/opentoonz/opentoonz) | Traditional 2D/cartoon production and frame-based animation | Research reusable pipeline/export concepts for the Cartoon & Animated Stories profile | CANDIDATE; likely better as optional external tool than a bundled runtime until automation and licence are reviewed |
| [MapLibre GL JS](https://github.com/maplibre/maplibre-gl-js) | Documentary maps, routes, borders, locations, terrain and geographic motion | Build a map-scene adapter with deterministic camera/time controls; audit tile/data source licences separately | CANDIDATE; validate offline rendering, screenshot/video capture and data attribution |
| [Manim Community](https://github.com/ManimCommunity/manim) | Mathematical, scientific and explanatory animations | Specialized scene renderer for Science & Discovery / Educational Explainer shots | CANDIDATE; measure render speed, typography, memory and deterministic export on target PC |
| [Stable-ts](https://github.com/jianfch/stable-ts) | Local Whisper-based transcription and script-to-audio word alignment | Optional MIT adapter in `app/universal/cinematic_skill_alignment.py`; pinned separately from core | EXPERIMENTAL TWO-PASS ADAPTER ADDED; pinned Stable-ts 2.19.1 (upstream archived 2026-05-30); real model/English/Bangla accuracy tests and dependency-wheel clearance pending |
| [WhisperX](https://github.com/m-bain/whisperX) | Speech transcription, word timestamps and forced alignment | Alternative narration-analysis/caption adapter; script remains semantic source and supplied audio remains timing master | UNAPPROVED CANDIDATE; code BSD-2-Clause but audit language-specific aligner/model licences and avoid unnecessary gated diarization models |
| [Audio Separator](https://github.com/nomadkaraoke/python-audio-separator) | Voice/music/stem separation for audio cleanup and sound-design workflows | Optional audio utility behind capability detection; never alter the supplied narration without explicit policy | CANDIDATE; verify model licences, disk/GPU/RAM requirements and audio-quality impact |
| [Motion Canvas](https://github.com/motion-canvas/motion-canvas), [HyperFrames](https://github.com/HyperFrames)(https://github.com/HyperFrames), [Remotion](https://github.com/remotion-dev/remotion) | Code-driven motion graphics and composition | Reuse the completed TS-02 benchmark evidence; do not repeat the same benchmark. Decide adapter only after the formal matrix | BENCHMARK PARTIAL; primary framework decision remains open |

### Non-negotiable free-only and commercial-use policy

This policy is a **hard adoption gate** for every external project, library, tool, model, dataset and asset considered for Voxora.

- **Zero-cost requirement:** do not purchase, subscribe to, or adopt any paid licence, paid edition, commercial upgrade, credit package or usage-based service. No core workflow may depend on a paid API, hosted service, cloud renderer or subscription.
- **No hidden paywalls:** reject a candidate if a required feature is trial-only, requires paid credits, or becomes unusable without payment. An optional remote integration is acceptable only when a genuinely free, self-hostable/local or otherwise zero-cost path preserves the required core capability; it must never be the only production path.
- **Commercial-content permission:** the exact code, model, data and asset terms must permit the intended use: creating and monetizing YouTube videos and, where applicable, distributing or commercializing Voxora itself. “Free to download” is not proof of commercial-use permission.
- **Audit every layer separately:** inspect the upstream repository licence and version; direct and transitive dependency licences; model architecture and weight licences; training/inference dataset terms; fonts; stock footage/photos; music/SFX; map tiles/geodata; plugins; codecs and bundled binaries; attribution, notice, share-alike, source-disclosure and redistribution obligations.
- **Copyleft is not automatically acceptable:** GPL/AGPL and other reciprocal licences require a specific compatibility review covering linking, subprocess boundaries, distribution, network use, source-offer duties and the planned Voxora packaging model. Do not adopt or distribute such components until the obligations are understood and explicitly approved. Prefer permissive options or a clean native implementation when obligations create uncertainty.
- **Record evidence:** each candidate remains **UNVERIFIED** until its exact version, licence texts, dependency tree, model/data/assets and required feature path have been checked and recorded. Do not infer approval from an “open source” label or a repository-level licence badge.
- **Reject on failure:** if any mandatory component has a paid requirement, incompatible commercial restriction, unclear rights, or unacceptable legal/distribution obligation, mark it **REJECTED** or **BLOCKED** and do not integrate it. Never solve a licence gap by buying a licence.

No candidate in this registry is currently certified as passing this policy. The policy is a selection constraint, not a claim that the listed projects are all free of cost or cleared for commercial use.

### Integration rules and acceptance gates

1. **Source and licence audit:** record canonical upstream URL, exact commit/tag, licence file, transitive dependencies, model/weight/data licences, attribution duties and redistribution obligations. A repository licence does not automatically license its models, datasets, fonts, footage or generated assets.
2. **Capability audit:** identify the exact reusable modules, public APIs/CLI, automation/headless support, input/output formats, platform support and maintenance status. Verify claims against source code rather than repository marketing copy.
3. **Architecture fit:** use adapters or isolated subprocesses where appropriate. Do not duplicate Voxora's ProjectSession, asset registry, narration pipeline, composition contracts, Render Orchestrator or FFmpeg final assembly.
4. **Hardware gate:** measure peak RAM/VRAM, CPU use, disk footprint, render time and graceful CPU fallback on the documented Windows 10 / i5-8250U / 8 GB RAM / NVIDIA 940MX target PC. Heavy generation may remain an optional remote or higher-end-machine provider.
5. **Visual-quality gate:** render representative Stickman, 2D cartoon, map, scientific explainer and documentary scenes; assess motion smoothness, character continuity, Bengali typography, camera control and narration synchronization.
6. **End-to-end gate:** one supplied script + matching narration audio + channel profile must produce a complete playable MP4 without manual per-scene asset assignment or timeline editing. Validate audio preservation, duration, captions where enabled, visual coverage, black frames and provenance.
7. **Adoption decision:** classify each project as REUSE CODE, ADAPTER, EXTERNAL OPTIONAL TOOL, NATIVE IMPLEMENTATION, REFERENCE ONLY or REJECT. No dependency is added until its specific acceptance and licence gates pass.

### Audit sequence

1. Cinematic Skill — upstream renderer is vendored with its MIT notice, Voxora Film-to-MP4 adapter, exact timing bridge and deterministic narration-line-to-Film builder; next validate the optional local Stable-ts alignment against real English/Bangla audio, complete runtime/binary clearance, semantic shot planning and real target-PC render (see [CINEMATIC_SKILL_AUDIT.md](./CINEMATIC_SKILL_AUDIT.md)).
2. OpenMontage — workflow/tool/quality-gate architecture audit, with AGPL boundary explicitly reviewed.
3. ComfyUI — optional provider/workflow adapter and model-licence audit.
4. Stickman and 2D animation candidates — Animate/StykAnimate, Synfig and OpenToonz capability/export comparison.
5. MapLibre and Manim — documentary/science specialized visual adapters.
6. WhisperX and Audio Separator — narration alignment and optional audio processing.
7. Reconcile all findings with the existing TS-02 Motion Canvas / HyperFrames / Remotion benchmark; do not rerun completed tests without a changed requirement.

**Current status:** all entries above are candidates or audit targets only. None is represented as integrated, installed, tested or accepted in Voxora by this planning entry. This registry does not change the core Auto Produce priority or advance the deferred VXP-14 Bengali TTS workstream.
 
## 5. Completed-work registry — do not rebuild

This registry records delivered PR scope, not completion of the entire associated product system.

### 5.1 Merged PR implementation groups

| PR | Delivered scope | Mapping | Boundary |
|---:|---|---|---|
| #80 | CPU raster composition renderer adapter registration | VXP-08.3 | Registration only |
| #81 | Frame sequence and FFmpeg encoding bridge | VXP-09.5 | Merged |
| #82 | Scene timeline/audio integration plan | VXP-00 | Documentation |
| #83 | Audit existing timeline/audio production contracts | VXP-00/09 | Audit |
| #84 | Immutable composition scene render timelines | VXP-08/09 | Merged |
| #85 | Reuse Studio audio mixer for composition MP4 mux | VXP-07/09 | Not a full multitrack sound studio |
| #86 | Composition render coordinator | VXP-09 | Merged |
| #87 | Motion and camera domain contracts | VXP-06/08 | Contracts; not framework selection |
| #88 | Motion-aware raster frame rendering | VXP-08 | Merged |
| #89 | Motion-to-MP4 rendering pipeline | VXP-08/09 | Not final framework selection |
| #90 | Timeline-aware multi-scene motion rendering | VXP-08/09 | Merged |
| #91 | Scene transitions and crossfade rendering | VXP-08/09 | Merged |
| #92 | Advanced transitions and camera integration | VXP-08 | Merged |
| #93 | Transition editor UI and scene-level configuration | VXP-08/12 | Merged |
| #94 | Persisted transition settings in motion rendering | VXP-08 | Merged |
| #95 | Automatic project motion and narration alignment | VXP-05/08 | Scoped alignment, not full AI Director |
| #96 | Universal Produce readiness preflight | VXP-09 | Merged |
| #97 | Universal Produce real rendering and safe publication validation | VXP-09 | Integration tests; not universal real-content proof |
| #98 | Multi-scene Universal Produce rendering validation | VXP-09 | Merged |
| #99 | Provider-neutral visual generation contracts | VXP-04/08 | Merged |
| #100 | Master gap audit and roadmap | VXP-00 | Documentation |
| #101–102 | Safe visual-generation provider runtime | VXP-08.8 | Merged |
| #103 | Local stable-diffusion.cpp image provider | VXP-08.8 | Real inference still needs PC acceptance |
| #104 | Local image-generation desktop workflow | VXP-08.8 | Merged |
| #105 | Generated-image-to-scene binding workflow | VXP-04.6/08.9 | Explicit approval |
| #106 | Integrate bound generated images into scene composition | VXP-08 | Proposal/apply/save workflow |
| #107 | Generated-image raster composition support | VXP-08.3 | Still PNG only |
| #108 | Generated-image Universal Produce end-to-end fixture | VXP-09 | Synthetic fixture, not real model inference |
| #109 | Phase 3.5.6.9 integration gap audit | VXP-00 | Documentation/audit |
| #111 | Shared application-owned ProjectSession across workspaces | VXP-01.1 | Merged; no schema migration |
| #112 | Composition editor PNG render, capability catalog, navigation/docs integration | VXP-08.3/00 | PNG still, not animated MP4 |
| #113 | Cinematic Skill source/adapter, exact timing bridge, deterministic Film builder and optional local alignment | VXP-06.8/06.11 | Real Skia render, model accuracy and target-PC acceptance remain open |
| #114 | Supplied script + supplied narration Auto Produce vertical slice | VXP-10.3 | Orchestration service only; no semantic Director, UI wiring, automatic visuals, captions or sound design |
| #115 | Deterministic AI Production Director core: scene/shot planning, profile-aware visual prompts and review flags | VXP-10.4 | Rule/keyword heuristics only; no LLM, semantic beat analysis, visual sourcing/generation, animation or render routing |
| #118 | Approved DirectorPlan → supplied-audio Auto Produce handoff | VXP-10 supporting integration | Reuses existing card/title Film builder; no automatic visual acquisition or Produce UI wiring |
| #119 | Approved per-shot visual acquisition coordinator: verified local asset selection or explicitly selected still-image generation | VXP-10.5 | CI VERIFIED on Windows + Ubuntu for PR head `d443e3f`; not wired into Auto Produce/Render Orchestrator; no stock-media acquisition, project binding persistence, semantic matching, visual QC or PC verification |
| #157 | Deterministic per-shot Director camera motion tracks | VXP-10.6 | Renderer-independent SceneMotion contract; Film/Auto Produce integration merged in later PRs (see the 10.6 update above) |
| #161 | Animated procedural visual fallback (replaces default text cards; labelled ILLUSTRATIVE) | VXP-10 supporting integration | Merged into main; generic abstract motifs only; PC visual review NOT STARTED |
| #162 | Scene/camera coverage through narration pauses, varied script-driven procedural motifs, washed-out-frame QC and mux gate | VXP-10 visual QC slice | Merged into main (`68056d0`); PC visual review NOT STARTED; see "Scene coverage and washed-out-frame QC" |
| #173 | Script-content scenes (years, quantities, comparisons, steps, named terms drawn from the line) and edge-fade-aware black QC | VXP-10.13 first slice | Merged `1911f94`; real-render tests are skia-gated and skipped in CI; PC verification NOT STARTED; see "Script-content scenes" |

**PR #110:** an earlier shared-project-session implementation was listed as open in an earlier issue listing; its open status is provisional (inferred on 2026-12-08 from `refs/pull/*/merge` refs, not verified through the GitHub UI or API), while PR #111 is the merged canonical delivery. **Correction 2026-12-08:** the earlier "superseded/duplicate" conclusion is not confirmed (see the §5.1a open-PR table); #110's disposition is UNRESOLVED pending owner review. Do not close, merge or re-implement it in the meantime.

### 5.1a Registry addendum — PRs #80–#185 reconciled against `main` at `de82294` (2026-12-09; #80–#183 reconciled at `3ac1057`, 2026-12-08)

This addendum **extends** §5.1; earlier rows and their boundaries are preserved. Each row names the merge commit on `main`, the test files that commit touched, and the CI evidence actually obtained. Evidence classes are kept separate: (a) **Linux local test run** by the reconciling author (2026-12-08, `main` `3ac1057`, Python 3.12, FFmpeg present: 1526 passed, 7 skipped; 5 UI test files excluded because the sandbox lacked `tkinter`; Skia-gated render tests skip) — this is **not** Windows CI and **not** CI VERIFIED; (b) **GitHub Actions** (`.github/workflows/tests.yml`: Ubuntu and Windows jobs on push to listed branches and on PRs to `main`; Skia-gated render tests are skipped there) — check-run results for #174–#183 were **not** obtained; (c) **target-PC verification** (Windows 10 / i5-8250U / 8 GB) — NOT STARTED for every row. "CI VERIFIED" appears only where a document or a GitHub check-run query supports it; **"not independently verified" means the merge commit's CI was not checked during this reconciliation (GitHub's unauthenticated API was rate-limited), not that it failed.** A merged PR is not a completed capability (§3). PC verification is NOT STARTED for every row.

**Commit index, PRs #80–#115.** Where the commit subject carries no PR number, the mapping is inferred from the subject and the §5.1 description; those rows are marked.

| PR | Commit(s) | Number on commit? |
|---:|---|---|
| #80 | `a7378b4`, `90fccd9` | inferred from subject |
| #81 | `697a8e5` | inferred from subject |
| #84 | `55106fd` | inferred from subject |
| #85 | `faf9bb8` | inferred from subject |
| #86 | `99423f6` | inferred from subject |
| #87 | `c3442e8` | inferred from subject |
| #88 | `ee4d55e` | inferred from subject |
| #89 | `9cf3369` | inferred from subject |
| #90 | `f066238` | inferred from subject |
| #91 | `0492cc9` | yes |
| #92 | `685645b` | inferred from subject |
| #93 | `c87b2f0` | yes |
| #94 | `e457fb0` | inferred from subject |
| #95 | `fb7db1c` | yes |
| #96 | `474bb68` | inferred from subject |
| #97 | `6461658` | yes |
| #98 | `8f97907` | yes |
| #99 | `a6a820a` | yes |
| #100 | `656c8fb` | yes |
| #102 | `5e61c66` | yes |
| #103 | `25a8f3a` | yes |
| #104 | `c5a3be6` | yes |
| #105 | `ce37c0e` | yes |
| #106 | `3901915` | yes |
| #107 | `60c1516` | yes |
| #108 | `8a48355` | yes |
| #109 | `706eddd` | yes |
| #111 | `1f09a24` | yes |
| #112 | `5e95e93` | yes |
| #113 | `185ee88` | yes |
| #114 | `d0a2a9e` | yes |
| #115 | `d451485` | inferred from subject |

**PRs #116–#173 with a numbered or README-attributed merge commit:**

| PR | Commit | Delivered scope | Mapping | Test evidence | CI evidence | Boundary |
|---:|---|---|---|---|---|---|
| #116 | `ff8ccbd` | Implementation traceability audit (T-01…T-73 rows) | VXP-00.4 | docs only | n/a (docs) | Historical audit baseline `68129e8`; superseded by traceability §8 |
| #118 | `cf40ef3` | Approved DirectorPlan → Auto Produce handoff | VXP-10 supporting | `tests/test_director_auto_produce_handoff.py` | not independently verified | Commit carries no PR number; #118 per README; follow-up commits `b441d71`, `f369f46` and revert chores `dacbf77`, `85ae9b1`, `5fecfc0`, `76aa957`, `c97f885` exist |
| #119 | `93bd796` | Approved per-shot visual acquisition coordinator | VXP-10.5 | `tests/test_director_visual_acquisition.py` | CI VERIFIED (README/audit: head `d443e3f`, run 44881869648, Ubuntu+Windows) | Local assets or opt-in provider only |
| #120 | `f33fb82` | Deterministic production timing fixtures across FFmpeg builds | VXP-09 test hygiene | `tests/conftest.py`, `tests/test_production_job.py` | not independently verified | Tests only |
| #121 | `00b7316` | Registry reconciliation after Director acquisition | VXP-00.3 | docs only | n/a (docs) | Documentation |
| #123 | `f1658ca` | Approved Director visuals rendered in Auto Produce | VXP-10.5/10.6 | `test_cinematic_skill_auto_produce.py`, `test_cinematic_skill_builder.py`, `test_director_auto_produce_handoff.py` | not independently verified | No Project binding persisted |
| #124 | `7d2dd8e` | Supplied-narration Auto Produce workspace (UI) | VXP-10.9 (partial) | `test_studio_ui.py`, `test_supplied_narration_input.py` | CI VERIFIED per README | Not full VXP-10 acceptance |
| #125 | `6bb3881` | Sequential RenderGraph/orchestrator for Auto Produce | VXP-09 initial slice | `tests/test_render_orchestrator.py` | not independently verified | No cache/retry/resume/resource estimates; Auto Produce only |
| #127 | `1937c5a` | External visual-direction package validation | VXP-10.2 | `tests/test_external_visual_direction.py` | CI VERIFIED per README | JSON DirectorPlan interchange only; proposal requires approval |
| #128 | `8ed9a3d` | External plan wired into Auto Produce UI | VXP-10.2 | `tests/test_auto_produce_plan.py` | not independently verified | No Claude-specific generator |
| #129 | `7d1bcc2` | Director intents → cinematic camera choreography | VXP-10.6 | `test_cinematic_skill_builder.py`, `test_director_auto_produce_handoff.py` | not independently verified | 2D camera only |
| #130 | `ea1444a` | VXP-06 motion framework decision matrix | VXP-06.2 | docs only | n/a (docs) | No winner declared |
| #131 | `19c7b43` | VXP-06 motion candidate licence gates | VXP-06.2 | docs only | n/a (docs) | Audit |
| #133 | `51fa0e6` | HyperFrames 0.9.46 source provenance | VXP-06.2 | docs only | n/a (docs) | Audit |
| #134 | `938c874` | HyperFrames runtime privacy and font assets | VXP-06.2 | docs only | n/a (docs) | Audit |
| #135 | `d6415ef` | HyperFrames npm provenance and font lock | VXP-06.2 | docs only | n/a (docs) | Audit |
| #136 | `1ac749d` | HyperFrames browser/local runtime closure | VXP-06.2 | docs only | n/a (docs) | Audit |
| #137 | `046aa15` | HyperFrames font notices and registry evidence | VXP-06.2 | docs only | n/a (docs) | Audit |
| #140 | `5f31644` | Motion framework decision evidence reconciliation | VXP-06.2 | docs only | n/a (docs) | TS-02 still open |
| #141 | `ee007e2` | HyperFrames evidence reconciliation on main | VXP-06.2 | docs only | n/a (docs) | TS-02 still open |
| #142 | `e51d292` | HyperFrames font notice closure gate | VXP-06.3 (blocked) | docs only | n/a (docs) | Gate remains BLOCKED |
| #146 | `3e87f38` | Evidence shots as exhibit scenes | VXP-10.12 slice | `test_cinematic_skill_builder.py`, `test_director_auto_produce_handoff.py` | not independently verified | Stylised, not verified evidence |
| #147 | `5729aaa` | Preserve evidence treatment after visual resolution | VXP-10 fix | `test_cinematic_skill_auto_produce.py` | not independently verified | Fix |
| #148 | `eab55a4` | Map intent → dedicated map scene | VXP-10.12 slice | `test_cinematic_skill_builder.py`, `test_director_auto_produce_handoff.py` | not independently verified | Schematic; no geodata (TS-07 open) |
| #149 | `d41e444` | Diagram intent → dedicated diagram scene | VXP-10.12 slice | as #148 | not independently verified | Schematic |
| #150 | `a0b166f` | Timeline intent → dedicated timeline scene | VXP-10.12 slice | as #148 | not independently verified | Schematic |
| #151 | `e3d5445` | Deterministic 2D walk-cycle rig adapter | VXP-08.12 / CE-2 sliver | `tests/test_character_animation.py` | not independently verified | Pre-layered art only; walk cycle only |
| #153 | `d84b863` | Render character-action base visuals | VXP-10 fix | `test_cinematic_skill_builder.py` | not independently verified | Fix |
| #156 | `63843a6` | Sustained black/frozen output detection | VXP-09.10 | `tests/test_visual_qc.py`, `test_cinematic_skill_auto_produce.py` | not independently verified | No semantic coverage QC |
| #157 | `e537246` | Deterministic shot camera-motion adapter | VXP-10.6 | `tests/test_director_motion.py` | not independently verified | Renderer-independent SceneMotion |
| #158 | `75c44fd` | Director SceneMotion applied to Film camera | VXP-10.6 | `test_cinematic_skill_builder.py`, `test_director_auto_produce_handoff.py` | CI VERIFIED per README | Commit carries no PR number; #158 per README |
| #159 | `184138f` | Multi-keyframe camera motion preserved in Film | VXP-10.6 | `test_cinematic_skill_builder.py` | not independently verified | Camera only |
| #160 | `ff49f2b` | Director element motion on Film visuals | VXP-10.6 | `test_cinematic_skill_builder.py` | CI VERIFIED per README | Single primary still; no multi-layer/anchors |
| #161 | `facbebf` | Animated procedural visual fallback (ILLUSTRATIVE) | VXP-10 supporting | `test_cinematic_skill_auto_produce.py`, `test_cinematic_skill_builder.py` | not independently verified | Generic abstract; PC review NOT STARTED |
| #162 | `68056d0` | Scene coverage, motif variety, washed-out-frame QC | VXP-10/09.10 | `test_cinematic_skill_scene_coverage.py` and others | not independently verified | Real-engine tests skia-gated (skipped in CI); PC review NOT STARTED |
| #163 | `4bc5960` | Script-grounded visual subject hints | VXP-10 | `tests/test_production_director.py` | CI VERIFIED per README | Lexical hint, not verification |
| #164 | `1d3fd04` | Exact-subject asset ranking | VXP-10.5 | `tests/test_director_visual_acquisition.py` | CI VERIFIED per README | Metadata matching only |
| #165 | `98ace16` | Procedural fallback driven by exact subjects | VXP-10 | `test_cinematic_skill_scene_coverage.py`, `test_director_auto_produce_handoff.py` | not independently verified | Narrow subject treatments |
| #166 | `1aae394` | Opt-in Wikimedia Commons still acquisition | VXP-10.5/11.2 foundation | `tests/test_wikimedia_commons.py` | CI VERIFIED per README | Stills only; network opt-in; not factual verification |
| #167 | `3192a20` | Commons acquisition wired into Auto Produce | VXP-10.5 | `tests/test_director_visual_acquisition.py` | not independently verified | Disabled by default with consent dialog |
| #168 | `931d6b0` | Per-shot `*.visual-sources.json` attribution manifest | VXP-10 / T-64 partial | `tests/test_visual_attribution_manifest.py` | not independently verified | Provenance evidence, not legal clearance |
| #169 | `d6b0f3b` | Intent-aware still-image camera choreography | VXP-10.6 | `tests/test_director_motion.py` | not independently verified | 2D camera, not 2.5D |
| #170 | `e7ce25f` | Layered 2.5D parallax motion adapter | VXP-06.9 / CE-3 ingredient | `tests/test_parallax_motion.py` | CI VERIFIED (check-runs on head `e7ce25f`: Ubuntu+Windows success, queried 2026-12-05) | Needs pre-separated layers; x/y only |
| #171 | `b269fc4` | Layered parallax connected to Film builder | VXP-10.13 | `tests/test_cinematic_skill_builder.py` | CI VERIFIED per README | Only explicitly supplied layers |
| #172 | `9c1d0fe` | Auto-discover verified visual layer groups | VXP-10.5 | `test_director_visual_acquisition.py`, `test_visual_attribution_manifest.py`, `test_cinematic_skill_auto_produce.py` | not independently verified | Nothing produces layer groups yet; no segmentation/depth |
| #173 | `1911f94` | Script-specific scene rendering; edge-fade-aware black QC | VXP-10.13 first slice | `test_script_scene_content.py`, `test_cinematic_skill_script_scenes.py`, `test_visual_qc.py` (+ skia-gated `test_cinematic_skill_script_scene_render.py`) | not independently verified | Lexical, Latin-script English only; PC verification NOT STARTED |
| #174 | `548e9e5` | VXP-00.4/00.5 close-out: PR registry #80–#173, Rev 0.4 reconciliation, change-control log | VXP-00.4 / 00.5 | docs only (`README.md`, `IMPLEMENTATION_TRACEABILITY_AUDIT.md`, `CHANGE_REQUESTS.md`) | not independently verified | Documentation; the README baseline `1911f94` predates #175–#183 |
| #175 | `a55bc92` | Auto Produce script-first SRT/VTT caption sidecars with timing provenance and QC | VXP-02.6 / 02.9 / 10.15 first slice | `tests/test_auto_produce_captions.py` | not independently verified | Burn-in NOT IMPLEMENTED; real-model alignment accuracy unverified; PC NOT STARTED |
| #176 | `6fe4174` | Reduce repeated visuals across Director shots | VXP-05 continuity / VXP-10.5 | `tests/test_director_visual_acquisition.py` | not independently verified | Metadata-based; may reuse a verified visual with a diagnostic |
| #177 | `f20a0be` | Animated Stickman fallback for character-action shots | VXP-06.9 / 08.7 ingredient | `tests/test_cinematic_skill_scene_render_regression.py` | not independently verified | Bounded 2D fallback; not a character engine; Skia-gated render tests skip in CI |
| #178 | `9109fcc` | Articulated illustrative satellite motion | VXP-06.9 | `tests/test_cinematic_skill_builder.py`, `tests/test_cinematic_skill_scene_render_regression.py` | not independently verified | Single illustrative subject; not a general rig system |
| #179 | `74bcfdb` | Forward Director camera rotation to Cinematic Skill Film | VXP-06.9 / 10.6 | `tests/test_cinematic_skill_builder.py` | not independently verified | 2D camera rotation only |
| #180 | `90881a2` | Deterministic cubic-Bezier motion easing (merge of PR branch) | VXP-06.9 | `tests/test_motion.py` | not independently verified | Motion contract extension (`app/universal/motion.py`); schema impact not re-audited here |
| #181 | `0974979` | Reusable intent-selected object-motion presets (merge of PR branch) | VXP-06.9 / 10.6 | `tests/test_object_motion_presets.py` | not independently verified | Resolved single visuals only; see `docs/architecture/VXP_06_OBJECT_MOTION_PRESETS.md` |
| #182 | `2f88092` | Preserve visual-QC failure diagnostics | VXP-10.3 / 09.10 | `tests/test_cinematic_skill_auto_produce.py` | not independently verified | QC threshold unchanged; diagnostics only |
| #183 | `3ac1057` | Opaque backing plates for still scenes | VXP-10.5 / 10.13 | `tests/test_cinematic_skill_builder.py`, `tests/test_cinematic_skill_scene_backing_plate.py` | not independently verified | Visual-quality fix; PC visual review NOT STARTED |
| #185 | `de82294` | Real video-footage import and exact shot-span compositing | VXP-10.5 | `tests/test_video_footage_auto_produce.py` | CI VERIFIED (Ubuntu + Windows; workflow run `48259007282`) | Optional local footage import; no automatic Internet video search/download; PC verification NOT STARTED |

**Numbers with no merge commit on `main`.** #82, #83 and #101 are closed without merge (§5.1 history). For #117, #122, #126, #132, #139, #143, #145, #152, #154, #155 no merge commit carrying the number was found on `main`; each is **UNVERIFIED** and is not counted as implementation evidence until checked on GitHub.

**Open PRs inspected 2026-12-08 (read-only; none closed, modified or merged). All statuses below are PROVISIONAL — inferred, not verified through the GitHub UI or API.** GitHub's unauthenticated API was rate-limited, so state was inferred from `git ls-remote origin 'refs/pull/*'`: only #28, #110, #138 and #144 expose a `refs/pull/N/merge` ref, matching the four PRs the owner named. This heuristic is indirect evidence of openness and could miss other open PRs. Head commits were fetched and diffed against `main`; ahead/behind counts are measured against `main` at `3ac1057`.

| PR | Head | Branch base / divergence from `main` | Content | Relevance and provisional status |
|---|---|---|---|---|
| #28 | `f7c14d9` (2026-11-17) | 1 commit ahead, 170 behind | Adds `docs/architecture/PHASE_2_0_FINAL_RELIABILITY_AUDIT.md` (150 lines, docs only); that file is absent from `main` | PROVISIONAL: appears open. Historical Phase 2 reliability audit; VXP-13 / VXP-01 background only; 170 commits behind `main`. Disposition left to the owner |
| #110 | `7bc330a` (2026-11-19) | 21 commits ahead, 91 behind | UI changes in `composition_editor_tab.py`, `main_window.py`, `scene_asset_binding_tab.py`, `script_panel.py` plus 4 tests in `tests/test_shared_project_session_ui.py` | PROVISIONAL: appears open. **UNRESOLVED pending owner review.** An earlier registry entry called #110 superseded by #111; this is **not confirmed**: none of #110's four test names exists on `main`, and #111 (`1f09a24`, Shared Project Session) landed as a separate change. It may contain unmerged UI fixes (stale selection on project switch, unapplied composition-draft warning) or may be redundant; this reconciliation did not run its tests or compare behavior. Relevant to VXP-01.1 |
| #138 | `b98d432` (2026-11-25) | 2 commits ahead, 56 behind | Adds `docs/PLANNING/TS-02_REMOTION_LICENSE_AUDIT.md` (70 lines) and a one-line README link; the audit file is absent from `main` | PROVISIONAL: appears open. Relevant to TS-02 / VXP-06.2: it carries Remotion licence-eligibility documentation that is not on `main` and is therefore not recorded evidence; its content was not reviewed here. Disposition left to the owner |
| #144 | `60ab487` (2026-11-29) | 1 commit ahead, 52 behind | Replaces default Auto Produce cards with motion scenes (6 files, source and tests) | PROVISIONAL: appears open. Its purpose (replace default cards with motion scenes) overlaps merged #161 (procedural animated fallback) and later PRs; whether it is fully superseded was not verified by merge or test. Disposition left to the owner |


**Commits on `main` without a PR number (since `68129e8`).** Implementation: `75c44fd` (Director SceneMotion → Film camera; README attributes it to #158), `9f8cf08` (composite layered character walk cycles), `45a12a9` (validate decoded frame sequence before publish), `950d9f8` (validate final narration duration), `1acf2b5` (opt-in local shot generation), `a5c5cab` and `49be73f` (Stable-ts per-line word-timing recovery and refinement), `cf40ef3`/`b441d71`/`f369f46` (Director handoff, README #118), `056c72f`/`071011a` (licence-eligibility test/doc). Housekeeping that removed files that had landed on `main` before their PR: `dacbf77`, `85ae9b1`, `5fecfc0`, `76aa957`, `c97f885`. Docs: `cf2c6c7` (TS-02 benchmark artifact audit). Unnumbered commits weaken PR-level traceability (§7.10); future work should land through numbered PRs.

**Reconciliation findings recorded without silently changing any decision:** see [IMPLEMENTATION_TRACEABILITY_AUDIT.md](./IMPLEMENTATION_TRACEABILITY_AUDIT.md) §8 for the T-61–T-73 cross-reference, the PC-1…PC-13 status and the corrections to earlier audit statements.

### 5.2 Earlier foundations already present

Extend rather than rebuild:
- Desktop shell and Script/Voice/Audio/Timeline/Video/Produce workspaces.
- Edge TTS provider abstraction, voice discovery/preview and narration generation.
- Narration markup parser, pause tags, chunker and duration/word-count estimation.
- Audio assembly/mixer and user-supplied BGM controls.
- Sequential multi-scene production coordinator and cancellation.
- FFmpeg scene video rendering, still-image motion, transitions and audio mux.
- Video cache, readiness preflight, FFprobe stream/duration/frame/timestamp/synchronization validation.
- Project persistence, atomic save, rolling backups, disk-stamp conflict detection, dirty-state/revision handling.
- Channel profiles, universal scene plan and explicit proposal/apply flow.
- Visual asset/character library, asset binding, composition editor and raster PNG renderer.
- Optional local Stable Diffusion.cpp provider, generated-image provenance and explicit binding.
- Shared project session across desktop workspaces.

Exact PR mapping for some older foundations still needs Git-history reconciliation. Do not rebuild them merely because their original PR number is not listed here.

### 5.3 Explicitly not complete

- Full semantic AI Production Director and fully automatic script-to-finished-video workflow. A deterministic, rule-based VXP-10.4 planning foundation is merged in PR #115; it is not equivalent to a production-grade semantic Director.
- Production-quality automatic semantic scene/shot breakdown.
- Automatic visual selection/acquisition/generation for every shot.
- Final Motion Canvas/HyperFrames/Remotion selection and production adapter integration.
- Full ElevenLabs-inspired expressive voice and sound design studio.
- Full multitrack audio timeline, SFX/ambience/character vocals, smart cue placement, ducking and mastering.
- Burned-in captions (probe only; encode path not implemented) and caption styling.
- Full user-facing NLE/manual multitrack editor (not a product goal for Auto Produce; R-5 and the timeline foundation are retained in the architecture and remain deferred per their dependencies — CR-0.4-02); only optional production review/correction UX is in scope for the automated path.
- Automated captions/subtitle workflow (script-first forced alignment, multilingual typography, SRT/VTT, burned-in rendering and QC).
- Production-grade advanced animation grammar, reusable character rigs and full cinematic camera/motion direction.
- Cinematic Skill audit/adaptation, upstream Skia engine, Voxora render adapter, exact timing bridge and deterministic narration-line-to-Film builder integrated; semantic shot planning, trusted alignment and target-PC acceptance remain open.
- Final render-quality tiers, memory-aware scheduling and target-PC visual-quality acceptance.
- Documentary source workflow, map/data graphics, cartoon/character animation tiers and colorization.
- Real Stable Diffusion inference and sustained target-PC performance acceptance.
- Installer/packaging/release hardening.
- Advanced natural Bengali male TTS enhancement beyond the existing Edge TTS foundation; intentionally deferred to final VXP-14.

## 6. Open decision and technical-spike register

| ID | Question | Status | Rule |
|---|---|---|---|
| TS-01 | Canonical timebase | DONE in Rev 0.4: 141,120,000 ticks/sec | Do not rerun absent regression/new requirement |
| TS-02 | Motion framework comparison | User benchmark done; formal decision pending; HyperFrames exact registry attestation and OFL notice closure remain open | Do not repeat benchmark; close exact package evidence, font redistribution notices and local-only validation before VXP-06.3 |
| TS-03 | Composition serialization/storage | OPEN | Decide before persistent animated composition schema |
| TS-04 | Prompt-based graphics coverage | OPEN | Template/rule-first; measure editable drafts |
| TS-05 | Preview/memory/Tkinter adequacy | OPEN | Prototype and measure on target PC |
| TS-06 | Actual WPM by voice/language | OPEN | Measure; do not silently change TTS speed |
| TS-07 | Map data sources/licenses | OPEN | Verify data and redistribution license |
| TS-08 | Render reproducibility | OPEN | Record tool versions and repeat output |
| TS-09 | Non-verbal vocal feasibility | OPEN | Compare recorded/procedural/local approaches |
| TS-10 | Undo/redo mechanism | OPEN | Prototype representative edit sequences |
| TS-11 | GPU acceleration on baseline hardware | OPEN | Benchmark before relying on it |

Other open decisions: profile field schemas, script issue severity/thresholds, scene-duration formulas, hold_s versus duration_s, media/codec support, audio buses, sound preset format, asset-license metadata, UI toolkit adequacy, packaging and installer licensing.

## 7. Duplicate-work prevention and change control

Before proposing or starting any task:

1. Search this plan for the capability and its VXP/R/TS IDs.
2. Search the completed-work registry and GitHub PR/commit history.
3. Inspect current main and relevant tests; never rely on old branch state or stale Master Spec baselines.
4. Classify the task: **already done**, **partial gap**, **bug**, **new requirement**, or **blocked decision**.
5. If already done: do not implement again; add only missing evidence/documentation.
6. If partial: name the exact missing behavior and add tests only for that gap.
7. If bug: reproduce it and link the regression test to the original phase.
8. If new: add it to this plan, define dependencies and obtain approval before implementation.
9. Every PR must include VXP phase, Master R-stage/engine/contract, prior PRs reused, scope/non-goals, tests, acceptance evidence and this document's status update.
10. Update this registry in the same PR that completes work. Never mark a feature done from a PR title alone.
11. Never merge a PR without the user's explicit approval.
12. Do not rerun completed benchmarks/tests unless a changed path, regression, missing criterion or new requirement justifies it; record why.

### Required PR template

    ## Plan mapping
    - VXP phase:
    - Master R-stage / engine / contract:
    - Related completed PRs reused:

    ## Gap being solved
    - Current verified behavior:
    - Exact missing behavior:
    - Why existing implementation is insufficient:

    ## Scope / non-goals
    ## Dependencies / decisions
    ## Tests and acceptance evidence
    ## Registry updates
    - Completed work:
    - Remaining gaps:
    - Duplicate-work check:

## 8. Definition of Done for each small phase

A phase is DONE only when:
- User-visible behavior matches acceptance criteria.
- Existing .voxora projects and prior workflows remain compatible.
- Unit/integration tests cover success, failure, cancellation and relevant edge cases.
- Required Windows and Ubuntu CI pass on the exact latest PR head, where configured.
- Target-PC acceptance is separated and reported honestly.
- No duplicate registry/contract/provider/renderer was introduced.
- Documentation, registry and dependency decisions are updated.
- User approval is obtained before merge.

## 9. Current next sequence

1. Reconcile the PR registry against repository history, including merged PRs #115, #118 and #119 and their exact implementation boundaries.
2. Keep the historical 29 Modular Systems transcription deferred by product-owner decision; do not block active product work on that archive.
3. Complete the requirement-to-implementation traceability matrix against merged PRs and current Core code.
4. Finish the TS-02 formal decision matrix using the already completed Motion Canvas / HyperFrames / Remotion results. Do not repeat the same experiment. For HyperFrames v0.9.46, the supplied tarball SHA-512/SHA-1 match registry metadata and the 774-file published archive is inspected. Raw npm publish and SLSA v1 attestations both bind the package/version to the exact archive digest and identify the upstream publish workflow/source commit. The aggregate npm audit reports 74 verified registry signatures and 24 verified attestations; per-package JSON output and independent Sigstore re-verification were not supplied/performed. The archive embeds 18 Fontsource families but includes only 3 matching OFL notices and no package-root Apache-2.0 licence text. Native LGPL review, browser/FFmpeg redistribution, offline/local-only and target-PC gates remain open (see [TS-02_HYPERFRAMES_REGISTRY_ARCHIVE_AUDIT.md](./TS-02_HYPERFRAMES_REGISTRY_ARCHIVE_AUDIT.md)).
5. Validate the optional Stable-ts script/audio word aligner on real English and Bangla narration; audit exact CPU PyTorch/torchaudio wheels; evolve the deterministic narration-line-to-Film builder toward semantic script/shot planning, then render and review a 20–30 second sequence on the target PC (see [CINEMATIC_SKILL_AUDIT.md](./CINEMATIC_SKILL_AUDIT.md)).
6. Design the script-first Auto Caption pipeline and multilingual caption acceptance matrix.
7. Define advanced animation/render quality acceptance criteria and integrate them into the Auto Produce production graph.
8. Design Sound & Voice System contracts and the smallest testable vertical slices.
9. Define the Auto Produce production-plan schema and end-to-end acceptance fixture.
10. Continue the active Production Director → visual-production integration in small, dependency-reviewed slices; maintain VXP-00.3/00.4 traceability in the same PRs rather than treating the deferred historical inventory as a blocker.
11. After the core automatic video-generation workflow and its visual/animation/rendering acceptance priorities, schedule VXP-14 as the final deferred workstream; do not advance Bengali TTS ahead of those priorities.

Do not divert into unrelated feature work while VXP-00 traceability and the next dependency decision are unresolved. The explicitly prioritized Production Director → visual-production integration is the active VXP-10 continuation; keep its source, tests and traceability synchronized. The historical 29-system transcription remains deferred unless the product owner reopens it.

**Sequence update (2026-12-05).** Owner-approved order after the VXP-00.4/00.5 close-out: Phase B — Auto Produce script-first captions (VXP-02.6, 02.9, 10.15; SRT/VTT sidecars, no project schema change; burn-in only after FFmpeg libass and Bengali-font verification). Further candidates, each needing its own approval, in priority order: one target-PC Auto Produce benchmark record (§18.6 form); documentary content-class and unknown-licence flags in the sidecar manifest (D-27, D-36); optional BGM bed with opt-in ducking; TS-07 map-data survey; capability-routing contract for the five permanent visual dimensions (CR-0.4-01); character library decision (UD-38). D3–D5 remain proposals.

## 10. Channel and visual production profile catalogue

The 14 planned channel profiles and their creative rules, preferred visual treatments, factual safeguards, and acceptance mapping are maintained in [CHANNEL_VISUAL_PRODUCTION_PROFILES.md](./CHANNEL_VISUAL_PRODUCTION_PROFILES.md). This catalogue is part of the planning baseline; it does not claim that all listed engines are implemented. One Universal Visual Production Engine and shared specialized engines serve all profiles.

**Profile coverage:** Quasivanta; Veltracis; Sizzjin; Drowsehaven; Rihvaya; Niq Exposed; Deep Ocean Creatures; Crime Documentary; Educational Explainer; Inventions & Discoveries; Cartoon & Animated Stories; Biography & Famous Personalities; Animals & Wildlife; Science & Discovery.

## 11. Source documents and provenance

- VOXORA_MASTER_SPECIFICATION_REV_0.3.md — original consolidated architecture and roadmap.
- VOXORA_MASTER_SPECIFICATION_REV_0.4.md — current-state overlay; includes TS-01 completion, AI Production Director direction and TS-02 candidate research.
- VOXORA_MASTER_SPECIFICATION_PROMPT.docx — original product requirements.
- Rev 0.4 file provenance (name, SHA-256, size, the duplicate §24 numbering and its draft status) is recorded in [CHANGE_REQUESTS.md](./CHANGE_REQUESTS.md); the specification itself is not committed to the repository.
- GitHub PRs #80–#112 — implementation and documentation evidence in Section 5.
- TS-02 benchmark workspace: D:\Voxora-TS02-Benchmark — isolated user-run framework evaluation.

**Authority rule:** this file organizes delivery; the recovered Master Specification remains the source for original requirements. If a conflict is found, record it and resolve it with the user rather than silently changing either source.


### TS-02 font-notice closure follow-up — 2026-11-27

The exact 18 Fontsource package versions and SHA-512 integrity pins from the immutable HyperFrames v0.9.46 `bun.lock` are now recorded in [TS-02_HYPERFRAMES_FONT_NOTICE_CLOSURE.md](./TS-02_HYPERFRAMES_FONT_NOTICE_CLOSURE.md). The supplied published CLI archive contains embedded data for 18 families but only 3 matching per-family OFL notices; 15 notices are absent, and the package-root Apache-2.0 text is absent. The archive inspection did not retain the identities of the three notices, so no family-level coverage is inferred. This is a documentation-only audit increment: no framework selected, no runtime integration, and the font redistribution gate remains BLOCKED. The detailed record defines the exact-package hash, notice mapping, corrected-archive and CI acceptance requirements.


**Subject-driven procedural visual fallback (merged as PR #165, `98ace16`; CI not independently verified):** The exact Director `visual_subject` is now preserved through the Auto Produce handoff. Voyager/space-probe subjects select a dedicated animated illustrative probe schematic in the no-verified-still fallback, rather than a generic abstract motif. This is a narrow fallback treatment; it remains labelled ILLUSTRATIVE and is not archival evidence, photo recognition, or complete VXP-10.


**Opt-in Commons still-image acquisition foundation (PR #166 merged; CI VERIFIED):** Adds consent-gated Wikimedia Commons file search/import with conservative reusable-licence filtering and source/creator/credit/licence provenance in the existing Visual Asset Library. Search and download require explicit network consent; the full script and narration audio are not uploaded.

**Auto Produce Commons integration (merged as PR #167, `3192a20`; CI not independently verified):** Adds a disabled-by-default UI consent control and confirmation, then consults Commons only after no suitable verified local asset exists. Search uses a short Director subject phrase; a still is imported only when its file title/description supports that exact subject (or multiple narration terms when no exact subject hint exists). Unmatched results preserve existing generation/procedural fallback. Still-image only; source relevance is not factual verification and target-PC acceptance remains open.

**Per-shot visual attribution manifest (merged as PR #168, `931d6b0`; CI not independently verified):** Auto Produce emits a sibling `*.visual-sources.json` file when an approved Director visual resolution is used. It records the plan/script fingerprint/profile and per-shot selected/generated asset identity, content hash, source, licence, attribution, source page and available creator/credit/licence metadata. It omits local file paths and unresolved shots, refuses to overwrite an existing manifest, and atomically publishes the JSON after the MP4 render validates. This is provenance evidence, not legal clearance or factual verification; Windows/Ubuntu CI and target-PC verification are pending.


**VXP-06 layered parallax foundation (merged as PR #170, `e7ce25f`; CI VERIFIED on Ubuntu and Windows):** Adds a reusable adapter that maps explicit foreground/midground/background depth values onto the existing SceneMotion + MotionRasterRenderer pipeline. It produces relative layer motion over a shared camera pan and is covered by pixel-level frame-render tests. This requires pre-separated image layers (normally transparent PNGs); it does not automatically segment a single photo, estimate depth, or yet integrate with the Auto Produce Film workflow. CI and target-PC acceptance are pending.


## VXP-06 / VXP-10 layered parallax integration status

- PR #170 merged the reusable depth-aware parallax motion adapter (CI VERIFIED).
- PR #171 merged the Film-builder integration: explicitly supplied transparent foreground/midground/background layers now use the shared Director camera pan and per-layer depth tracks while preserving narration timing (CI VERIFIED; target-PC render acceptance NOT STARTED).
- PR #172 (merged `9c1d0fe`; CI not independently verified) adds deterministic discovery of pre-authored groups in the existing VisualAssetCatalog. Each member must declare `metadata.visual_layer_group` with group ID, role, normalized bounds, depth and layer order; the complete group must pass provenance, profile, content-hash, PNG/alpha and geometry checks before Auto Produce attaches it.
- Incomplete groups are not treated as standalone stills. If no complete eligible group exists, existing verified single-still selection and procedural fallback remain available.
- No automatic image segmentation, depth estimation, alpha-mask generation, AI image inference, network request or new asset registry is introduced. Flattened stills are never misrepresented as separated depth layers.
- Layered attribution records retain each member's source/licence/credit metadata while omitting local paths. CI and target-PC render acceptance for this follow-up are pending.
