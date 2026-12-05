# Voxora Studio — Change Requests (Master Specification Appendix D)

> Status: active change-control log
> Opened: 2026-12-05 (VXP-00.5)
> Governing rule: Master Specification Rev 0.4, Appendix D (D-70) — no casual rewrites; major features and changes to FINAL decisions need a recorded change request and the owner's explicit approval.

This log records changes to the approved product and architecture baseline. A change request (CR) never silently edits the Master Specification; it is recorded here, the affected registry text carries a pointer to the CR, and existing identifiers are preserved. **Approval of a CR does not authorize implementation**; each implementation slice still needs the owner's explicit go-ahead (Master Specification §21.3).

## Source-document provenance

| Item | Value |
|---|---|
| Document | `VOXORA_MASTER_SPECIFICATION_REV_0_4.md` (Rev 0.4; the Rev 0.3 body plus the Rev 0.4 current-state overlay dated 2026-11-14) |
| Supplied by | Repository owner, attached to the planning session of 2026-12-05 from the owner's own library |
| SHA-256 | `fbf48fb24785b56c04a46e22c0b413b089da3fca6e4b925325cd12a1cf23097b` |
| Size | 273,467 bytes, 2,498 lines |
| Stored in repository | **No.** The specification is not committed; this entry records which exact file was used. |
| Numbering note | The file contains two sections numbered "24": the Glossary and, later, the *Rev 0.4 authoritative current-state overlay* (at line 2319). Registry text citing "§24 overlay" means the later one. |
| Status of Rev 0.4 | A **draft rebaseline** (its own §24.1 and §24.11): it is not an approval of every FINAL decision in the historical body, and its review checklist is not recorded as completed. Which FINAL decisions are owner-approved is an open owner confirmation. |
| Registry authority rule | `docs/PLANNING/README.md` organizes delivery; the specification remains the source of original requirements. Conflicts are recorded, not silently resolved. |

## Register

| CR | Owner decision | Status | Summary |
|---|---|---|---|
| CR-0.4-01 | D1 | **APPROVED 2026-12-05** | Five permanent first-class visual dimensions |
| CR-0.4-02 | D2 | **APPROVED 2026-12-05** | Keep R-5/timeline foundation; manual timeline never a prerequisite of Auto Produce |
| CR-0.4-03 | D3 | **PROPOSED — not approved, not applied** | Record Cinematic Skill as the Auto Produce render adapter |
| CR-0.4-04 | D4 | **PROPOSED — not approved, not applied** | Asset linking versus managed-library copy (SC-02) |
| CR-0.4-05 | D5 | **PROPOSED — not approved, not applied** | Policy for new stored structures and sidecar formats |

---

## CR-0.4-01 — Five permanent first-class visual dimensions (D1) — APPROVED

| Field | Content |
|---|---|
| ID and date | CR-0.4-01, 2026-12-05 |
| Requested by | Repository owner |
| Change and reason | 2D, 2.5D, 3D, 4D (time-based, i.e. time-evolving 3D) and Hybrid are **permanent first-class architectural capabilities** of Voxora. Individual rendering adapters may be unavailable or optional on specific hardware; that does not make the underlying capability optional. Channel profiles choose the appropriate visual style per scene; no channel is forced into one dimension. |
| Sections, decisions, requirements and IDs affected | C-03 (the hardware-baseline wording is retained as a hardware statement, not as a statement that a capability is optional); D-24 and tier G4 in §17.5 ("Advanced 3D is optional / DEFERRED") — the *capability* is now permanent, while heavy 3D/4D *adapters* stay optional and deferred on the baseline PC; §16.2 CE-3 ("optional, never required") — capability required, adapter optional; Appendix B rows "R-9 CE-3" and "G4"; PC-13; T-15, T-21, T-49, T-58, T-63. |
| Mandatory requirements added | (1) Capability declarations for each dimension on the engine/adapter contract. (2) Production Director routing of shots to a dimension and adapter. (3) Explicit unsupported-capability diagnostics — an unavailable adapter yields a visible diagnostic and a profile-compatible fallback, never silent substitution or fake success. (4) Profile-aware scene selection — profiles decide the dimension per scene. |
| Not changed | Free-first/no mandatory paid service (C-02); one Universal Core and one Production Director; FFmpeg as final assembly; narration as timing master; no promise of heavy 3D or local video diffusion on the baseline hardware (the C-03 hardware gates stand); optional adapters remain subject to licence, hardware and privacy review. |
| Schema and migration impact | None. No stored structure is created by this CR (D-74 not triggered). |
| Roadmap and dependency impact | PC-13 and R-9 CE-3 keep their dependencies but are no longer "optional capabilities". The first implementation slice is a capability-routing contract (declarations, router, diagnostics); it is **not scheduled or authorized** by this CR. |
| Security, privacy, licensing, hardware impact | None directly. Adapters introduced later remain subject to the free-only/commercial-use adoption gate in `README.md` §4A and to hardware measurement (TS-11, §18.6). |
| Acceptance criteria added | A shot requesting any of the five dimensions returns either a routed adapter or an explicit, tested unsupported diagnostic naming the dimension; routing is profile-driven; no dimension is described in planning text as optional. |
| Decision | Approved by the repository owner, 2026-12-05 |
| Version after change | Altering an approved decision implies Master Specification Rev 0.5. Formal issuance of Rev 0.5 is the owner's action; until then the repository registry records Rev 0.4 + CR-0.4-01/02. |

## CR-0.4-02 — Timeline foundation retained; Auto Produce independent of manual editing (D2) — APPROVED

| Field | Content |
|---|---|
| ID and date | CR-0.4-02, 2026-12-05 |
| Requested by | Repository owner |
| Change and reason | R-5 and the timeline foundation stay in the architecture and planning. Voxora's primary workflow remains automated: **manual timeline editing must never be a prerequisite for Auto Produce**. R-5 remains deferred according to its dependencies. |
| Sections, decisions, requirements and IDs affected | Spec §8, §9, R-5, T-14, T-15, T-56, T-57, TS-05, TS-10. Registry text in `README.md` that read "a full manual multitrack timeline editor … not planned acceptance requirements" (VXP-12 boundary) and "Full user-facing NLE/manual multitrack editor (explicitly not a product goal)" (§5.3) is superseded in the sense below; the original sentences are retained with a pointer to this CR. |
| Effective rule | The product identity stays "automated video generator, not an NLE" (§0). The internal timeline/timebase foundation remains a first-class planning item; whether and when a user-facing timeline editor is built is decided by R-5's dependencies (R-2a persistence readiness, TS-05 UI adequacy, TS-10 undo/redo, UD-05..08), not by the product boundary. |
| Schema and migration impact | None. |
| Roadmap and dependency impact | R-5 stays "Waiting for a technical spike" (Appendix B). No new prerequisite is added to the first usable video or to Auto Produce (C-21). |
| Security, privacy, licensing, hardware impact | None. |
| Acceptance criteria changed or added | Auto Produce completes without opening a timeline (unchanged); planning text never deletes R-5. |
| Decision | Approved by the repository owner, 2026-12-05 |
| Version after change | As CR-0.4-01 (Rev 0.5 pending formal issuance by the owner). |

## CR-0.4-03 — Cinematic Skill as the Auto Produce render adapter (D3) — PROPOSED

**Not approved. Not applied. Registry text elsewhere continues to describe the current state without treating this as decided.**

| Field | Content |
|---|---|
| Proposed change | Record that the supplied-script + supplied-narration Auto Produce path (PRs #113–#173) renders through the vendored Cinematic Skill Film engine behind a Voxora adapter, and that this is an **Auto Produce render adapter, not the R-12 motion-graphics renderer selection**. |
| Reason | Cinematic Skill is not among the Rev 0.4 TS-02 candidates (HyperFrames, Remotion, Motion Canvas). The planning registry (VXP-06.8/06.11) records it, but no change request did. Appendix B lists R-7 as "Blocked" on R-3/R-4/R-5 while the vertical slice exists. |
| Affected | T-20, R-7, R-12, TS-02, §24.6 ("no renderer is selected"), `CINEMATIC_SKILL_AUDIT.md`. |
| Explicitly not changed | TS-02/TS-03 status; no renderer is selected for R-12; licence/runtime clearance for the optional Skia/Stable-ts runtimes stays open. |
| Open questions for the owner | Approve the clarification as worded? Treat R-7 as "vertical slice delivered, integration stage still open"? |

## CR-0.4-04 — Asset linking versus managed copy (D4) — PROPOSED

**Not approved. Not applied.**

| Field | Content |
|---|---|
| Observation | SC-02 and §11.4 describe assets as *linked, not copied*, resolved relative path → absolute path → missing, with relink changesets. The merged `VisualAssetLibrary` imports raster assets into a content-addressed managed library (copy). |
| Options | (a) Accept the managed copy as a documented deviation for generated/acquired stills and add relink/adoption for project media later. (b) Add a linked-in-place mode alongside the managed copy. (c) Replace the managed copy (not recommended: breaks existing catalogs). |
| Needs | A D-74 migration/compatibility analysis before any stored change. |
| Affected | SC-02, D-38, T-12, T-65, UD-12. |

## CR-0.4-05 — Policy for new stored structures and sidecar formats (D5) — PROPOSED

**Not approved. Not applied.**

| Field | Content |
|---|---|
| Observation | D-74 requires a migration/compatibility analysis, a format version and approval for every new stored structure. Merged work already emits sidecar files (`*.visual-sources.json`) and relies on opaque asset `metadata` keys (for example `visual_layer_group`). Candidate future structures: caption tracks in the project `subtitles` namespace, a character library, documentary content-class markers (UD-52), audio presets. |
| Proposal | Decide whether versioned **sidecar** outputs (generated beside an export, never read back as project state) and documented conventions over existing opaque `metadata` count as "new stored structures" under D-74, and under what versioning rule. Anything written *into* a `.voxora` project stays under full D-74 review. |
| Interim practice | No project schema migration is made without explicit approval. Sidecar outputs carry their own `format_version`. |
| Affected | D-74, §19.6, T-54, UD-42, UD-52, UD-48. |

---

## Unresolved decisions (unchanged by this log)

UD-09/UD-10/UD-11 (profile table, script-issue severities, Director formulas), UD-12, UD-19, UD-20, UD-35, UD-38, UD-44/TS-07, UD-48, UD-52, UD-56, TS-02, TS-03, TS-05, TS-10 and the R-2b authorizations (Windows Lock Spike, Fix-A) remain exactly as recorded in the Master Specification §22. Nothing here approves, rejects or reinterprets them.
