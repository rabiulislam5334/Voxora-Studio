# VXP-10.5 — Per-shot Visual Selection, Acquisition and Generation

**Status:** IMPLEMENTED (bounded coordinator); CI VERIFIED — PR #119 exact head `d443e3f7460fd3c4841c3d3b2258731c8bdcf48b` passed Windows + Ubuntu in workflow run `44881869648`; PC verification NOT STARTED.

## Purpose

Resolve each approved Production Director shot to a suitable visual without requiring manual per-shot asset assignment. Reuse the existing Visual Asset Library and Visual Generation Runtime. This is a VXP-10.5 implementation slice, not a new roadmap phase or a new asset/provider system.

## Current flow

1. Validate the DirectorPlan, exact script SHA-256 fingerprint, the exact NarrationSource and ordered narration-unit coverage, active profile ID/style family, explicit approval, and one-to-one scene/shot references.
2. Load the existing local VisualAssetCatalog.
3. Rank assets deterministically using exact keyword/tag overlap, intent/style tags and source-pixel suitability for the requested output dimensions/aspect ratio. A higher-resolution source wins when semantic relevance is otherwise equal. An asset is eligible only when its content hash verifies, its path resolves safely inside the library, its optional profile restriction allows the active profile, and provenance indicates a user import, generated asset, or a declared licence.
4. Select the highest-scoring asset, with asset ID as a deterministic tie-breaker.
5. If no suitable local asset exists, generation is attempted only when the host injects a VisualGenerationRuntime and names one exact provider ID. The same VisualAssetLibrary must be used by both.
6. Forward network and API-key consent explicitly; both default to false. The existing runtime stages, validates and imports provider output.
7. Return one typed result per shot: selected, generated, or unresolved, with asset ID/path, provenance/provider and diagnostics.

## Safety and product boundaries

- Director prompts must be explicitly approved before resolution.
- The supplied script, Director timing and narration are not rewritten.
- Local asset matching is deterministic and content-based; it is not embedding search, pixel-level image-quality assessment or factual verification.
- Resolution ranking estimates how much source pixel area remains after the output-aspect-ratio crop. It prefers sharper sources but cannot make a low-resolution source sharp, identify blur/compression artifacts, or prove that the visual depicts the narration. If all eligible assets are small, the best available asset may still require upscaling.
- A matching tag does not prove that an image depicts the factual subject accurately. Documentary/evidence assets still require source and claim review.
- User-upload provenance is accepted as owner-supplied. Other imported sources require a declared licence. Missing/unsafe/hash-mismatched assets are skipped.
- Generated images are recorded as generated assets. Model and output rights still require review; generation is not a licence clearance.
- No stock-media website, remote search, hidden upload, cloud provider discovery or paid API is contacted.
- No project scene binding is applied here. The existing preview/apply binding workflow remains the explicit persistence boundary.
- If no eligible asset/provider is available, the shot is returned as unresolved with an actionable diagnostic. Downstream production must use a profile-compatible procedural fallback or report the gap; it must not claim that a visual exists.
- This slice resolves still images only. It does not claim video-footage acquisition, map/chart rendering, 2D character animation, 2.5D, 3D, 4D/time-based 3D, or Hybrid production is complete. Those remain permanent first-class product capabilities and require their respective adapters.

## Reused systems

- `app/universal/production_director.py`
- `app/universal/asset_library.py` and `visual_assets.py`
- `app/universal/visual_generation.py` and `visual_generation_runtime.py`
- Existing generated-image provenance and content-addressed import

No duplicate registry, downloader, generation runtime or renderer is introduced.

## Acceptance in this slice

- Reject stale script/profile and unapproved plans.
- Reject incomplete/duplicate scene-to-shot mappings.
- Prefer a verified local asset over invoking a generator.
- Skip assets without acceptable provenance, profile compatibility or verified bytes.
- Generate one still per unmatched shot only through the explicitly selected injected provider.
- Preserve explicit network/API-key consent and report generation failures as unresolved.
- Keep every result associated with its exact Director shot and scene.

## Remaining work

This does not complete all of VXP-10.5 or VXP-10. The coordinator is now consumed by the supplied-script/supplied-narration Auto Produce service when the caller explicitly supplies the active ChannelProfile and existing VisualAssetLibrary. Selected/generated stills are staged into the temporary Cinematic Skill project and rendered as `Print` items; unresolved shots keep the deterministic card fallback. This does not wire the service into the Produce UI or Render Orchestrator, persist Project scene bindings, or add semantic image ranking, documentary source research, stock-media acquisition, cache/retry orchestration, per-shot regeneration UI or visual-quality QC. Real local Stable Diffusion.cpp inference, model licensing, resource use and quality on the target Windows PC remain unverified. CI and PC verification must be reported separately.


## Auto Produce still-image rendering bridge (bounded implementation slice)

- `CinematicSkillAutoProduceWorkflow.run` accepts the existing active `ChannelProfile` and `VisualAssetLibrary` as an optional pair. Supplying only one is rejected.
- After the existing approved-plan/script/profile/narration checks, the workflow calls the existing `resolve_director_plan_visuals` coordinator. Network and API-key consent remain false by default; a generation provider is used only when explicitly injected and selected.
- The resolution must match the exact Director plan ID, source fingerprint, profile ID, and ordered shot IDs. Selected/generated local paths are attached to their matching `CinematicSkillShot`; unresolved shots remain on the prior card/title fallback.
- `CinematicSkillFilmBuilder` stages each image into the temporary project workspace, bounds the staged raster to 2200 px per side and 100 MiB input, writes local photo metadata, and emits the existing Cinematic Skill `Print` item. It does not modify the source asset or persist Project bindings.
- The Director handoff now expands a Director shot across each of its narration units, preserving the shot ID for exact visual-result mapping.
- This is a still-image rendering slice only. It does not complete stock footage, semantic/factual verification, animation, 2.5D, 3D, 4D/time-based 3D, Hybrid, full Auto Produce UI, or target-PC acceptance.


## Exact script-subject ranking follow-up (PR #164 candidate)

The Director's curated `visual_subject` hint is now used as a high-priority signal during local asset ranking. A verified, rights-eligible asset whose declared tags or subject/keyword/description/prompt metadata contains the exact phrase receives a deterministic subject-match bonus above generic narration-token overlap. The same exact subject is included in the optional generation request metadata for provider-side traceability. This remains metadata matching, not image-content recognition or factual verification; documentary claims still require source review.


## Opt-in Wikimedia Commons acquisition foundation (PR #166 merged; CI VERIFIED)

- Adds a helper around the public Wikimedia Commons MediaWiki Action API: search namespace 6 (files), request image URLs/dimensions and machine-readable licence metadata, then import a selected still through the existing content-addressed VisualAssetLibrary.
- Search and download both require explicit `allow_network=True`; the default path performs no network request. No full script or narration audio is uploaded.
- Accepts only Public Domain, CC0, CC BY and CC BY-SA version labels; rejects NC/ND, unknown/missing licences, and CC BY/CC BY-SA results without attribution. The individual file page and applicable licence terms still require review.
- Restricts media downloads to HTTPS Wikimedia Commons hosts, bounds API/image response sizes, validates downloaded bytes through the existing local image importer, and stores creator, credit, licence URL, usage terms, file page and original media URL in asset provenance.

## Auto Produce integration (current branch)

- The Auto Produce UI exposes a disabled-by-default opt-in control and a second explicit confirmation before any Commons request/download.
- Only a short Director visual-subject phrase (or a bounded narration-term query when no subject hint exists) is sent to Commons; the full script and narration audio remain local.
- Commons is consulted only after no suitable verified local asset exists. A result is imported only when its file title/description contains the exact Director subject phrase; shots without a subject require multiple narration-token matches.
- Unmatched or unavailable Commons results preserve the existing local-generation/procedural fallback. Imported assets remain in the shared VisualAssetLibrary with licence and attribution provenance.
- This is still-image acquisition, not video-footage acquisition or pixel-level factual verification. Documentary sources must be reviewed before publication; target-PC acceptance remains separate from CI.


## Per-shot visual attribution manifest (current branch)

- When an approved Director visual resolution is used, Auto Produce writes a sibling `<output>.visual-sources.json` file after the MP4 passes its existing render/mux validation.
- The manifest records the plan/script fingerprint/profile and each selected/generated shot's asset ID, content hash, source, licence, attribution, source page, creator, credit, licence URL and available Commons usage metadata.
- Unresolved shots are omitted because no asset was used; the Director plan/shot list remains available in the production diagnostics. Local filesystem paths and narration/script text are not copied into the manifest.
- The manifest is serialized deterministically, written to a temporary file, flushed and atomically published. Existing manifest files are never overwritten.
- This is an attribution/provenance record, not a legal determination or factual verification. Users must still review source terms and documentary claims before publication.


## Director still-image camera choreography (PR candidate)

- The existing `build_director_shot_motion` adapter now produces an intent-specific establish → motivated middle move → settle path using three eased keyframes per camera track when the shot has at least three frames. Two-frame shots retain a safe start/end path.
- The middle beat responds to the Director's explicit action cues: route/date cues motivate a horizontal pass; evidence-detail cues motivate a vertical pass; establishing/atmospheric cues motivate a diagonal reveal; push cues strengthen the focal move.
- The handoff, existing `SceneMotion` contract, Film camera spline, source still, and supplied-narration timing remain unchanged. No new renderer, dependency, asset system, or network request is introduced.
- This is controlled 2D camera movement over one still image. It is not depth-aware 2.5D parallax, generated video, pixel-level subject tracking, or character animation. Those capabilities remain separate first-class work.
- CI and target-Windows-PC visual acceptance are pending for this candidate.


## Automatic pre-authored layer-group discovery (active follow-up)

The existing per-shot resolver now checks the same VisualAssetCatalog for a complete, explicitly authored layer group before selecting a standalone still. No second registry is introduced.

### Asset metadata contract

Each member declares this object in `VisualAsset.metadata`:

```json
{
  "visual_layer_group": {
    "group_id": "voyager-1-shot-01",
    "role": "background",
    "depth": 0.0,
    "layer_order": 0,
    "bounds": {
      "x": 0.05,
      "y": 0.05,
      "width": 0.9,
      "height": 0.9
    }
  }
}
```

- `role` is `background`, `midground` or `foreground`.
- `depth` is normalized from 0 (background) to 1 (foreground).
- `bounds` are normalized to the 3200×1800 Film composition canvas.
- A complete group contains exactly one background, at least one foreground, unique non-negative layer orders, and at least two distinct depths. Background depth must be behind foreground depth.
- Every member must be rights/provenance eligible, allowed for the active profile, content-hash verified and safely resolvable. Every member is PNG; non-background members must have an alpha-capable PNG IHDR.
- Groups are ranked deterministically using the existing Director subject, narration keyword, intent and profile-style signals. The selected group is passed as typed `CinematicSkillVisualLayer` values to the Film builder.
- The manifest records source, licence and attribution for every member and does not expose local file paths.

This is discovery of existing pre-separated artwork, not automatic segmentation, depth estimation, alpha-mask creation or pixel-level subject verification. Invalid/incomplete groups are excluded as a unit; the existing standalone still and procedural fallback paths remain unchanged. Target-PC Skia rendering and performance remain NOT VERIFIED.

## Scene backing plate (Auto Produce blank/washed-out frame fix)

**Symptom.** Auto Produce failed the final-MP4 QC at ~80% with "sustained blank or
washed-out frames ... part of the timeline has no scene visual" while some Director
shots used the labelled procedural fallback.

**Root cause.** Only `ProceduralScene` drew its own opaque backdrop. Stills (`Print`),
cards, titles and counters sat directly on the look's board, which for the default
`studio` look is bright and colourless. At each procedural -> still camera cut the
Print drop-in starts at alpha 0, so the first frames were bare board (luma ~153,
saturation ~5), and desaturated stills left the whole scene light and low-saturation.
Intermediate renders were not at fault; the QC detector was correct.

**Fix.** `engine.ScenePlate` is an opaque navy plate (same size/colour as the
procedural backdrop, z below all scene items). `CinematicSkillFilmBuilder` adds one
for every non-procedural scene over its full interval (`span_start` to `span_end`,
which already covers lead-in silence and pauses). Every timeline interval now has an
opaque scene backdrop regardless of look. Visual QC thresholds are unchanged.

**Verification.** `tests/test_cinematic_skill_scene_backing_plate.py` (real Skia
engine + real FFmpeg QC on an encoded clip). Linux/CI-style verification only; a real
Windows Auto Produce render is still required before this is marked PC VERIFIED.


## Real video-footage vertical slice (PR #185 merged)

**Status:** IMPLEMENTED; CI VERIFIED on Ubuntu + Windows (workflow run `48259007282`); target-PC verification NOT STARTED.

### What it does

- `VisualAssetLibrary.import_video_file` imports one local `.mp4/.mov/.webm/.mkv` into the **same** content-addressed catalog (`kind="video"`). The staged copy is validated by `app/universal/video_assets.py` using FFprobe plus a one-frame FFmpeg decode: container matches extension, a video stream exists, bounded duration (1–600 s), dimensions (width 320–3840, height ≤ 2160), frame rate (≤ 120), file size (≤ 500 MiB), SHA-256, symlink and path-traversal rules. Duration, fps, codec and audio presence are stored in `VisualAsset.metadata`; licence, creator, attribution and source page stay in `AssetProvenance`. No new registry or persisted structure: `kind`/`metadata` are existing free-form fields.
- `resolve_director_plan_visuals` accepts optional `shot_durations`. A clip is considered only when the caller supplies measured timing for that shot, the shot is not `CHARACTER_ACTION`, the asset is rights-eligible under the existing rule, **its provenance is not `generated:`** (generated video is never presented as real footage), and its stored duration covers the whole shot. Ranking reuses the existing subject/keyword/intent scoring; a clip wins ties with a still. Result: `ShotVisualResolution.media_kind == "video"`. Video assets are excluded from still ranking.
- Auto Produce measures each Director shot's span with the Film builder's own rule (`director_shot_spans`), renders the Film as before (the clip shot keeps its profile fallback visual), then `composite_video_footage` replaces exactly that frame span with the clip using FFmpeg (cover-scale + crop to the output size, trimmed to the shot's frame count, clip audio dropped). Supplied narration remains the timing master and is muxed by the existing muxer. FFmpeg stays the assembly backbone; no new renderer.
- The existing per-shot attribution manifest records the clip's media type, dimensions, source, licence and attribution unchanged.

### Policies and limits

- A clip is never looped, slowed or frozen; a shorter clip is not selected and the shot keeps its still/procedural fallback.
- Clips play from their first frame; no in-point selection, motion tracking, colour matching, transitions or caption overlay on footage shots.
- The Film's own overlays on a clip shot (captions burned by the Film, if any) are replaced by the clip; sidecar captions are unaffected.
- PR #186 adds the separate opt-in Commons video search/download path described below; the #185 local-video slice itself does not perform network acquisition.
- A matching tag does not prove a clip depicts the claimed subject; user-supplied licence metadata is not verified.
- Rotated phone video: stored dimensions are the coded size; the cover-scale step is dimension-agnostic, but rotation metadata handling was not tested.
- 2D/2.5D/3D/4D/Hybrid are not changed; this is a real-footage path usable inside later hybrid scenes.
- Target-PC performance (i5-8250U, 8 GB) is unmeasured. Compositing re-encodes the full film once (libx264, CRF 18, preset fast).

## Automatic Wikimedia Commons video-footage acquisition (PR #186 merged as `1b2fcd8`)

**Status:** IMPLEMENTED; CI VERIFIED on Ubuntu + Windows (workflow run `48262396656`); target-PC verification NOT STARTED.

### Acquisition path

- Reuses the existing `WikimediaCommonsAcquirer`; no second provider registry, downloader framework or asset catalog is introduced.
- Search is disabled unless the existing explicit Commons opt-in is enabled. Only the Director's short visual-subject phrase (or bounded narration terms) is sent; the script and narration audio remain local.
- Search requests file URL, size, MIME/media type and extmetadata. It filters to supported `.webm/.ogv/.mp4/.mov/.mkv` video containers, a maximum reported size of 500 MiB, and Public Domain, CC0, CC BY or CC BY-SA metadata. CC BY-family results require attribution. NC, ND, unknown and missing licences are rejected.
- Candidate title/description must contain the Director's exact subject phrase, or at least two narration terms when no subject exists. Metadata relevance is not factual verification.
- Video bytes are streamed to a temporary file in bounded chunks, constrained to 500 MiB, and restricted to HTTPS Wikimedia Commons media hosts. The downloaded bytes must match the API-reported SHA-1; the exact staged bytes are then validated through the existing FFprobe + FFmpeg video validator before import into the shared content-addressed library. The validator also enforces the measured shot minimum duration (1–600 seconds).
- When Commons acquisition is explicitly enabled, Auto Produce calculates shot spans even if no local video asset exists. The Director tries a suitable real video clip before still-image fallback; CHARACTER_ACTION shots remain on their dedicated path. The existing FFmpeg compositor inserts the clip at the exact shot span and drops clip audio, preserving supplied narration as the timing master.
- Attribution and licence metadata remain in the shared VisualAsset provenance and the existing visual-source manifest.

### Boundaries

- This adds one keyless, free Commons video source adapter; it does not imply complete coverage of all Internet stock libraries or guaranteed footage for every shot.
- Search relevance does not prove factual accuracy; individual file pages, licences and documentary claims still require review.
- Pexels is not used as a dependency: its official API page currently reports new API-key issuance is paused.
- If no suitable licensed clip is found or validation fails, the existing still-image/procedural fallback remains in effect; no placeholder is represented as genuine footage.
- No paid API, account key, hidden upload, cloud generation or new runtime dependency is introduced.
- CI and target-Windows-PC acceptance are separate; do not mark PC VERIFIED until a real Auto Produce run is reviewed.



## Output-resolution-aware source ranking (VXP-10.5 quality refinement)

**Status:** IMPLEMENTED on branch `fix/visual-asset-resolution-ranking`; CI PENDING; target-PC visual acceptance NOT STARTED.

The existing local image/video ranking now adds a bounded resolution suitability bonus after semantic eligibility and relevance scoring. It uses the stored asset dimensions and the actual Auto Produce output dimensions, estimates retained pixels after a cover-crop to the output aspect ratio, and prefers a higher-resolution source when semantic relevance is otherwise equal. Exact script-subject relevance remains stronger than this quality bonus.

This is a ranking improvement only. It does not sharpen or upscale media, inspect blur/compression, recognize image contents, guarantee a high-resolution match, or replace the need for genuine footage and animated scene production. Existing fallback and provenance rules remain unchanged.


## Output-resolution-aware source ranking (VXP-10.5 quality refinement)

**Status:** IN PROGRESS on branch `fix/visual-asset-resolution-ranking`; CI PENDING; target-PC visual acceptance NOT STARTED.

The existing per-shot local image/video ranking adds a bounded source-pixel suitability score using stored asset dimensions, the requested Auto Produce output dimensions and the aspect-ratio crop retention. A sharper eligible source is preferred when semantic relevance is otherwise equal; exact script-subject relevance remains stronger.

This score does not sharpen media, detect blur/compression, recognize image contents, or guarantee that a high-resolution match exists. It changes selection only; provenance, consent and unresolved-shot fallback behavior remain unchanged.
