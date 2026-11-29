from app.universal.builtins import BUILTIN_ENGINE_IDS, build_builtin_engine_runtime_registry
from app.universal.adapters.workflows import (
    DocumentaryWorkflowAdapter,
    EngineBackedWorkflowAdapter,
    WorkflowAdapterCompatibilityError,
    WorkflowAdapterError,
    TwoDStorytellingAdapter,
)
from app.universal.capability_resolution import (
    DiagnosticSeverity,
    EngineCapabilityResolution,
    EngineCapabilityResolver,
    EngineDiagnostic,
    EngineResourceAssessment,
    EngineResourceContext,
)
"""Universal Core domain contracts."""

from app.universal.execution import (
    SceneEngineExecutionError,
    SceneExecutionContext,
    SceneExecutionCoordinator,
    SceneExecutionError,
    SceneExecutionResult,
    SceneExecutionValidationError,
    SceneNormalizationError,
    ScenePlanResolutionError,
)
from app.universal.engines import (
    EngineCapabilities,
    EngineCompatibilityError,
    EngineDescriptor,
    EngineRegistry,
    EngineRegistryError,
    EngineUnavailableError,
    UnknownEngineError,
)
from app.universal.multi_execution import (
    MultiSceneExecutionCoordinator,
    MultiSceneExecutionError,
    MultiSceneExecutionRequest,
    MultiSceneExecutionResult,
)
from app.universal.normalizer import NormalizedSegment, SegmentNormalizer, SegmentOutputSpec
from app.universal.plan_resolver import EnginePlanResolution, EnginePlanResolver, EnginePlanStatus
from app.universal.composition import (
    COMPOSITION_FIT_MODES,
    CompositionCanvas,
    CompositionElement,
    CompositionValidationError,
    SceneComposition,
    VisualTransform,
)
from app.universal.models import (
    AssetRef,
    EngineChoice,
    ScenePlan,
    UniversalState,
)
from app.universal.asset_library import AssetImportError, VisualAssetLibrary
from app.universal.visual_assets import (
    AssetProvenance,
    CharacterAppearance,
    CharacterDefinition,
    VisualAsset,
    VisualAssetCatalog,
    VisualAssetValidationError,
)
from app.universal.profile_authoring import (
    ProfiledScenePlanProposal,
    apply_profiled_scene_plan_proposal,
    build_profiled_scene_plan_proposal,
)
from app.universal.profile_preference_resolution import (
    EnginePreference,
    EnginePreferenceStatus,
    ProfilePreferenceResolution,
    ProfilePreferenceResolver,
)
from app.universal.requests import EngineRenderRequest, RawEngineOutput
from app.universal.narration_segmentation import (
    NarrationSegmentationConfig,
    segment_narration,
)
from app.universal.storyboard_diagnostics import (
    StoryboardDiagnostic,
    StoryboardDiagnosticSeverity,
    diagnose_storyboard,
)
from app.universal.storyboard_builder import (
    StoryboardBuilderConfig,
    build_storyboard_proposal,
)
from app.universal.storyboard_apply import (
    StoryboardApplyPreview,
    StoryboardPreviewDiagnostic,
    StoryboardScenePreview,
    apply_storyboard_proposal,
    preview_storyboard_apply,
)
from app.universal.storyboard_execution import (
    StoryboardExecutionApprovalError,
    StoryboardExecutionError,
    StoryboardExecutionReadinessError,
    StoryboardWorkflowExecutionCoordinator,
)
from app.universal.storyboard import (
    ContinuityKind,
    ContinuityReference,
    NarrationSource,
    NarrationTextUnit,
    ProposalReviewStatus,
    StoryboardBeat,
    StoryboardProposal,
    StoryboardValidationError,
    TimingBasis,
    TimingInterval,
)
from app.universal.workflow import (
    BUILTIN_WORKFLOW_DESCRIPTORS,
    BUILTIN_WORKFLOW_REGISTRY,
    UnknownWorkflowError,
    WorkflowAdapter,
    WorkflowDescriptor,
    WorkflowFamily,
    WorkflowRegistry,
    WorkflowResolution,
    WorkflowResolutionStatus,
    WorkflowResolver,
)
from app.universal.runtime import (
    EngineAdapter,
    EngineBindingError,
    EngineInitializationError,
    EngineRenderError,
    EngineRuntimeError,
    EngineRuntimeRegistry,
)

__all__ = [
    "COMPOSITION_FIT_MODES",
    "CompositionCanvas",
    "CompositionElement",
    "CompositionValidationError",
    "SceneComposition",
    "VisualTransform",
    "AssetImportError",
    "VisualAssetLibrary",
    "SceneAssetBinding",
    "SceneBindingError",
    "SceneBindingPreview",
    "SceneCharacterBinding",
    "SceneBindingDiagnostic",
    "apply_scene_bindings",
    "preview_scene_bindings",
    "AssetContinuityDiagnostic",
    "AssetContinuityReport",
    "AssetReuseGroup",
    "CharacterContinuityGroup",
    "analyze_asset_continuity",
    "AssetRef",
    "AssetProvenance",
    "CharacterAppearance",
    "CharacterDefinition",
    "VisualAsset",
    "VisualAssetCatalog",
    "VisualAssetValidationError",
    "DocumentaryWorkflowAdapter",
    "EngineBackedWorkflowAdapter",
    "WorkflowAdapterCompatibilityError",
    "WorkflowAdapterError",
    "TwoDStorytellingAdapter",
    "BUILTIN_WORKFLOW_DESCRIPTORS",
    "BUILTIN_WORKFLOW_REGISTRY",
    "BUILTIN_ENGINE_IDS",
    "build_builtin_engine_runtime_registry",
    "DiagnosticSeverity",
    "EngineAdapter",
    "EngineCapabilityResolution",
    "EngineCapabilityResolver",
    "EngineDiagnostic",
    "EngineBindingError",
    "EngineCapabilities",
    "EngineChoice",
    "EngineCompatibilityError",
    "EngineDescriptor",
    "EngineInitializationError",
    "EnginePreference",
    "EnginePreferenceStatus",
    "EngineRegistry",
    "EngineRegistryError",
    "EngineRenderError",
    "EngineRenderRequest",
    "EngineResourceAssessment",
    "EngineResourceContext",
    "EnginePlanResolution",
    "EnginePlanResolver",
    "EnginePlanStatus",
    "ProfilePreferenceResolution",
    "ProfilePreferenceResolver",
    "EngineRuntimeError",
    "EngineRuntimeRegistry",
    "EngineUnavailableError",
    "MultiSceneExecutionCoordinator",
    "MultiSceneExecutionError",
    "MultiSceneExecutionRequest",
    "MultiSceneExecutionResult",
    "NormalizedSegment",
    "ProfiledScenePlanProposal",
    "RawEngineOutput",
    "SceneEngineExecutionError",
    "SceneExecutionContext",
    "SceneExecutionCoordinator",
    "SceneExecutionError",
    "SceneExecutionResult",
    "SceneExecutionValidationError",
    "SceneNormalizationError",
    "ScenePlanResolutionError",
    "ScenePlan",
    "SegmentNormalizer",
    "SegmentOutputSpec",
    "UnknownEngineError",
    "UniversalState",
    "UnknownWorkflowError",
    "WorkflowAdapter",
    "WorkflowDescriptor",
    "WorkflowFamily",
    "WorkflowRegistry",
    "WorkflowResolution",
    "WorkflowResolutionStatus",
    "WorkflowResolver",
    "NarrationSegmentationConfig",
    "segment_narration",
    "ContinuityKind",
    "ContinuityReference",
    "NarrationSource",
    "NarrationTextUnit",
    "ProposalReviewStatus",
    "StoryboardBeat",
    "StoryboardDiagnostic",
    "StoryboardDiagnosticSeverity",
    "diagnose_storyboard",
    "StoryboardBuilderConfig",
    "build_storyboard_proposal",
    "StoryboardApplyPreview",
    "StoryboardPreviewDiagnostic",
    "StoryboardScenePreview",
    "apply_storyboard_proposal",
    "preview_storyboard_apply",
    "StoryboardExecutionApprovalError",
    "StoryboardExecutionError",
    "StoryboardExecutionReadinessError",
    "StoryboardWorkflowExecutionCoordinator",
    "StoryboardProposal",
    "StoryboardValidationError",
    "TimingBasis",
    "TimingInterval",
    "apply_profiled_scene_plan_proposal",
    "build_profiled_scene_plan_proposal",
]

from app.universal.scene_asset_bindings import (
    SceneAssetBinding, SceneBindingError, SceneBindingPreview,
    SceneCharacterBinding, SceneBindingDiagnostic, apply_scene_bindings,
    preview_scene_bindings,
)
from app.universal.asset_continuity import (
    AssetContinuityDiagnostic, AssetContinuityReport, AssetReuseGroup,
    CharacterContinuityGroup, analyze_asset_continuity,
)

from app.universal.composition_workflow import (
    CompositionDiagnostic,
    CompositionElementPreview,
    SceneCompositionPreview,
    SceneCompositionWorkflowError,
    apply_scene_composition,
    preview_scene_composition,
)

__all__ += [
    "CompositionDiagnostic",
    "CompositionElementPreview",
    "SceneCompositionPreview",
    "SceneCompositionWorkflowError",
    "apply_scene_composition",
    "preview_scene_composition",
]

from app.universal.composition_render_bridge import (
    CompositionRenderApprovalError,
    CompositionRenderBridge,
    CompositionRenderBridgeError,
    CompositionRenderCapabilities,
    CompositionRenderResolution,
    CompositionRenderUnsupportedError,
)

__all__ += [
    "CompositionRenderApprovalError",
    "CompositionRenderBridge",
    "CompositionRenderBridgeError",
    "CompositionRenderCapabilities",
    "CompositionRenderResolution",
    "CompositionRenderUnsupportedError",
]

from app.universal.raster_renderer import (
    RASTER_RENDERER_VERSION,
    RasterCompositionRenderer,
    RasterRenderCancelledError,
    RasterRenderError,
    RasterRenderLimits,
    RasterRenderResult,
    render_bound_scene_composition,
    resolve_scene_composition_assets,
)

__all__ += [
    "RASTER_RENDERER_VERSION",
    "RasterCompositionRenderer",
    "RasterRenderCancelledError",
    "RasterRenderError",
    "RasterRenderLimits",
    "RasterRenderResult",
    "render_bound_scene_composition",
    "resolve_scene_composition_assets",
]

from app.universal.adapters.raster import RasterCompositionAdapter
from app.universal.composition_builtins import (
    BUILTIN_COMPOSITION_RENDERER_IDS,
    build_builtin_composition_render_bridge,
)

__all__ += [
    "RasterCompositionAdapter",
    "BUILTIN_COMPOSITION_RENDERER_IDS",
    "build_builtin_composition_render_bridge",
]

from app.universal.frame_sequence import (
    BUILTIN_FRAME_SEQUENCE_ENCODER_IDS,
    FFmpegFrameSequenceAdapter,
    FFmpegFrameSequenceEncoder,
    FrameSequence,
    FrameSequenceCancelledError,
    FrameSequenceEncodeResult,
    FrameSequenceError,
    FrameSequenceLimits,
    build_builtin_frame_sequence_encoder,
    build_frame_sequence_encode_args,
)

__all__ += [
    "BUILTIN_FRAME_SEQUENCE_ENCODER_IDS",
    "FFmpegFrameSequenceAdapter",
    "FFmpegFrameSequenceEncoder",
    "FrameSequence",
    "FrameSequenceCancelledError",
    "FrameSequenceEncodeResult",
    "FrameSequenceError",
    "FrameSequenceLimits",
    "build_builtin_frame_sequence_encoder",
    "build_frame_sequence_encode_args",
]

from app.universal.composition_timeline import (
    COMPOSITION_TIMELINE_PLAN_VERSION,
    CompositionSceneSlot,
    CompositionTimelinePlan,
    CompositionTimelinePlanError,
    StaleCompositionTimelinePlanError,
    TimelineAssetSnapshot,
    TimelinePlanDiagnostic,
    assert_composition_timeline_plan_current,
    build_composition_timeline_plan,
)

__all__ += [
    "COMPOSITION_TIMELINE_PLAN_VERSION",
    "CompositionSceneSlot",
    "CompositionTimelinePlan",
    "CompositionTimelinePlanError",
    "StaleCompositionTimelinePlanError",
    "TimelineAssetSnapshot",
    "TimelinePlanDiagnostic",
    "assert_composition_timeline_plan_current",
    "build_composition_timeline_plan",
]

from app.universal.composition_audio_mux import (
    CompositionAudioMuxError,
    CompositionAudioMuxResult,
    CompositionAudioMuxer,
    build_composition_audio_mix_args,
    build_composition_video_mux_args,
    composition_video_duration,
)

__all__ += [
    "CompositionAudioMuxError",
    "CompositionAudioMuxResult",
    "CompositionAudioMuxer",
    "build_composition_audio_mix_args",
    "build_composition_video_mux_args",
    "composition_video_duration",
]

from app.universal.motion_raster_renderer import (
    MotionRasterRenderCancelledError,
    MotionRasterRenderError,
    MotionRasterRenderResult,
    MotionRasterRenderer,
    MotionRasterSequenceResult,
)

__all__ += [
    "MotionRasterRenderCancelledError",
    "MotionRasterRenderError",
    "MotionRasterRenderResult",
    "MotionRasterRenderer",
    "MotionRasterSequenceResult",
]

from app.universal.motion_video import (
    MotionVideoRenderCancelledError,
    MotionVideoRenderCoordinator,
    MotionVideoRenderError,
    MotionVideoRenderResult,
)

__all__ += [
    "MotionVideoRenderCancelledError",
    "MotionVideoRenderCoordinator",
    "MotionVideoRenderError",
    "MotionVideoRenderResult",
]


from app.universal.motion_timeline import (
    MotionSceneTimelineSlot,
    MotionTimelinePlan,
    MotionTimelinePlanError,
    MotionTimelineRenderCancelledError,
    MotionTimelineRenderCoordinator,
    MotionTimelineRenderError,
    MotionTimelineRenderResult,
    assert_motion_timeline_plan_current,
    build_motion_timeline_plan,
)

__all__ += [
    "MotionSceneTimelineSlot",
    "MotionTimelinePlan",
    "MotionTimelinePlanError",
    "MotionTimelineRenderCancelledError",
    "MotionTimelineRenderCoordinator",
    "MotionTimelineRenderError",
    "MotionTimelineRenderResult",
    "assert_motion_timeline_plan_current",
    "build_motion_timeline_plan",
]


from app.universal.transitions import (
    TRANSITION_EASINGS,
    TRANSITION_EFFECTS,
    TRANSITION_SPEC_VERSION,
    TransitionSpec,
    TransitionValidationError,
    transition_boundary,
    transition_progress,
)

__all__ += [
    "TRANSITION_EASINGS",
    "TRANSITION_EFFECTS",
    "TRANSITION_SPEC_VERSION",
    "TransitionSpec",
    "TransitionValidationError",
    "transition_boundary",
    "transition_progress",
]


from app.universal.transition_compositor import (
    TransitionCompositorError,
    composite_transition_frames,
)

__all__ += [
    "TransitionCompositorError",
    "composite_transition_frames",
]


from app.universal.visual_generation import (
    VISUAL_GENERATION_PROVIDER_VERSION,
    VISUAL_GENERATION_REQUEST_VERSION,
    VisualGenerationProviderCapabilities,
    VisualGenerationProviderDescriptor,
    VisualGenerationProviderRegistry,
    VisualGenerationRequest,
    VisualGenerationValidationError,
)

__all__ += [
    "VISUAL_GENERATION_PROVIDER_VERSION",
    "VISUAL_GENERATION_REQUEST_VERSION",
    "VisualGenerationProviderCapabilities",
    "VisualGenerationProviderDescriptor",
    "VisualGenerationProviderRegistry",
    "VisualGenerationRequest",
    "VisualGenerationValidationError",
]


from app.universal.character_animation import (
    CharacterAnimationError,
    CharacterRig,
    CharacterRigPart,
    build_character_action_motion,
)

__all__ += [
    "CharacterAnimationError",
    "CharacterRig",
    "CharacterRigPart",
    "build_character_action_motion",
]
