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
- The engine's 2.2 s global fade-out to black exceeded the 0.75 s black gate in real renders (observed on `origin/main` and, after #162, on a real 720p render). The edge-fade rule in "Script-content scenes" below resolves this without exempting interior black.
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


### Failure-only visual-QC diagnostics

When final mux QC rejects sustained blank/washed-out frames, Auto Produce now writes a compact, local-only evidence bundle under `<project_dir>/diagnostics/auto-produce/visual-qc-failure-*/` before cleaning its temporary workspace. The bundle contains the silent H.264 video stream (the muxer copies this stream unchanged), up to three JPEG samples per reported interval (up to four intervals), and `visual-qc-report.json` with exact interval/sample timestamps and QC measurements. Narration audio is deliberately not copied into the diagnostic bundle. Successful renders and failures unrelated to washed-out-frame QC do not create these bundles. This is diagnostic retention only; it does not relax the visual-QC gate or publish a rejected MP4 as a finished output.

## Script-subject-driven procedural visuals (PR candidate)

- The approved Director's exact `visual_subject` now reaches the Film fallback instead of being replaced by a generic line excerpt.
- Voyager 1/2, spacecraft, space probe and interstellar probe subjects select a dedicated animated deep-space probe schematic rather than a generic orbit/network/wave motif.
- The schematic uses a simplified high-gain dish, equipment bus, instrument boom and RTG cues, with restrained motion. It is explicitly labelled ILLUSTRATIVE; it is not a scale-accurate reconstruction or documentary evidence.
- This is a narrow script-specific fallback improvement. It does not add photo recognition, web search, real footage acquisition, character animation, or complete VXP-10.

## Script-content scenes (VXP-10.13 first slice)

Branch `feat/vxp10-script-specific-scene-rendering`. CI for the branch is pending and nothing here has been verified on the target Windows PC.

### Problem

When no verified still or layer group exists for a Director shot (the normal $0 case), the Film drew one of six generic abstract motifs. The Director's `map`/`timeline`/`diagram` intent only selected which abstract motif was drawn; the line's own years, numbers and names never reached the screen.

### Design

1. **`app/universal/script_scene_content.py`** (pure, deterministic, no dependencies). `extract_scene_content(text, intent=, subject=)` returns `None` or a layout plus items:
   - `timeline`: two or more distinct years or decades, shown chronologically with the line's own words as context (a single year becomes a non-counting stat).
   - `stats`: up to three quantities (digits, spelled-out numbers such as "one hundred sixty five", scales such as "2 billion", `%`/"percent", currency, rate units such as "miles per hour"), each with its unit or leading words as the label.
   - `compare`: two or three quantities with the identical unit phrase and a max/min ratio of at most 25, drawn as proportional bars. Different units, equal values or larger ratios fall back to `stats`.
   - `steps`: two or more clause-initial ordinal markers ("first", "then", "finally", "step N").
   - `terms` (diagram/evidence shots only) and `journey` (map shots only): named terms found by capitalisation. The Director's `visual_subject` becomes the hub only when it is spoken in the line.
   - Intent orders the preference: timeline shots prefer timeline then steps then stats; diagram shots prefer compare, steps, stats, terms; evidence shots prefer compare, stats, timeline, terms; other intents never produce `terms`/`journey`.
   - Not extracted: the pronoun "one", digits that are part of a name ("Voyager 2"), four-digit quantities followed by a unit ("1500 miles" is not a year), non-Latin text (the renderer's fonts have no such glyphs).
   - Every label and value is copied from the line. Nothing is looked up, inferred or invented.
2. **`engine.ScriptScene`** subclasses `ProceduralScene` (same 5400-unit backdrop, accents, ILLUSTRATIVE marker and spacing) and draws the six layouts with auto-fitted text and per-item reveal times. Numbers count up (never years), percent values draw a progress bar, bar heights are proportional to the supplied values.
3. **Builder routing** (`CinematicSkillFilmBuilder(script_scenes=True)`): the procedural branch uses `ScriptScene` when content is extracted, else the unchanged abstract motif. Camera keys, scene windows (hold through pauses, lead-in covered) and spacing are identical for both. Engines without `ScriptScene` and `script_scenes=False` keep the previous behaviour. `CinematicSkillShot.visual_subject` is a new defaulted field; the Director handoff forwards the exact `visual_subject`.
4. **Reveal timing.** An item appears at the measured start of its exact spoken token (`narration_doc.W`) when Stable-ts word alignment exists. Without it there is no interpolated word timing: items use an explicit, evenly spaced schedule inside the line.
5. **Black-frame gate** (`app/audio/visual_qc.py`, used by the existing mux gate before `os.replace`). `blackdetect` spans are now parsed with positions. A black span is exempt only when it is the Film's own fade: touching the start for at most 1.2 s (engine fade-in 0.9 s) or touching the end for at most 2.5 s (fade-out 2.2 s), and not covering the whole video. Interior black, longer edge black, a video black from start to end, or a result with fewer parsed spans than detected intervals are still rejected (the last case falls back to the strict original rule). Results without span positions keep the original rule.

### Real end-to-end evidence

Run in the development sandbox (not the target PC) through the real `CinematicSkillAutoProduceWorkflow`: a real `ProductionDirector` plan, handoff, `CinematicSkillFilmBuilder`, Skia renderer, FFmpeg and the supplied-narration mux. Input: a nine-line English script spoken by espeak-ng with 0.5 s lead-in, 0.6-1.4 s pauses and 1.2 s tail silence. Only the aligner was a test double (measured line times, word times estimated by character share), because Stable-ts and a Whisper model cannot run in the sandbox, and the asset library was empty so every shot used the procedural path.

Measured output of the final run (development sandbox CPU, Ubuntu, FFmpeg 6.1.1):

| Property | Value |
|---|---|
| Container / video | MP4, H.264 High, yuv420p, 1280x720, 24 fps CFR, 1299 frames |
| Audio | AAC LC, 22.05 kHz mono, 1167 packets |
| Duration | 54.125 s (supplied narration 54.12 s) |
| Size / bitrate | 58,359,626 bytes, about 8.6 Mbit/s |
| SHA-256 | `1ce75e7aa4426d51a7ec0e2e27c0351a6e520f10051b962fe771ac433ce1fff3` |
| Wall time | 553.7 s (about 2.3 fps rendered). A sandbox figure, not a PC benchmark |
| Audio fidelity | Supplied narration decoded and cross-correlated with the MP4 audio: peak at lag 0 samples, correlation 0.9998, 35 dB SNR (AAC-limited) |
| QC | washed-out frames 0, freeze 0, one black span 52.71-54.08 s (the closing fade, exempt), sustained black after the edge rule 0.0 s |

Scene routing for the nine lines: five script-specific scenes (stats "165 years", timeline 1846/1989, comparison Triton 2,700 vs Pluto 2,376 kilometers wide, three-step sequence, stats "1,200 miles per hour" and "9 times faster") and four abstract scenes (lines without extractable structure). An earlier 720p render of the same script exposed a unit-truncation bug ("1,200 miles" for "miles per hour"), which was fixed and covered by a regression test before this final run.

Not verified: Stable-ts word alignment (so reveal times in this run came from estimated word cues), Windows PC execution, PC speed, any CI result.

### Verification

- `tests/test_script_scene_content.py`: extraction rules, negatives, regressions (percent/currency kept, "The 2 planets", explicit steps, sentence-initial names, rate units), determinism and copy-only-from-the-line.
- `tests/test_cinematic_skill_script_scenes.py`: routing, intent gating, measured versus scheduled reveals, camera/window parity with the abstract fallback, compatibility switches.
- `tests/test_cinematic_skill_script_scene_render.py` (requires skia-python/numpy; skipped without them): every layout hidden before reveal, no clipping at the tightest camera zoom (1.22), proportional bar heights, count-up text captured from the renderer, no washed-out frames on the light `studio` board.
- `tests/test_visual_qc.py` and `tests/test_cinematic_skill_auto_produce.py`: edge-fade rules and mux acceptance/rejection, including real FFmpeg clips.
- The tests were mutation-checked: re-introducing each defect (and the two weak spots found while writing them) fails at least one test.

### Known limitations

- Extraction is lexical, English-only and Latin-script only; it is not semantic understanding and will miss or mis-segment unusual phrasing.
- `terms` and `journey` are mention-order schematics, not geographic maps or verified relationships. The vendored `GeoMap` needs prepared geodata and is not wired.
- Lines with no extractable structure, non-Latin scripts and atmospheric shots still receive abstract graphics, including a generic planet for lines such as "Neptune is the farthest planet from the Sun". This slice is 2D code-drawn infographics only; 2.5D, 3D, 4D and Hybrid capabilities are unchanged and not part of it.
- The Director's segmentation splits multi-sentence lines into per-sentence units. This was observed in the test harness (11 shots for 9 lines); whether the application's aligner is affected was not verified.
- Transitions are hard cuts. The render speed above is a sandbox CPU figure, not a Windows PC benchmark.
