# VXP-10.3 — Supplied Script + Narration Auto Produce Vertical Slice

## Delivered in this change

- A single orchestration service accepts a complete script, an already-generated narration audio file, language, project workspace and MP4 destination.
- FFmpeg probes the supplied file and the workflow refuses inputs without a readable audio stream and finite duration.
- The optional local Stable-ts adapter aligns the exact supplied script to the audio. Existing strict line/word validation remains in force; uncertain or mismatched alignment fails instead of inventing timestamps.
- The existing Cinematic Skill Film builder turns measured narration lines into a timed Film. The procedural-fallback follow-up replaces the default no-plan text-card output with animated abstract scenes; approved Director shots use verified stills when available and an explicitly labelled procedural visual when acquisition is unresolved.
- The existing single-worker Cinematic Skill renderer renders frames and encodes H.264.
- A dedicated FFmpeg mux adapter adds the supplied narration as AAC, preserves its spoken samples, and pads only the final frame-quantization tail when needed.
- Temporary alignment and mux artifacts are cleaned up. Output is not overwritten. Cancellation and progress are propagated.
- Final visual QC runs on the temporary MP4 before the final `os.replace`: sustained black frames and sustained blank/washed-out frames reject the render (freezes are advisory). A rejected render publishes nothing and leaves any earlier output untouched.

## Scene coverage, motif variety and washed-out-frame QC

Regression render `test3.mp4` showed 12.0 s (27%) of blank, washed-out board frames in 9 runs (longest 2.0 s) that the previous black/freeze QC passed. The implementation below is what changed; every number comes from the real Skia engine or the supplied render.

### Film builder (`app/universal/cinematic_skill_builder.py`)

- **Coverage through pauses.** A scene owns the timeline from its own start until the next line starts (or the film ends): `span_end = max(line.end, next_line.start)`. The first scene starts at `t = 0`, so lead-in silence is covered. Narration pauses and trailing silence no longer expose the board. Cards, stills, counters and frames hold through the pause as well; word-level emphasis items keep their own window.
- **Camera hold.** After a scene's arrival (or Director motion) keys, the builder adds a hold key at `span_end - 1/fps` with the final pose, and a `t = 0` key when there is lead-in silence. The monotone camera spline therefore stays on the scene instead of gliding toward a scene that has not started. Scene-to-scene changes remain hard cuts.
- **Spacing.** `SCENE_SPACING = 6000` world units (was 3600). Procedural backdrops are 5400 × 3000 units, larger than any permitted view (zoom ≥ 0.70 plus pan/shake), and 6000 keeps a neighbouring scene out of frame.
- **Motif and accent selection.** `select_procedural_motif(theme, text, index, previous, subject)` ranks the Director intent's candidate motifs (orbit, route, network, bars, rings, wave) by keyword hits in the spoken line, rotates by a stable hash when there are no hits, and picks one of three coherent navy accent palettes. A curated exact subject such as Voyager 1/2 or spacecraft selects a dedicated animated spacecraft schematic, preserving subject continuity across its narration units. The Director intent still bounds generic choices. These remain illustrative graphics, not factual data or semantic image recognition.
- **Script-derived label.** `derive_scene_label` takes the line's opening words (leading stopwords dropped, at most 6 words / 38 characters). It returns an empty label for blank or non-Latin text because the fallback font has no such glyphs. An explicit shot `subject` still wins; the Director handoff now passes the excerpt instead of the generic `shot_type` (kept only as a fallback).

### Engine (`app/universal/cinematic_skill/engine.py`)

`ProceduralScene` has an enlarged opaque backdrop (`HALF_W, HALF_H = 2700, 1500`), six motif renderers, three accent palettes and a typed-on label. `motif=None` falls back to the previous theme mapping, so existing callers still render.

### QC (`app/audio/visual_qc.py`) and mux gate (`cinematic_skill_auto_produce.py`)

- `inspect_visual_anomalies` adds `fps=5,signalstats,metadata=mode=print:file=-` to the existing `blackdetect`/`freezedetect` chain (one decode pass; `detect_washed_out=False` skips it). `VisualAnomalyInfo` gains `washed_out_intervals`, `max_washed_out_duration_s` and `washed_out_spans` with zero defaults, so existing callers and fakes are unaffected.
- A sample is washed out when its 10th-percentile luma (`YLOW`) is at least 100 **and** mean saturation (`SATAVG`) is at most 3.0. Consecutive samples form a span.
- The muxer rejects output when the longest span exceeds 0.75 s (`MAX_WASHED_OUT_SECONDS`, the same limit as black). The error lists the longest duration and up to four time ranges. The check runs on the temporary file, so on rejection the temp file is removed, no destination is created, and the existing destination protection (refusal to overwrite) is unchanged.
- Calibration: on `test3.mp4` the rule finds all 9 runs (12.0 s, longest 2.0 s) with 0 black and 0 freeze intervals; no content frame exceeded `YLOW` 98. Dark navy, mid-grey, saturated bright, pure black and high-contrast black/white clips are not flagged. Calibration data is stored in `tests/fixtures/test3_signalstats_5fps.csv`.

### Measured effect (real Skia engine, synthetic test3-like script, `studio` look)

| Case | Before | After |
|---|---|---|
| Default no-plan path, 241 sampled instants | 118 washed out (49%) | 0 |
| Director path with realistic pauses and lead-in | 8.0 s washed out | 0 |
| Director path, contiguous lines | 0 | 0 |

### Known limitations

- Scene transitions are hard cuts; motifs are generic abstract graphics, not script-specific illustrations, and several scenes with the same motif look alike.
- The engine's 2.2 s global fade-out to black can itself exceed the 0.75 s black gate depending on the final scene. This is pre-existing (observed on `origin/main` as well) and unchanged here.
- The washed-out rule would also flag a plain light slide with no dark content; Film output is not expected to contain one. A single run shorter than 0.75 s (for example test3's 0.6 s run) does not trigger rejection.
- Detection is pixel statistics, not semantic QC: it does not detect wrong, repeated-but-valid or missing-provenance visuals.
- Non-Latin scripts get no on-screen label.

## Deliberate scope limits

- This is the first executable voice-led vertical slice, not the finished AI Production Director.
- The initial VXP-10.3 Film builder used deterministic explainer cards. The procedural-fallback follow-up adds reusable abstract motion graphics, but these are not real geographic maps, verified documents, archival evidence, semantic image generation, Stickman/character rigs, or per-shot engine selection.
- This slice does not add BGM/SFX mixing, captions, UI controls, or automatic project-scene persistence.
- Stable-ts, Skia and NumPy remain optional. No paid API, account, subscription or mandatory cloud upload is introduced.
- FFmpeg muxing currently attaches the supplied narration only. Existing multitrack sound-design work remains a separate integration step.

## Acceptance and validation

- Unit tests cover orchestration handoff, audio-stream rejection, exact input preservation, FFmpeg mux arguments, final stream checks, temporary-file cleanup, procedural default scenes and unresolved-asset fallback routing.
- Regression tests for the coverage/QC slice: `tests/test_cinematic_skill_scene_coverage.py` (timeline coverage through pauses and lead-in, camera hold, spacing, motif variety, label derivation; fake engine, runs in CI), `tests/test_visual_qc.py` (threshold boundaries, the test3 calibration fixture, real-FFmpeg clips; an optional end-to-end check runs when `VOXORA_TEST3_MP4` points at the regression render), the mux tests in `tests/test_cinematic_skill_auto_produce.py` (rejection, no destination or temp left behind, earlier output untouched, no overwrite), and `tests/test_cinematic_skill_scene_render_regression.py` (real Skia frames on the light `studio` board). The last file requires the optional skia-python/numpy runtime and is skipped in environments without it, including the current CI workflow.
- These tests use injected fake alignment/rendering components. They do not prove actual Stable-ts accuracy, real Skia rendering, Windows performance, or English/Bengali model quality.
- Required next gates: Windows + Ubuntu CI for this PR; then a real 30–60 second English audio render on the user's Windows PC. Bengali alignment must be benchmarked separately before claiming support quality.
- The first target-PC acceptance must confirm final MP4 has H.264 video + AAC narration, correct duration, no silent/missing voice, and no manually assigned scene assets.


## Script-subject-driven procedural visuals (PR candidate)

- The approved Director's exact `visual_subject` now reaches the Film fallback instead of being replaced by a generic line excerpt.
- Voyager 1/2, spacecraft, space probe and interstellar probe subjects select a dedicated animated deep-space probe schematic rather than a generic orbit/network/wave motif.
- The schematic uses a simplified high-gain dish, equipment bus, instrument boom and RTG cues, with restrained motion. It is explicitly labelled ILLUSTRATIVE; it is not a scale-accurate reconstruction or documentary evidence.
- This is a narrow script-specific fallback improvement. It does not add photo recognition, web search, real footage acquisition, character animation, or complete VXP-10.
