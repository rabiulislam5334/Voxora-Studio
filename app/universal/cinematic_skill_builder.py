"""Deterministic bridge from Voxora narration cues to Cinematic Skill Films.

This is a first vertical slice: it turns already segmented script/narration lines
into a coherent moving-board film. It does not claim semantic shot selection,
asset acquisition, forced alignment, or character animation.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import string
import tempfile
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

from app.universal.composition import CompositionCanvas, CompositionElement, SceneComposition, VisualTransform
from app.universal.motion import SceneMotion, evaluate_scene_motion
from app.universal.parallax_motion import ParallaxMotionError, add_layered_parallax_tracks
from app.universal.cinematic_skill_timing import CinematicSkillTimingError
from app.universal.script_scene_content import ScriptSceneContent, extract_scene_content

class CinematicSkillFilmBuildError(ValueError):
    """Raised when a narration-backed shot plan cannot become a valid Film."""

# World-space distance between consecutive scenes. Procedural scene backdrops
# are 5400 units wide and the widest permitted camera view is ~2750 units from
# its centre, so scenes 6000 apart can never bleed into each other's frame.
SCENE_SPACING = 6000.0

_LABEL_STOPWORDS = frozenset({
    "the", "a", "an", "and", "but", "so", "then", "this", "that", "these", "those",
    "it", "its", "in", "on", "at", "of", "to", "for", "with", "as", "is", "are",
    "was", "were", "there", "here",
})
_LABEL_PUNCTUATION = string.punctuation + "\u201c\u201d\u2018\u2019\u2014\u2013\u2026\u0964\u0965"


def derive_scene_label(text: str, *, max_words: int = 6, max_chars: int = 38) -> str:
    """Short on-screen excerpt taken from the spoken line itself.

    Returns "" for blank or non-Latin text: the fallback's mono font has no
    Bengali/Arabic glyphs, so an empty label is safer than tofu boxes. The
    excerpt is the line's opening words, not a semantic summary.
    """
    if not isinstance(text, str):
        return ""
    if any(ch.isalpha() and ord(ch) > 0x24F for ch in text):
        return ""
    words = [w.strip(_LABEL_PUNCTUATION) for w in text.split()]
    words = [w for w in words if w]
    while len(words) > 1 and words[0].casefold() in _LABEL_STOPWORDS:
        words.pop(0)
    picked: list[str] = []
    for word in words[:max_words]:
        candidate = " ".join(picked + [word])
        if len(candidate) > max_chars:
            break
        picked.append(word)
    return " ".join(picked).upper()


# Candidate motifs per Director/theme intent, in preference order. The intent
# bounds the choice; script keywords only reorder within it.
_THEME_MOTIFS = {
    "illustrative": ("orbit", "rings", "wave", "bars", "network", "route"),
    "environment": ("orbit", "wave", "rings"),
    "question_reveal": ("rings", "network", "wave"),
    "character_action": ("wave", "rings", "orbit"),
    "diagram": ("network", "bars", "rings"),
    "map": ("route", "orbit", "wave"),
    "timeline": ("route", "bars", "wave"),
    "evidence": ("network", "route", "bars"),
}
_MOTIF_KEYWORDS = {
    "bars": ("percent", "%", "million", "billion", "thousand", "rate", "growth", "increase",
             "decrease", "average", "total", "number", "data", "statistic", "compare"),
    "orbit": ("orbit", "planet", "space", "star", "sun", "moon", "gravity", "solar",
              "galaxy", "universe", "earth", "sky", "cosmic"),
    "route": ("travel", "journey", "route", "path", "map", "distance", "miles", "kilometer",
              "across", "reached", "voyage", "migrat", "year", "century", "history"),
    "network": ("network", "connect", "system", "signal", "link", "structure", "cell",
                "atom", "chain", "relationship", "evidence", "document"),
    "wave": ("wave", "sound", "voice", "light", "frequency", "energy", "pulse", "vibrat",
             "speed", "wind", "ocean", "flow"),
    "rings": ("expand", "spread", "radiat", "ripple", "impact", "explo", "cycle", "circle",
              "core", "center", "centre", "why", "how", "what"),
}
_ACCENT_COUNT = 3


def select_procedural_motif(
    theme: str, text: str, index: int, previous: Optional[str] = None,
    *, subject: Optional[str] = None,
) -> tuple[str, int]:
    """Deterministically pick (motif, accent) for one procedural scene.

    An exact Director subject may select a dedicated illustrative motif
    (for example, Voyager 1 -> spacecraft, communications satellite -> satellite). Otherwise keyword hits in the spoken
    line rank the intent's candidate motifs; with no hits a stable hash rotates
    the choice. Generic choices avoid ``previous`` when possible. Subject routing
    is a curated visual hint, not image recognition or factual verification.
    """
    subject_text = (subject or "").casefold()
    if any(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", subject_text)
           for term in ("voyager 1", "voyager 2", "spacecraft", "space probe", "interstellar probe")):
        digest = int(hashlib.sha256((text or "").casefold().encode("utf-8")).hexdigest()[:8], 16)
        return "spacecraft", (digest + index) % _ACCENT_COUNT
    if any(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", subject_text)
           for term in ("satellite", "orbiter")):
        digest = int(hashlib.sha256((text or "").casefold().encode("utf-8")).hexdigest()[:8], 16)
        return "satellite", (digest + index) % _ACCENT_COUNT
    candidates = _THEME_MOTIFS.get(theme, _THEME_MOTIFS["illustrative"])
    lowered = (text or "").casefold()
    digest = int(hashlib.sha256(lowered.encode("utf-8")).hexdigest()[:8], 16)
    scored = []
    for position, motif in enumerate(candidates):
        hits = sum(1 for word in _MOTIF_KEYWORDS[motif] if word in lowered)
        if motif == "bars" and any(ch.isdigit() for ch in lowered):
            hits += 2
        scored.append((-hits, position, motif))
    scored.sort()
    if scored[0][0] == 0:  # no script signal: rotate deterministically
        rotation = (digest + index) % len(candidates)
        ordered = list(candidates[rotation:] + candidates[:rotation])
    else:
        ordered = [motif for _hits, _pos, motif in scored]
    motif = next((m for m in ordered if m != previous), ordered[0])
    return motif, (digest + index) % _ACCENT_COUNT


class _AnimatedFilmPrint:
    """Apply one shot's normalized element tracks to its single Film visual.

    The Film builder currently binds one primary visual per Director shot. The
    stable element target ID for that visual is therefore "visual". x/y follow
    the composition contract's normalized top-left origin; width is normalized
    to the 3200-world-unit canvas. The wrapper keeps the upstream Print
    implementation intact and evaluates motion per render frame. A missing
    bounds value deliberately disables stale static bounds culling while moving.
    """

    SUPPORTED_PROPERTIES = frozenset({"x", "y", "width", "rotation_degrees", "opacity"})
    WORLD_WIDTH = 3200.0
    WORLD_HEIGHT = 1800.0

    def __init__(self, item, motion, *, start_seconds, fps, target_id="visual", width_scale=1.0):
        self.item = item
        self.motion = motion
        # Full-frame (cover) images draw wider than the Director's 2500-unit base
        # print. Element width tracks are authored against that base, so the drawn
        # width is scaled while position maths keeps using the unscaled fraction.
        self.width_scale = float(width_scale) if width_scale and width_scale > 0 else 1.0
        self.start_seconds = float(start_seconds)
        self.fps = int(fps)
        self.target_id = target_id
        self.z = item.z
        self.t_in = item.t_in
        self.t_out = item.t_out
        self.sfx = item.sfx
        self._base = (item.x, item.y, item.w, item.rot)
        self._last_transform = self._base

    def __getattr__(self, name):
        return getattr(self.item, name)

    @property
    def x(self):
        return self._last_transform[0]

    @property
    def y(self):
        return self._last_transform[1]

    @property
    def w(self):
        return self._last_transform[2]

    @property
    def rot(self):
        return self._last_transform[3]

    def outer(self, res):
        original = (self.item.x, self.item.y, self.item.w, self.item.rot)
        try:
            self.item.x, self.item.y, self.item.w, self.item.rot = self._last_transform
            return self.item.outer(res)
        finally:
            self.item.x, self.item.y, self.item.w, self.item.rot = original

    def visible(self, t):
        return self.item.visible(t)

    def bounds(self, res):
        return None

    def cues(self):
        return self.item.cues()

    def shakes(self):
        return self.item.shakes()

    def draw(self, canvas, res, t):
        frame = int(max(0, round((t - self.start_seconds) * self.fps)))
        frame = min(frame, self.motion.duration_frames - 1)
        evaluated = evaluate_scene_motion(self.motion, frame)
        x, y, width, rotation = self._base
        opacity = 1.0
        x_position = y_position = None
        width_fraction = width / self.WORLD_WIDTH / self.width_scale
        for value in evaluated.values:
            if value.target_type != "element" or value.target_id != self.target_id:
                continue
            prop = value.property_name
            if prop == "x":
                x_position = value.value
            elif prop == "y":
                y_position = value.value
            elif prop == "width":
                width_fraction = value.value
                width = self.WORLD_WIDTH * value.value * self.width_scale
            elif prop == "rotation_degrees":
                rotation = value.value
            elif prop == "opacity":
                opacity = value.value

        if x_position is not None:
            x = self._base[0] + (x_position + width_fraction / 2 - 0.5) * self.WORLD_WIDTH
        if y_position is not None:
            _, base_height = self.item.size(res)
            height_fraction = base_height / self.WORLD_HEIGHT / self.width_scale
            y = self._base[1] + (y_position + height_fraction / 2 - 0.5) * self.WORLD_HEIGHT

        self._last_transform = (x, y, width, rotation)
        original = (self.item.x, self.item.y, self.item.w, self.item.rot)
        try:
            self.item.x, self.item.y, self.item.w, self.item.rot = x, y, width, rotation
            if opacity < 1.0:
                if opacity <= 0:
                    return
                canvas.saveLayerAlpha(None, int(round(255 * opacity)))
                try:
                    self.item.draw(canvas, res, t)
                finally:
                    canvas.restore()
            else:
                self.item.draw(canvas, res, t)
        finally:
            self.item.x, self.item.y, self.item.w, self.item.rot = original




@dataclass(frozen=True)
class CinematicSkillVisualLayer:
    """One independently supplied transparent layer for a 2.5D shot."""

    element_id: str
    image_path: str
    depth: float
    x: float = 0.0
    y: float = 0.0
    width: float = 1.0
    height: float = 1.0
    layer_order: int = 0

    def __post_init__(self):
        if not isinstance(self.element_id, str) or not self.element_id.strip() or len(self.element_id) > 128:
            raise CinematicSkillFilmBuildError("layer element_id must be a non-empty identifier")
        if not isinstance(self.image_path, str) or not self.image_path.strip():
            raise CinematicSkillFilmBuildError("layer image_path must be a non-empty local path")
        for name in ("depth", "x", "y", "width", "height"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                raise CinematicSkillFilmBuildError(f"layer {name} must be a finite number")
            if not 0.0 <= float(value) <= 1.0:
                raise CinematicSkillFilmBuildError(f"layer {name} must be between 0 and 1")
        if self.width <= 0 or self.height <= 0 or self.x + self.width > 1 or self.y + self.height > 1:
            raise CinematicSkillFilmBuildError("layer bounds must form a positive rectangle inside the normalized canvas")
        if isinstance(self.layer_order, bool) or not isinstance(self.layer_order, int):
            raise CinematicSkillFilmBuildError("layer_order must be an integer")


@dataclass(frozen=True)
class CinematicSkillShot:
    """Optional visual direction for one narration line.

    kind: card | title | counter | image | map | diagram | timeline | evidence | character_action | motion. Coordinates are generated
    by the builder so callers cannot accidentally create an unbounded layout.
    """

    line_id: int
    kind: str = "card"
    title: Optional[str] = None
    body: tuple[str, ...] = ()
    emphasis_word: Optional[str] = None
    counter_value: Optional[int] = None
    counter_prefix: str = ""
    counter_suffix: str = ""
    counter_caption: Optional[str] = None
    director_shot_id: Optional[str] = None
    image_path: Optional[str] = None
    camera_preset: str = "standard"
    scene_motion: Optional[SceneMotion] = None
    procedural_theme: Optional[str] = None
    subject: Optional[str] = None
    visual_layers: tuple[CinematicSkillVisualLayer, ...] = ()
    # Exact Director subject phrase (not the derived caption). Used as the hub of a
    # script-specific concept diagram; never invented by the builder.
    visual_subject: Optional[str] = None


class CinematicSkillFilmBuilder:
    """Build an upstream Film from exact Voxora line timings and optional shot cues."""

    SUPPORTED_KINDS = frozenset({"card", "title", "counter", "image", "map", "diagram", "timeline", "evidence", "character_action", "motion"})
    PROCEDURAL_THEMES = frozenset({"question_reveal", "map", "diagram", "evidence", "timeline", "character_action", "environment", "illustrative"})
    CAMERA_PRESETS = {
        "standard": (1.0, 1750, 0.48),
        "reveal": (1.12, 1500, 0.52),
        "map_wide": (0.86, 2050, 0.42),
        "diagram_focus": (1.08, 1600, 0.48),
        "evidence_detail": (1.22, 1350, 0.56),
        "timeline_wide": (0.92, 1950, 0.44),
        "action": (1.05, 1600, 0.50),
        "environment_wide": (0.88, 2100, 0.42),
    }

    IMAGE_FITS = frozenset({"print", "cover"})
    # Landscape-ish stills fill the 16:9 frame; portrait/square ones would be
    # cropped too hard, so they keep the framed print treatment.
    COVER_MIN_ASPECT = 1.2
    COVER_MAX_ASPECT = 3.0
    COVER_MAX_WIDTH = 5600.0   # stays clear of the neighbouring scene (SCENE_SPACING)

    @staticmethod
    def _stage_image(narration_doc, image_path: str, *, preserve_alpha: bool = False) -> tuple[str, float]:
        """Copy a verified local still into the temporary Film project context."""
        if not isinstance(image_path, str) or not image_path.strip():
            raise CinematicSkillFilmBuildError("image shots require a non-empty image_path")
        source = Path(image_path).expanduser()
        if source.is_symlink():
            raise CinematicSkillFilmBuildError("symbolic-link visual assets are not accepted")
        try:
            source = source.resolve(strict=True)
            if not source.is_file():
                raise CinematicSkillFilmBuildError("visual asset must be a regular file")
            if source.stat().st_size <= 0 or source.stat().st_size > 100 * 1024 * 1024:
                raise CinematicSkillFilmBuildError("visual asset is empty or exceeds the 100 MiB limit")
        except OSError as exc:
            raise CinematicSkillFilmBuildError(f"visual asset is unavailable: {exc}") from exc

        raw_project_dir = getattr(narration_doc, "dir", None)
        raw_prep_dir = getattr(narration_doc, "prep", None)
        if raw_project_dir is None or raw_prep_dir is None:
            raise CinematicSkillFilmBuildError(
                "image shots require a narration document with project dir and prep paths"
            )
        if Path(raw_project_dir).expanduser().is_symlink() or Path(raw_prep_dir).expanduser().is_symlink():
            raise CinematicSkillFilmBuildError("Cinematic Skill project paths must not be symbolic links")
        project_dir = Path(raw_project_dir).expanduser().resolve()
        prep_dir = Path(raw_prep_dir).expanduser().resolve()
        try:
            prep_dir.relative_to(project_dir)
        except ValueError:
            raise CinematicSkillFilmBuildError("Cinematic Skill asset staging must remain inside its project workspace") from None

        photos_dir = prep_dir / "photos"
        if photos_dir.is_symlink():
            raise CinematicSkillFilmBuildError("visual staging directory must not be a symbolic link")
        photos_dir.mkdir(parents=True, exist_ok=True)

        digest = hashlib.sha256()
        try:
            with source.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
        except OSError as exc:
            raise CinematicSkillFilmBuildError(f"could not read visual asset: {exc}") from exc
        key = "voxora_" + digest.hexdigest()[:24]
        target = photos_dir / (f"{key}.png" if preserve_alpha else f"{key}.jpg")

        if target.is_symlink():
            raise CinematicSkillFilmBuildError("staged visual asset path must not be a symbolic link")
        try:
            from PIL import Image, ImageOps
        except (ImportError, OSError) as exc:
            raise CinematicSkillFilmBuildError(
                "Pillow is required to stage Director still images"
            ) from exc
        if not target.is_file():
            temporary = None
            try:
                with Image.open(source) as original:
                    image = ImageOps.exif_transpose(original)
                    width, height = image.size
                    if width <= 0 or height <= 0 or width * height > 40_000_000:
                        raise CinematicSkillFilmBuildError(
                            "visual asset dimensions exceed the 40-megapixel staging limit"
                        )
                    image.load()
                    if preserve_alpha:
                        prepared = image.convert("RGBA")
                    elif image.mode in ("RGBA", "LA", "P"):
                        rgba = image.convert("RGBA")
                        prepared = Image.new("RGB", rgba.size, (235, 228, 214))
                        prepared.paste(rgba, mask=rgba.getchannel("A"))
                        rgba.close()
                    else:
                        prepared = image.convert("RGB")
                    prepared.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
                    suffix = ".png" if preserve_alpha else ".jpg"
                    fd, temp_name = tempfile.mkstemp(prefix=".voxora-image-", suffix=suffix, dir=str(photos_dir))
                    os.close(fd)
                    temporary = Path(temp_name)
                    try:
                        if preserve_alpha:
                            prepared.save(temporary, format="PNG", optimize=False)
                        else:
                            prepared.save(temporary, format="JPEG", quality=93, optimize=False)
                        width, height = prepared.size
                    finally:
                        prepared.close()
            except (OSError, ValueError, Image.DecompressionBombError) as exc:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
                raise CinematicSkillFilmBuildError(f"visual asset is not a supported readable image: {exc}") from exc
            try:
                os.replace(temporary, target)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        else:
            try:
                with Image.open(target) as prepared:
                    width, height = prepared.size
            except OSError as exc:
                raise CinematicSkillFilmBuildError(f"staged visual asset is corrupt: {exc}") from exc

        metadata_path = photos_dir / "meta.json"
        if metadata_path.is_symlink():
            raise CinematicSkillFilmBuildError("visual metadata path must not be a symbolic link")
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.is_file() else {}
        except (OSError, json.JSONDecodeError) as exc:
            raise CinematicSkillFilmBuildError(f"prepared visual metadata is invalid: {exc}") from exc
        if not isinstance(metadata, dict):
            raise CinematicSkillFilmBuildError("prepared visual metadata must be an object")
        metadata[key] = {"w": width, "h": height, "kind": "photo"}
        fd, temp_meta_name = tempfile.mkstemp(prefix=".voxora-meta-", suffix=".json", dir=str(photos_dir))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(metadata, stream, ensure_ascii=False, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_meta_name, metadata_path)
        finally:
            Path(temp_meta_name).unlink(missing_ok=True)
        narration_doc.meta = metadata
        return key, width / height

    def __init__(self, *, engine_module=None, script_scenes: bool = True, image_fit: str = "print"):
        if image_fit not in self.IMAGE_FITS:
            raise ValueError("image_fit must be 'print' or 'cover'")
        # "print": a pinned, bordered photo on the board (original look).
        # "cover": still images fill the whole frame, no border, pin or label bar.
        self._image_fit = image_fit
        # Dependency injection keeps tests and the core Voxora install independent
        # of the optional NumPy/Skia runtime.
        self._engine_module = engine_module
        # When True, shots with no verified still and recognisable script content
        # (years, quantities, comparisons, steps, named terms) render as a
        # script-specific infographic instead of a generic abstract motif.
        self._script_scenes = bool(script_scenes)

    def _cover_width_scale(self, shot, aspect):
        """Width multiplier (vs the 2500-unit base print) so a still covers the camera view.

        Accounts for the lowest authored camera zoom, camera pan and roll, and any
        element width track, so no board edge shows during the Director's motion.
        Returns None when this image should keep the framed print treatment.
        """
        if self._image_fit != "cover" or shot.kind != "image":
            return None
        if not (self.COVER_MIN_ASPECT <= aspect <= self.COVER_MAX_ASPECT):
            return None
        # Track widths and pans are normalised to the 3200x1800 layout canvas, but
        # the renderer's camera sees 3840x2160 world units at zoom 1.0.
        base_w, world_w, world_h = 2500.0, 3200.0, 1800.0
        view_w0, view_h0 = 3840.0, 2160.0
        min_zoom, max_pan_x, max_pan_y, max_roll = 1.0, 0.0, 0.0, 0.0
        min_width = base_w
        motion = getattr(shot, "scene_motion", None)
        if motion is None:
            min_zoom = min(min_zoom, self.CAMERA_PRESETS.get(shot.camera_preset, (1.0,))[0])
        for track in (motion.tracks if motion else ()):
            values = [float(k.value) for k in track.keyframes]
            if not values:
                continue
            if track.target_type == "camera":
                if track.property_name == "zoom":
                    min_zoom = min(min_zoom, min(values))
                elif track.property_name == "pan_x":
                    max_pan_x = max(max_pan_x, max(abs(v) for v in values))
                elif track.property_name == "pan_y":
                    max_pan_y = max(max_pan_y, max(abs(v) for v in values))
                elif track.property_name == "rotation_degrees":
                    max_roll = max(max_roll, max(abs(v) for v in values))
            elif track.target_id == "visual":
                if track.property_name == "width":
                    min_width = min(min_width, world_w * min(values))
                elif track.property_name == "rotation_degrees":
                    max_roll = max(max_roll, max(abs(v) for v in values))
        min_zoom = max(min_zoom, 0.5)
        view_w, view_h = view_w0 / min_zoom, view_h0 / min_zoom
        theta = math.radians(min(max_roll, 20.0))
        need_w = view_w * math.cos(theta) + view_h * math.sin(theta) + 2.0 * max_pan_x * view_w
        need_h = view_w * math.sin(theta) + view_h * math.cos(theta) + 2.0 * max_pan_y * view_h
        need_width = max(need_w, need_h * aspect) * 1.04   # small margin for shake/blur
        need_width = min(need_width, self.COVER_MAX_WIDTH)
        # The track-driven width is min_width at its smallest, so scale from that.
        return max(1.0, need_width / max(min_width, 1.0))

    def _engine(self):
        if self._engine_module is not None:
            return self._engine_module
        try:
            from app.universal.cinematic_skill import engine
        except (ImportError, OSError) as exc:
            raise CinematicSkillFilmBuildError(
                "Cinematic Skill's optional local runtime is unavailable; "
                "install requirements-cinematic-skill.txt to use this renderer"
            ) from exc
        return engine

    @staticmethod
    def _wrap_lines(text: str, *, width: int = 38, max_lines: int = 5) -> tuple[str, ...]:
        if not isinstance(text, str) or not text.strip():
            raise CinematicSkillFilmBuildError("shot body text must be non-empty")
        lines = tuple(textwrap.wrap(
            " ".join(text.split()), width=width, break_long_words=False,
            break_on_hyphens=False,
        ))
        if not lines:
            raise CinematicSkillFilmBuildError("shot body text must be non-empty")
        if len(lines) > max_lines:
            raise CinematicSkillFilmBuildError(
                f"shot body needs {len(lines)} lines; maximum is {max_lines}. "
                "Split the narration into shorter timed lines instead of dropping script text."
            )
        return lines

    @staticmethod
    def _script_scene_items(narration_doc, line, content: ScriptSceneContent) -> list[dict]:
        """Engine item dicts with reveal times.

        A reveal uses the measured start of the exact spoken token when word
        alignment exists. Without it there is no interpolation of word timing:
        items are revealed on an explicit, evenly spaced schedule inside the line.
        """
        count = len(content.items)
        duration = line.end_seconds - line.start_seconds
        step = max(0.3, (duration - 0.9) / max(1, count))

        # ScriptScene layouts may reorder items for visual clarity (for example,
        # timeline years are sorted chronologically). If measured word cues are
        # unavailable, fallback reveals must still follow the order spoken in
        # the narration rather than the layout's display order.
        spoken_words = [
            re.sub(r"[^\\w]", "", raw, flags=re.UNICODE).casefold()
            for raw in (getattr(line, "spoken_text", "") or getattr(line, "caption", "") or "").split()
        ]
        spoken_positions = []
        for index, item in enumerate(content.items):
            token = re.sub(r"[^\\w]", "", item.token, flags=re.UNICODE).casefold()
            matches = [pos for pos, word in enumerate(spoken_words) if word == token]
            position = matches[item.nth] if item.nth < len(matches) else len(spoken_words) + index
            spoken_positions.append((position, index))
        fallback_order = {
            item_index: rank
            for rank, (_position, item_index) in enumerate(sorted(spoken_positions))
        }

        out: list[dict] = []
        for k, item in enumerate(content.items):
            reveal = None
            try:
                reveal = float(narration_doc.W(line.line_id, item.token, item.nth))
            except CinematicSkillTimingError:  # no alignment/token for this item: use the schedule
                reveal = None
            if reveal is None or not (line.start_seconds <= reveal < line.end_seconds):
                reveal = line.start_seconds + min(
                    0.3 + fallback_order[k] * step, max(0.0, duration - 0.35),
                )
            out.append({
                "label": item.label, "text": item.text, "number": item.number,
                "prefix": item.prefix, "suffix": item.suffix, "decimals": item.decimals,
                "animate": item.animate, "value": item.value, "unit": item.unit,
                "reveal": round(reveal, 3),
            })
        return out

    def build(
        self,
        narration_doc,
        shots: Optional[Sequence[CinematicSkillShot]] = None,
        *,
        look: str = "wall",
        fps: int = 30,
    ):
        """Return an upstream Film; supplied narration timings remain authoritative.

        When shots are omitted, one abstract procedural motion scene is generated
        per measured narration line. Optional emphasis words use exact doc.W() timestamps.
        """
        if not hasattr(narration_doc, "lines") or not hasattr(narration_doc, "duration"):
            raise CinematicSkillFilmBuildError(
                "narration_doc must expose measured lines and total duration"
            )
        if isinstance(fps, bool) or not isinstance(fps, int) or not 1 <= fps <= 60:
            raise CinematicSkillFilmBuildError("fps must be an integer from 1 to 60")

        lines = tuple(narration_doc.lines.values())
        if not lines:
            raise CinematicSkillFilmBuildError("at least one narration line is required")
        if any(line.end_seconds > narration_doc.duration for line in lines):
            raise CinematicSkillFilmBuildError("narration line exceeds the declared duration")

        if shots is None:
            shot_by_id = {}
        else:
            parsed = tuple(shots)
            if not all(isinstance(item, CinematicSkillShot) for item in parsed):
                raise CinematicSkillFilmBuildError(
                    "shots must contain CinematicSkillShot values"
                )
            shot_by_id = {item.line_id: item for item in parsed}
            if len(shot_by_id) != len(parsed):
                raise CinematicSkillFilmBuildError("each narration line may have only one shot")
            unknown = set(shot_by_id) - set(narration_doc.lines)
            if unknown:
                raise CinematicSkillFilmBuildError(
                    f"shot plan references unknown narration line IDs: {sorted(unknown)}"
                )

        engine = self._engine()
        film = engine.Film(duration=narration_doc.duration, fps=fps, look=look)
        film.auto_cues = True
        film.auto_whoosh = True

        previous_motif: Optional[str] = None
        for index, line in enumerate(lines):
            # A scene owns the timeline from its own start until the next line
            # starts (or the film ends), so narration pauses never expose the
            # board. The first scene also covers any lead-in silence from t=0.
            next_start = (
                lines[index + 1].start_seconds if index + 1 < len(lines)
                else narration_doc.duration
            )
            span_start = 0.0 if index == 0 else line.start_seconds
            span_end = max(line.end_seconds, next_start)
            last_key: Optional[tuple] = None

            def key(time_seconds, cx, cy, zoom_value, radius, strength_value, rotation_degrees=0.0):
                nonlocal last_key
                shot_kwargs = {"radius": radius, "strength": strength_value}
                if rotation_degrees:
                    shot_kwargs["rot"] = rotation_degrees
                film.shot(time_seconds, cx, cy, zoom_value, **shot_kwargs)
                last_key = (
                    time_seconds, cx, cy, zoom_value, radius, strength_value,
                    rotation_degrees,
                )

            shot = shot_by_id.get(line.line_id, CinematicSkillShot(
                line_id=line.line_id,
                kind="motion",
                title=f"SCENE {index + 1:02d}",
                procedural_theme="illustrative",
            ))
            if shot.kind not in self.SUPPORTED_KINDS:
                raise CinematicSkillFilmBuildError(
                    f"unsupported visual kind {shot.kind!r}; "
                    f"choose one of {sorted(self.SUPPORTED_KINDS)}"
                )
            if shot.camera_preset not in self.CAMERA_PRESETS:
                raise CinematicSkillFilmBuildError(
                    f"unsupported camera preset {shot.camera_preset!r}; "
                    f"choose one of {sorted(self.CAMERA_PRESETS)}"
                )
            visual_kinds = {
                "image", "map", "diagram", "timeline", "evidence",
                "character_action", "motion",
            }
            if shot.visual_layers and shot.image_path is not None:
                raise CinematicSkillFilmBuildError("a shot cannot combine image_path and visual_layers")
            if shot.visual_layers and shot.kind not in visual_kinds:
                raise CinematicSkillFilmBuildError("visual_layers are only valid for visual shot kinds")
            if shot.image_path is not None and shot.kind not in visual_kinds:
                raise CinematicSkillFilmBuildError(
                    "image_path is only valid for visual shot kinds"
                )
            if shot.procedural_theme is not None and shot.procedural_theme not in self.PROCEDURAL_THEMES:
                raise CinematicSkillFilmBuildError(
                    f"unsupported procedural theme {shot.procedural_theme!r}"
                )

            x = index * SCENE_SPACING
            y = 0.0
            zoom, radius, strength = self.CAMERA_PRESETS[shot.camera_preset]
            if shot.scene_motion is None:
                if index == 0 and line.start_seconds > 1e-6:
                    key(0.0, x, y, zoom, radius, strength)
                key(line.start_seconds, x, y, zoom, radius, strength)
            else:
                motion = shot.scene_motion
                if not isinstance(motion, SceneMotion):
                    raise CinematicSkillFilmBuildError(
                        "scene_motion must be a validated SceneMotion value"
                    )
                expected_scene_id = "director-" + hashlib.sha256(
                    (shot.director_shot_id or "").encode("utf-8")
                ).hexdigest()[:16]
                if motion.scene_id != expected_scene_id:
                    raise CinematicSkillFilmBuildError(
                        "Director scene motion does not match the shot provenance"
                    )
                if motion.duration_frames < 2:
                    raise CinematicSkillFilmBuildError(
                        "Director scene motion must contain at least two frames"
                    )
                try:
                    camera_tracks = {
                        track.property_name: track
                        for track in motion.tracks
                        if (
                            track.target_type == "camera"
                            and track.target_id == "camera"
                            and track.property_name in {"zoom", "pan_x", "pan_y", "rotation_degrees"}
                        )
                    }
                    zoom_track = camera_tracks.get("zoom")
                    if zoom_track is None:
                        raise ValueError("Director motion requires camera zoom keys")
                    # Preserve every authored camera keyframe, not only the
                    # endpoints. The Film spline now receives the Director's
                    # intermediate framing beats as real render-time camera keys.
                    camera_frames = sorted({
                        0,
                        motion.duration_frames - 1,
                        *(
                            keyframe.frame
                            for track in camera_tracks.values()
                            for keyframe in track.keyframes
                        ),
                    })
                    viewport_width, viewport_height = 3200.0, 1800.0
                    end_time = min(
                        line.end_seconds - (1.0 / fps),
                        line.start_seconds + (motion.duration_frames - 1) / fps,
                    )
                    previous_time = None
                    for frame in camera_frames:
                        frame_motion = evaluate_scene_motion(motion, frame)
                        zoom_value = frame_motion.value_for("camera", "camera", "zoom")
                        if zoom_value is None:
                            raise ValueError("Director motion requires camera zoom keys")
                        pan_x = frame_motion.value_for("camera", "camera", "pan_x") or 0.0
                        pan_y = frame_motion.value_for("camera", "camera", "pan_y") or 0.0
                        rotation_degrees = frame_motion.value_for(
                            "camera", "camera", "rotation_degrees",
                        )
                        if rotation_degrees is None:
                            rotation_degrees = 0.0
                        # Keep the final key one output frame before the narration
                        # boundary. Intermediate keys retain their measured frame.
                        if frame == 0:
                            key_time = line.start_seconds
                        elif frame == motion.duration_frames - 1:
                            key_time = end_time
                        else:
                            key_time = line.start_seconds + frame / fps
                            if key_time >= end_time:
                                continue
                        if previous_time is not None and key_time <= previous_time:
                            continue
                        camera_x = x - pan_x * viewport_width / zoom_value
                        camera_y = y - pan_y * viewport_height / zoom_value
                        if frame == 0 and index == 0 and line.start_seconds > 1e-6:
                            key(0.0, camera_x, camera_y, zoom_value,
                                1600.0 / zoom_value, strength)
                        key(key_time, camera_x, camera_y, zoom_value,
                            1600.0 / zoom_value, strength, rotation_degrees)
                        previous_time = key_time
                except (TypeError, ValueError) as exc:
                    raise CinematicSkillFilmBuildError(
                        f"Director camera motion is invalid: {exc}"
                    ) from exc

            # Hold the final framing through the pause so the camera never
            # drifts across empty board toward a scene that has not started.
            if last_key is not None:
                hold_time = span_end - 1.0 / fps
                if hold_time > last_key[0] + 1e-6:
                    key(hold_time, *last_key[1:])

            # Every scene owns an opaque backdrop for its whole interval. Procedural
            # scenes draw their own; stills, cards, titles and counters get a plate so
            # the light board never shows at the camera cut or around a desaturated still.
            if not (shot.kind in visual_kinds and not shot.visual_layers and shot.image_path is None):
                film.add(engine.ScenePlate(x=x, y=y, t_in=span_start, t_out=span_end))

            if shot.kind in visual_kinds:
                if shot.visual_layers:
                    layers = tuple(shot.visual_layers)
                    if len(layers) < 2 or not all(isinstance(layer, CinematicSkillVisualLayer) for layer in layers):
                        raise CinematicSkillFilmBuildError("layered parallax requires at least two validated visual layers")
                    if len({layer.element_id for layer in layers}) != len(layers):
                        raise CinematicSkillFilmBuildError("visual layer element IDs must be unique")
                    if len({layer.depth for layer in layers}) < 2:
                        raise CinematicSkillFilmBuildError("visual layers require at least two distinct depth values")
                    if shot.scene_motion is None:
                        raise CinematicSkillFilmBuildError("layered parallax requires Director camera motion")
                    elements = tuple(
                        CompositionElement(
                            element_id=layer.element_id,
                            asset_id="asset-" + layer.element_id,
                            transform=VisualTransform(
                                x=layer.x, y=layer.y, width=layer.width, height=layer.height,
                            ),
                            layer_order=layer.layer_order,
                            fit_mode="stretch",
                            metadata={"depth": layer.depth},
                        )
                        for layer in layers
                    )
                    composition = SceneComposition(
                        composition_id="film-" + hashlib.sha256(
                            (shot.director_shot_id or str(line.line_id)).encode("utf-8")
                        ).hexdigest()[:16],
                        scene_id=shot.scene_motion.scene_id,
                        canvas=CompositionCanvas(3200, 1800),
                        elements=elements,
                    )
                    try:
                        parallax_motion = add_layered_parallax_tracks(
                            composition, shot.scene_motion,
                            depth_by_element={layer.element_id: layer.depth for layer in layers},
                        )
                    except ParallaxMotionError as exc:
                        raise CinematicSkillFilmBuildError(
                            f"layered parallax motion is invalid: {exc}"
                        ) from exc
                    for layer in sorted(layers, key=lambda item: item.layer_order):
                        key, aspect = self._stage_image(
                            narration_doc, layer.image_path, preserve_alpha=True,
                        )
                        expected_aspect = (layer.width * 3200.0) / (layer.height * 1800.0)
                        if abs(aspect - expected_aspect) > max(0.015, expected_aspect * 0.02):
                            raise CinematicSkillFilmBuildError(
                                f"layer {layer.element_id!r} image aspect does not match its declared bounds"
                            )
                        print_item = engine.Print(
                            key, x=x, y=y, w=3200.0 * layer.width,
                            t_in=line.start_seconds, t_out=span_end,
                            paper=False, pin=False, label=None, aspect=aspect,
                        )
                        film.add(_AnimatedFilmPrint(
                            print_item, parallax_motion,
                            start_seconds=line.start_seconds, fps=fps,
                            target_id=layer.element_id,
                        ))
                elif shot.image_path:
                    key, aspect = self._stage_image(narration_doc, shot.image_path)
                    cover_scale = self._cover_width_scale(shot, aspect)
                    if cover_scale is not None:
                        # Full-frame still: no paper border, pin or red label bar
                        # (the bar would sit below the frame and be cut off).
                        print_item = engine.Print(
                            key, x=x, y=y, w=2500.0 * cover_scale,
                            t_in=line.start_seconds, t_out=span_end,
                            paper=False, pin=False, border=0.0,
                            label=None, aspect=aspect,
                        )
                    else:
                        print_item = engine.Print(
                            key, x=x, y=y, w=2500,
                            t_in=line.start_seconds, t_out=span_end,
                            paper=(shot.kind == "evidence"),
                            pin=(shot.kind == "image"),
                            label=shot.title or None, aspect=aspect,
                        )
                    element_tracks = tuple(
                        track for track in (shot.scene_motion.tracks if shot.scene_motion else ())
                        if track.target_type == "element"
                    )
                    if element_tracks:
                        unsupported_targets = sorted({
                            track.target_id for track in element_tracks
                            if track.target_id != "visual"
                        })
                        if unsupported_targets:
                            raise CinematicSkillFilmBuildError(
                                "Director element motion targets must use the stable 'visual' ID "
                                "for this one-visual-per-shot Film adapter; unsupported targets: "
                                + ", ".join(unsupported_targets)
                            )
                        unsupported_properties = sorted({
                            track.property_name for track in element_tracks
                            if track.property_name not in _AnimatedFilmPrint.SUPPORTED_PROPERTIES
                        })
                        if unsupported_properties:
                            raise CinematicSkillFilmBuildError(
                                "Film Print cannot safely apply Director element properties: "
                                + ", ".join(unsupported_properties)
                            )
                        film_visual = _AnimatedFilmPrint(
                            print_item, shot.scene_motion,
                            start_seconds=line.start_seconds, fps=fps,
                            width_scale=cover_scale or 1.0,
                        )
                    else:
                        film_visual = print_item
                    film.add(film_visual)
                    if shot.kind == "evidence":
                        film.add(engine.FilmFrame(
                            film_visual,
                            t_in=min(line.end_seconds, line.start_seconds + 0.35),
                            t_out=span_end,
                        ))
                else:
                    element_tracks = tuple(
                        track for track in (shot.scene_motion.tracks if shot.scene_motion else ())
                        if track.target_type == "element"
                    )
                    if element_tracks:
                        raise CinematicSkillFilmBuildError(
                            "element motion requires a resolved visual layer; "
                            "procedural fallback supports scene-camera motion only"
                        )
                    theme = shot.procedural_theme or (
                        shot.kind if shot.kind in self.PROCEDURAL_THEMES else "illustrative"
                    )
                    line_text = getattr(line, "spoken_text", "") or getattr(line, "caption", "") or ""
                    motif, accent = select_procedural_motif(
                        theme, line_text, index, previous_motif,
                        subject=shot.subject,
                    )
                    content = None
                    if self._script_scenes and hasattr(engine, "ScriptScene"):
                        content = extract_scene_content(
                            line_text, intent=theme, subject=shot.visual_subject,
                        )
                    if content is not None:
                        # A single explicitly countable statistic gets the Skill's
                        # dedicated rolling Counter primitive. Keep years, decimals,
                        # scaled quantities and multi-value stats in ScriptScene so
                        # their exact formatting/meaning is preserved.
                        previous_motif = content.layout
                        counter_item = content.items[0] if len(content.items) == 1 else None
                        use_counter = (
                            shot.kind not in {"diagram", "timeline"}
                            and content.layout == "stats"
                            and counter_item is not None
                            and counter_item.animate
                            and counter_item.number is not None
                            and float(counter_item.number).is_integer()
                            and not counter_item.unit
                        )
                        if use_counter:
                            item_data = self._script_scene_items(
                                narration_doc, line, content,
                            )[0]
                            film.add(engine.Counter(
                                x=x,
                                y=y,
                                size=260,
                                value=int(counter_item.number),
                                t_in=item_data["reveal"],
                                t_out=span_end,
                                dur=min(1.3, max(0.35, line.end_seconds - item_data["reveal"])),
                                prefix=counter_item.prefix,
                                suffix=counter_item.suffix,
                                caption=counter_item.label,
                            ))
                        elif content.layout == "journey" and shot.kind == "map":
                            # This is an explicitly narrated schematic journey, not a
                            # geographic map. Coordinates are diagram layout positions,
                            # never guessed latitude/longitude or claims about a real route.
                            route_items = self._script_scene_items(
                                narration_doc, line, content,
                            )
                            if not hasattr(engine, "MapPin") or not hasattr(engine, "Route"):
                                raise CinematicSkillFilmBuildError(
                                    "Cinematic Skill engine lacks MapPin/Route primitives"
                                )
                            count = len(route_items)
                            points = [
                                (x + (k - (count - 1) / 2) * 520.0, y)
                                for k in range(count)
                            ]
                            for k, (item_data, point) in enumerate(zip(route_items, points)):
                                if k:
                                    previous = route_items[k - 1]
                                    route_start = previous["reveal"]
                                    route_end = item_data["reveal"]
                                    route_duration = max(0.25, min(0.9, route_end - route_start))
                                    film.add(engine.Route(
                                        a=points[k - 1],
                                        b=point,
                                        t_in=route_start,
                                        dur=route_duration,
                                        t_out=span_end,
                                    ))
                                film.add(engine.MapPin(
                                    x=point[0],
                                    y=point[1],
                                    label=item_data["label"],
                                    t_in=item_data["reveal"],
                                    t_out=span_end,
                                    size=0.78,
                                    label_size=54,
                                ))
                        else:
                            scene_items = self._script_scene_items(
                                narration_doc, line, content,
                            )
                            if shot.kind in {"diagram", "timeline"} and content.layout == "stats":
                                # Explicit structural visuals keep narrated values
                                # static; rolling counters belong to counter intent.
                                scene_items = [
                                    {**item, "animate": False} for item in scene_items
                                ]
                            film.add(engine.ScriptScene(
                                layout=content.layout,
                                items=scene_items,
                                subject="",
                                t_in=span_start,
                                t_out=span_end,
                                seed=index + 1,
                                x=x,
                                y=y,
                                accent=accent,
                            ))
                    elif shot.kind == "evidence":
                        # A missing source must not turn an evidence-intent shot
                        # into a decorative abstract motif. Show the narrated claim
                        # as a review card, without presenting it as verified proof.
                        if not hasattr(engine, "Card"):
                            raise CinematicSkillFilmBuildError(
                                "Cinematic Skill engine lacks the Card primitive required for evidence fallback"
                            )
                        body = shot.body or (line.caption or line.spoken_text,)
                        wrapped = tuple(
                            part for paragraph in body
                            for part in self._wrap_lines(paragraph)
                        )
                        if len(wrapped) > 5:
                            raise CinematicSkillFilmBuildError(
                                f"evidence claim for line {line.line_id} exceeds five body lines; "
                                "split it into shorter narration-backed shots"
                            )
                        film.add(engine.Card(
                            x=x, y=y, w=2920, h=1580,
                            t_in=span_start,
                            t_out=span_end,
                            title="CLAIM UNDER REVIEW",
                            lines=wrapped,
                            accent=(196, 151, 70),
                            title_size=170,
                            body_size=132,
                        ))
                    else:
                        previous_motif = motif
                        film.add(engine.ProceduralScene(
                            theme=theme,
                            subject=shot.subject or derive_scene_label(line_text) or shot.title or "",
                            t_in=span_start,
                            t_out=span_end,
                            seed=index + 1,
                            x=x,
                            y=y,
                            motif=motif,
                            accent=accent,
                        ))
            elif shot.kind == "card":
                body = shot.body or (line.caption or line.spoken_text,)
                wrapped = tuple(
                    part for paragraph in body
                    for part in self._wrap_lines(paragraph)
                )
                if len(wrapped) > 5:
                    raise CinematicSkillFilmBuildError(
                        f"shot for line {line.line_id} exceeds five body lines; "
                        "split its text into shorter narration-backed shots"
                    )
                film.add(engine.Card(
                    x=x, y=y, w=2920, h=1580,
                    t_in=line.start_seconds,
                    t_out=span_end,
                    title=shot.title or f"KEY IDEA {index + 1:02d}",
                    lines=wrapped,
                    accent=(112, 178, 182),
                    title_size=170,
                    body_size=132,
                ))
            elif shot.kind == "title":
                title = shot.title or line.caption or line.spoken_text
                film.add(engine.BigText(
                    text=title, x=x, y=y, size=190,
                    t_in=line.start_seconds, t_out=span_end,
                    font="cond", type_on=0.45, rules=True,
                ))
            else:
                if isinstance(shot.counter_value, bool) or not isinstance(shot.counter_value, int):
                    raise CinematicSkillFilmBuildError(
                        f"counter shot for line {line.line_id} requires an integer counter_value"
                    )
                film.add(engine.Counter(
                    x=x, y=y, size=260, value=shot.counter_value,
                    t_in=line.start_seconds, t_out=span_end,
                    dur=min(1.3, max(0.35, line.end_seconds - line.start_seconds)),
                    prefix=shot.counter_prefix, suffix=shot.counter_suffix,
                    caption=shot.counter_caption or shot.title,
                ))

            if shot.emphasis_word:
                word_time = narration_doc.W(line.line_id, shot.emphasis_word)
                if not line.start_seconds <= word_time < line.end_seconds:
                    raise CinematicSkillFilmBuildError(
                        f"measured emphasis cue for line {line.line_id} is outside its line"
                    )
                film.add(engine.BigText(
                    text=shot.emphasis_word, x=x, y=650, size=150,
                    t_in=word_time, t_out=line.end_seconds,
                    font="label", type_on=0.18, grunge=False,
                    bar=(222, 176, 52), bar_h=0.55,
                ))

        if not film.cam_keys:
            raise CinematicSkillFilmBuildError("no camera keys were generated")
        return film
