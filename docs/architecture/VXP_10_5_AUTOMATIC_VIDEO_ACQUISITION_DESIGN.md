# VXP-10.5 — Automatic Video Acquisition Provider Audit & Design

**Status:** PROPOSED — provider audit and architecture design only. No runtime implementation is included in this document.
**Audit baseline:** `main` at `de822944d8eacf030003dfadc2368b74b29551bf` (2026-12-09).
**Roadmap mapping:** Existing VXP-10.5 (automatic visual selection/acquisition/generation per shot). This document creates no new VXP phase or subphase ID.

## 1. Product requirement

The normal user workflow remains:

**Script + supplied narration + channel profile → Auto Produce → finished synchronized MP4.**

The user must not have to search for, download, import, or assign footage. Local video import remains an optional power-user path, never a prerequisite.

The Production Director chooses the best treatment per shot. Real footage is preferred when a factual scene calls for genuine footage and a reusable source is available. Other shots may use the existing still-image path, 2D/2.5D motion, or future 3D/4D/Hybrid adapters. No still-image fallback may be represented as real footage.

Remote acquisition is a user-authorized capability. The user should grant network-media permission once in settings (and be able to revoke it); an ordinary Auto Produce run should not ask for per-shot manual selection. Search requests contain only concise shot subjects/keywords, never the full script, narration audio, project file, or private user assets.

## 2. Current-main implementation evidence

The following reusable pieces already exist:

- `ProductionDirector` produces deterministic shot proposals and preserves a conservative `visual_subject` hint.
- `director_visual_acquisition.py` resolves verified local assets and has an opt-in Wikimedia Commons **still-image** path.
- `VisualAssetLibrary.import_video_file()` copies video into the shared content-addressed catalog and validates the exact staged bytes through an injected FFmpeg validator.
- `video_assets.py` validates container, duration, dimensions, frame rate, file size and an actual decoded frame.
- `video_footage_auto_produce.py` replaces measured shot frame spans with real video using FFmpeg. It drops source-clip audio; the supplied narration remains the timing master. It does not loop, slow or freeze short clips.
- `CinematicSkillAutoProduceWorkflow` already gathers selected local video clips and composites them into the rendered film.

**Current gap:** the Director's video selection searches only the local catalog. The Commons acquirer currently accepts raster-image MIME types only. There is no provider contract, remote video search, bounded remote downloader, or automatic remote-video-to-library integration.

PR #185 added the local video import/selection/composition vertical slice. It did not deliver automatic Internet footage discovery. The local import UI/path must remain optional and must not be treated as the completed product workflow.

## 3. Provider audit (2026-12-09)

### 3.1 NASA Image and Video Library — recommended first provider for relevant subjects

- Official API: `https://images-api.nasa.gov/search`, `/asset/{nasa_id}`; filter with `media_type=video`.
- The Images API documentation describes search, asset-manifest, metadata and captions endpoints. The NASA Images API does not require an API key for ordinary use.
- Useful for space, astronomy, Earth science, missions, engineering and other NASA-covered subjects; it is not a general-purpose stock library.
- NASA states that its media is generally not subject to US copyright, but some NASA-site material is third-party copyrighted and is identified as such. NASA's use of third-party material does not grant downstream users a licence.
- **Policy:** do not mark every NASA search result reusable. Inspect the asset metadata, creator/credit and any copyright/restriction notices. Auto-download only records whose source and reuse status pass a conservative allow policy; ambiguous/third-party records are rejected or surfaced as unresolved. Preserve NASA/mission/creator credit and the canonical details page.

Official references:
- https://api.nasa.gov/
- https://images.nasa.gov/docs/images.nasa.gov_api_docs.pdf
- https://www.nasa.gov/nasa-brand-center/images-and-media/

### 3.2 Wikimedia Commons — recommended broad open-media provider

- Official MediaWiki Action API: `https://commons.wikimedia.org/w/api.php`; search files in namespace 6 and restrict to video file types.
- Commons accepts WebM, Ogg/Theora and MPEG-1/2 video files. The API can return original URL, description page, dimensions, duration, MIME and `extmetadata` such as `LicenseShortName`, `LicenseUrl`, `Artist`, `Credit` and usage terms.
- No API key is needed for ordinary read/search/download use.
- Existing `WikimediaCommonsAcquirer` is image-only; do not widen its image MIME assumptions or silently change its behavior. Implement a separate video adapter that reuses its HTTPS validation, metadata cleaning, conservative licence policy and provenance conventions where practical.
- **Policy:** accept only explicit Public Domain/CC0 and supported CC BY / CC BY-SA licences with required attribution fields; reject missing, ambiguous, non-machine-readable or unsupported rights metadata. Retain the file-description page and licence URL. Verify the downloaded bytes and probe the actual video.

Official references:
- https://www.mediawiki.org/wiki/API:Search
- https://commons.wikimedia.org/wiki/Commons:File_types
- https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia

### 3.3 Pexels — optional future provider; not a baseline dependency today

- Pexels documents a free video-search API and asks API users to display a prominent Pexels link and credit contributors when possible.
- Its default published limits are 200 requests/hour and 20,000/month.
- **Current availability blocker:** Pexels' API page and help article report that new API-key issuance is paused (checked 2026-12-09). Existing keys may continue to work, but a new Voxora setup cannot rely on obtaining one.
- Pexels' content licence permits many downstream uses, including social-video use, but prohibits redistribution as a stock platform and has other restrictions. A provider adapter must preserve attribution/display requirements and respect the API terms.
- **Decision:** keep Pexels out of the first automatic provider set. Add later only if key issuance resumes or the owner supplies a valid key and the intended desktop-app integration is accepted by Pexels.

Official references:
- https://www.pexels.com/api/documentation/
- https://www.pexels.com/api/
- https://help.pexels.com/hc/en-us/articles/900004904026-How-do-I-get-an-API-key
- https://www.pexels.com/license/

### 3.4 Pixabay — not suitable as an unrestricted automatic bulk source

- Official video API requires an API key. Published default limit is 100 requests per 60 seconds.
- Search results must be cached for 24 hours. The API is intended for human requests; systematic mass downloads are prohibited unless permission is granted.
- The terms also prohibit unauthorised data mining/scraping and bulk, large-scale or systematic copying.
- **Decision:** do not make Pixabay the default background provider for automatic per-shot mass acquisition. Reconsider only after a terms review and an explicitly accepted request/cache/download budget, with user-supplied key and any required permission.

Official references:
- https://pixabay.com/api/docs/
- https://pixabay.com/service/terms/

### 3.5 Internet Archive — research candidate, not auto-approved

- Item metadata exposes a `rights` statement, but item-level rights text can be missing, ambiguous or inconsistent with the rights of individual files.
- **Decision:** no automatic download until a separate file-level rights-resolution and provenance policy is proven. Do not treat “available to stream/download” as permission to reuse.

Reference:
- https://internetarchive.readthedocs.io/en/stable/metadata.html

## 4. Recommended provider rollout

1. **NASA adapter first** for NASA-relevant subjects. It has a documented no-key API and an asset manifest, but every result still passes conservative rights screening.
2. **Wikimedia Commons video adapter second** for broader topics, reusing the project's existing conservative licence policy without reusing its image-only implementation.
3. Keep the provider interface capability-based so later approved providers (including Pexels/Pixabay) can be added without changing the Director or render pipeline.
4. Do not scrape stock sites, bypass API limits, or use unofficial download endpoints.

The first rollout should be useful but honest: NASA coverage is narrow, Commons coverage/quality varies, and some shots will remain unresolved. Do not claim that any provider guarantees footage for every scene.

## 5. Proposed architecture

Use the existing Universal Core, asset catalog, Director and render graph. Do not create a second asset library, renderer, or parallel orchestration pipeline.

### 5.1 Provider boundary

Introduce a small `VideoFootageProvider` protocol (exact names may follow repository conventions):

- Stable `provider_id` and capability metadata.
- `search(query, constraints, cancel) → candidates`.
- `download(candidate, destination, cancel, progress) → staged file`.
- Provider-specific HTTP/API parsing stays inside the adapter. The coordinator owns ranking, rights policy, download budgets, validation, asset import and diagnostics.

A candidate should carry at least: provider ID, title/description, canonical source page, download URL, creator/credit, explicit licence name and URL (or an explicit rights classification), dimensions, duration when available, MIME/container, and provider metadata needed for audit. A search result without a canonical source page or sufficient rights evidence is not auto-eligible.

Inject configured providers into the existing acquisition workflow. Avoid a new global plugin registry or provider framework unrelated to this use case.

### 5.2 Per-shot acquisition flow

1. The Director chooses a visual treatment and identifies shots where genuine video is appropriate. It preserves the exact subject hint and measured shot duration.
2. If the user has enabled online media acquisition, query configured providers with a short subject phrase and bounded search constraints. Never send narration audio or the full script.
3. Rank candidates using subject/keyword evidence, profile policy, duration, resolution, aspect ratio and rights eligibility. A title/keyword match is a retrieval hint, not factual verification.
4. Reject unsupported rights, missing attribution, non-HTTPS URLs, unapproved hosts, unsafe redirects, unsupported MIME/container, oversized files and insufficient-duration clips.
5. Download to a temporary staging location with byte/time limits, cancellation and progress. Validate the final redirected host against a provider-specific allowlist.
6. Run the existing FFprobe/FFmpeg validator on the staged bytes, compute SHA-256, and import through `VisualAssetLibrary.import_video_file()` with complete `AssetProvenance`.
7. Return the selected asset and diagnostics to the existing Director/Auto Produce flow. The existing FFmpeg compositor inserts it at the measured shot span; original clip audio is discarded.
8. If no eligible clip exists, continue to the existing verified-still / generation / profile-compatible visual route. Never invent a source, silently use unlicensed footage, or present an illustration as documentary footage.

### 5.3 Consent, privacy and credentials

- Online acquisition is off until the user explicitly enables it in app settings. This is one persistent user choice, not a per-shot approval dialog. The user can disable it at any time.
- Provider-specific API keys are optional and must be stored in the OS credential store or the existing secure settings mechanism, never committed or written to logs.
- NASA and Commons baseline providers require no API key for normal read access.
- Only concise shot subjects/keywords are sent. Script, narration, project files, local paths and imported assets are never uploaded.
- No paid service, cloud rendering, subscription or hidden upload is introduced.

### 5.4 Resource and reliability controls

- Reuse `VideoClipLimits` and the current 500 MiB per-clip bound unless a measured, documented change is approved.
- Add bounded per-job download count/total bytes, request timeouts, retry/backoff for transient failures, provider rate-limit handling, cancellation and deterministic cache reuse.
- Do not download every search result. Fetch only the selected candidate after ranking.
- Cache successful content by SHA-256 in the existing Visual Asset Library. Cache provider search metadata conservatively and respect each provider's terms.
- A provider outage must not corrupt the project or block the non-video fallback route.
- Keep all media processing local after download; do not upload the finished video.

## 6. Integration boundary

The first implementation should extend the existing Director visual-acquisition stage and pass selected video assets into the current `VideoFootageClip` / `composite_video_footage()` path. It must not duplicate:
- `VisualAssetLibrary` or its content-addressed storage;
- `VideoClipLimits` / FFprobe validation;
- narration alignment or shot timing;
- FFmpeg final assembly and supplied-audio mux;
- attribution manifest serialization;
- the sequential Render Orchestrator.

Do not require a user to import a local video or approve every shot. Internal Director planning must be able to drive the acquisition path in the normal Auto Produce workflow, subject only to the user's global network permission and existing safety gates.

## 7. Focused acceptance criteria for implementation

- With network acquisition enabled, script + supplied narration + profile can automatically search and acquire an eligible video without user asset import or per-shot selection.
- With network acquisition disabled, no provider request occurs and existing local/offline fallbacks continue.
- Search requests contain only shot subject/keywords; tests prove no script/audio/project payload is sent.
- Rights metadata, creator/credit, canonical source page, provider ID, retrieval timestamp and content hash are preserved in the existing attribution manifest.
- Unsupported/unknown rights, unsafe redirects, invalid MIME, corrupt media, short clips, oversized files and failed frame decode are rejected with useful diagnostics.
- Download cancellation, timeout, provider 429/5xx and partial-file cleanup are covered.
- A real acquired clip appears only in its intended measured shot span; clip audio is absent; supplied narration remains synchronized.
- No eligible footage produces the existing clearly labelled fallback, not a fabricated documentary asset.
- Existing .voxora projects and local-import behavior remain compatible.
- Target-PC render and network acquisition are separately recorded as PC VERIFIED only after actual Windows testing.

## 8. Deliberately out of scope for the first slice

- Scraping websites or bypassing provider terms/rate limits.
- Guaranteed coverage for every shot or semantic/factual verification of footage.
- Automatic face/person identity matching or sensitive-event reconstruction.
- Replacing FFmpeg, introducing a new renderer, or adding a second asset catalog.
- Paid APIs, mandatory cloud services, hidden uploads or remote rendering.
- AI-generated video. This design only covers licensed/reusable retrieved footage; generated-video providers require a separate cost, privacy, licence and hardware audit.
- Automatic use of arbitrary Internet Archive items before file-level rights policy is established.

## 9. Evidence and references

This audit used official provider documentation where available. Provider availability, terms and limits can change; recheck them immediately before implementation and release.

- NASA API and media-use policy: https://api.nasa.gov/ ; https://www.nasa.gov/nasa-brand-center/images-and-media/
- NASA Image and Video Library API: https://images.nasa.gov/docs/images.nasa.gov_api_docs.pdf
- Wikimedia Commons file types and reuse: https://commons.wikimedia.org/wiki/Commons:File_types ; https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia
- Pexels API and licence: https://www.pexels.com/api/documentation/ ; https://www.pexels.com/license/
- Pixabay API and terms: https://pixabay.com/api/docs/ ; https://pixabay.com/service/terms/
- Internet Archive rights metadata: https://internetarchive.readthedocs.io/en/stable/metadata.html
