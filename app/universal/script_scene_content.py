"""Deterministic extraction of drawable content from one narration line (VXP-10.13).

When the Production Director has no verified still for a shot, the Film used to
draw a generic abstract motif that carried none of the script's content. This
module reads the line's *own* words and numbers and describes a script-specific
infographic instead: a timeline of the years mentioned, the quantities stated,
a same-unit comparison, a numbered sequence, a concept diagram of named terms
or a journey chain of named places.

Rules that keep it honest:
* Every label and value is copied from the line; nothing is looked up, inferred
  or invented. Bar heights are proportional to the extracted values only.
* Pure, local, dependency-free and deterministic: same text -> same content.
* Latin-script text only. Other scripts return ``None`` (the abstract fallback
  stays available) because the renderer's fonts have no such glyphs.
* This is lexical pattern extraction, not semantic understanding. A line with
  no recognisable structure returns ``None`` rather than a guessed layout.
"""
from __future__ import annotations

import re
import string
import unicodedata
from dataclasses import dataclass
from typing import Optional

TIMELINE = "timeline"
STATS = "stats"
COMPARE = "compare"
TERMS = "terms"
JOURNEY = "journey"
STEPS = "steps"
LAYOUTS = (TIMELINE, STATS, COMPARE, TERMS, JOURNEY, STEPS)

MAX_ITEMS = {TIMELINE: 5, STATS: 3, COMPARE: 3, TERMS: 6, JOURNEY: 5, STEPS: 5}
MAX_COMPARE_RATIO = 25.0

_PUNCT = string.punctuation + "\u201c\u201d\u2018\u2019\u2014\u2013\u2026"
_LEAD_KEEP = "$\u20ac\u00a3"
_TRAIL_KEEP = "%"
_CLAUSE_END = re.compile(r"[,;:.!?\u2026]+[\"')\]\u201d\u2019]*$")
_SENTENCE_END = re.compile(r"[.!?\u2026]+[\"')\]\u201d\u2019]*$")

_STOPWORDS = frozenset({
    "the", "a", "an", "and", "but", "or", "so", "of", "in", "on", "at", "to", "for", "with",
    "by", "from", "as", "is", "are", "was", "were", "be", "been", "it", "its", "that", "this",
    "these", "those", "than", "then", "there", "here", "which", "who", "whom", "while", "per",
    "about", "over", "under", "into", "onto", "after", "before", "during", "when", "where",
    "will", "would", "can", "could", "has", "have", "had", "not", "also", "only", "just",
})
_CONTEXT_DROP = frozenset({
    "in", "since", "by", "during", "until", "from", "around", "circa", "of", "the", "a", "an",
    "and", "that", "when", "while", "was", "were", "is", "are", "it", "its", "to", "at", "on",
})
_TRAILING_DROP = _CONTEXT_DROP - {"it"} | {"using", "with", "for", "about", "into", "than"}
_APPROX_BEFORE = frozenset({
    "about", "approximately", "roughly", "nearly", "almost", "over", "under", "only", "just",
    "exactly", "estimated",
})
_UNITISH = frozenset({
    "mile", "miles", "kilometer", "kilometers", "kilometre", "kilometres", "km", "meter",
    "meters", "metre", "metres", "feet", "foot", "inches", "inch", "kg", "kilograms", "tons",
    "tonnes", "pounds", "people", "dollars", "euros", "times", "percent", "degrees", "hours",
    "minutes", "seconds", "days", "weeks", "months", "voters", "cases", "units", "users",
})
_SCALE_DIGIT = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}

_NUM_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19,
}
_NUM_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90,
}
_NUM_BIG = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}
_NUMBER_WORDS = frozenset(_NUM_UNITS) | frozenset(_NUM_TENS) | frozenset(_NUM_BIG) | {"hundred"}

_STEP_MARKERS = frozenset({
    "first", "firstly", "second", "secondly", "third", "thirdly", "next", "then", "finally",
    "lastly",
})
_STEP_PRONOUNS = frozenset({"we", "you", "i", "they", "let's", "lets", "it", "that"})
_NOT_A_TERM = frozenset({
    "i", "the", "a", "an", "this", "that", "these", "those", "it", "its", "he", "she", "we",
    "they", "you", "his", "her", "their", "our", "my", "your", "and", "but", "or", "so", "if",
    "when", "while", "why", "how", "what", "who", "which", "where", "then", "there", "here",
    "imagine", "today", "yesterday", "tomorrow", "now", "first", "next", "finally", "also",
})

_YEAR = re.compile(r"^(1[0-9]{3}|20[0-9]{2})$")
_DECADE = re.compile(r"^(1[0-9]{2}0|20[0-9]0)s$")
_DIGITS = re.compile(r"^([$\u20ac\u00a3]?)([0-9][0-9,]*(?:\.[0-9]+)?)(%?)$")


@dataclass(frozen=True)
class ScriptSceneItem:
    """One drawable element. ``token``/``nth`` identify the exact spoken word that
    should trigger its reveal when measured word timings exist."""

    label: str
    token: str
    nth: int = 0
    text: str = ""            # display text for the headline value (year, number...)
    number: Optional[float] = None
    prefix: str = ""
    suffix: str = ""
    decimals: int = 0
    animate: bool = False      # count-up allowed (never for years)
    value: Optional[float] = None  # comparable magnitude (scale applied)
    unit: str = ""             # unit words that followed the number ("kilometers wide")
    lead: str = ""             # words that led into the number ("Triton is" -> "Triton")


@dataclass(frozen=True)
class ScriptSceneContent:
    layout: str
    items: tuple[ScriptSceneItem, ...]
    source_text: str


@dataclass
class _Tok:
    raw: str
    clean: str
    index: int
    clause_end: bool
    sentence_end: bool
    clause_start: bool = False
    nth: int = 0


def _norm(value: str) -> str:
    return "".join(
        ch for ch in value.casefold() if not unicodedata.category(ch).startswith("P")
    )


def _is_latin_only(text: str) -> bool:
    return not any(ch.isalpha() and ord(ch) > 0x24F for ch in text)


def _tokenize(text: str) -> list[_Tok]:
    tokens: list[_Tok] = []
    seen: dict[str, int] = {}
    for index, raw in enumerate(text.split()):
        clean = raw.lstrip("".join(c for c in _PUNCT if c not in _LEAD_KEEP)).rstrip(
            "".join(c for c in _PUNCT if c not in _TRAIL_KEEP)
        )
        if not clean.strip(_PUNCT):
            continue
        norm = _norm(raw)
        tok = _Tok(
            raw=raw, clean=clean, index=len(tokens),
            clause_end=bool(_CLAUSE_END.search(raw)),
            sentence_end=bool(_SENTENCE_END.search(raw)),
            nth=seen.get(norm, 0),
        )
        seen[norm] = seen.get(norm, 0) + 1
        tokens.append(tok)
    for i, tok in enumerate(tokens):
        tok.clause_start = i == 0 or tokens[i - 1].clause_end
    return tokens


def _is_alpha_word(word: str) -> bool:
    return bool(word) and all(ch.isalpha() or ch in "'-" for ch in word)


def _parse_number_words(tokens: list[_Tok], i: int) -> tuple[Optional[float], int]:
    total, current, consumed, used = 0.0, 0.0, 0, 0
    j = i
    while j < len(tokens):
        parts = tokens[j].clean.casefold().split("-")
        if not all(p in _NUMBER_WORDS for p in parts):
            if (
                tokens[j].clean.casefold() == "and" and used and j + 1 < len(tokens)
                and tokens[j + 1].clean.casefold().split("-")[0] in _NUMBER_WORDS
                and not tokens[j - 1].clause_end
            ):
                j += 1
                consumed += 1
                continue
            break
        for part in parts:
            if part in _NUM_UNITS:
                current += _NUM_UNITS[part]
            elif part in _NUM_TENS:
                current += _NUM_TENS[part]
            elif part == "hundred":
                current = (current or 1) * 100
            else:
                total += (current or 1) * _NUM_BIG[part]
                current = 0
        used += 1
        consumed += 1
        j += 1
        if tokens[j - 1].clause_end:
            break
    if not used:
        return None, 0
    value = total + current
    if used == 1 and value == 1:
        return None, 0  # "one of the planets", "no one": a pronoun, not a quantity
    return value, consumed


def _unit_key(label: str) -> str:
    """Whole unit phrase, singularised word by word: only identical units compare."""
    return " ".join(
        w[:-1] if len(w) > 3 and w.endswith("s") else w for w in label.casefold().split()
    )


@dataclass
class _Quantity:
    item: ScriptSceneItem
    kind: str       # "year" | "percent" | "plain"
    unit_key: str
    start: int


def _collect_unit_words(tokens: list[_Tok], j: int, prev_clause_end: bool) -> str:
    words: list[str] = []
    if prev_clause_end:
        return ""
    while j < len(tokens) and len(words) < 2:
        tok = tokens[j]
        word = tok.clean
        low = word.casefold()
        # "miles per hour": keep the full rate unit, never a truncated "miles".
        if (
            low == "per" and words and not tokens[j - 1].clause_end
            and j + 1 < len(tokens) and _is_alpha_word(tokens[j + 1].clean)
            and tokens[j + 1].clean.casefold() not in _STOPWORDS
        ):
            words.extend([word, tokens[j + 1].clean])
            break
        if (
            not _is_alpha_word(word) or low in _STOPWORDS or low in _NUMBER_WORDS
            or low in _STEP_MARKERS
        ):
            break
        words.append(word)
        j += 1
        if tok.clause_end:
            break
    return " ".join(words)


def _format_number(value: float) -> tuple[str, int]:
    if abs(value - round(value)) < 1e-9:
        return f"{int(round(value)):,}", 0
    decimals = min(2, len(f"{value:.6f}".rstrip("0").split(".")[1]))
    return f"{value:,.{decimals}f}", decimals


def _trim_label(words: list[str]) -> list[str]:
    words = list(words)
    while words and words[-1].casefold() in _TRAILING_DROP:
        words.pop()
    while words and words[0].casefold() in _CONTEXT_DROP:
        words.pop(0)
    return words


def _before_words(tokens: list[_Tok], start: int, max_words: int) -> list[str]:
    """Up to ``max_words`` words before ``start`` within the same clause."""
    before: list[str] = []
    k = start - 1
    while k >= 0 and len(before) < max_words:
        if tokens[k].clause_end:
            break
        low = tokens[k].clean.casefold()
        if _YEAR.match(tokens[k].clean) or (low in ("while", "whereas", "but", "and", "than") and before):
            break
        if low in ("while", "whereas", "but", "and", "than"):
            break
        before.append(tokens[k].clean)
        k -= 1
    before.reverse()
    return _trim_label(before)


def _context_label(tokens: list[_Tok], start: int, end: int, *, max_words: int = 4) -> str:
    """Words after the value (to the clause end); falls back to the words before it."""
    after: list[str] = []
    j = end
    prev_clause_end = tokens[end - 1].clause_end if end > 0 else False
    while j < len(tokens) and len(after) < max_words and not prev_clause_end:
        low = tokens[j].clean.casefold()
        if not after and low in _CONTEXT_DROP:
            prev_clause_end = tokens[j].clause_end
            j += 1
            continue
        if _YEAR.match(tokens[j].clean) or _DECADE.match(tokens[j].clean):
            break
        after.append(tokens[j].clean)
        prev_clause_end = tokens[j].clause_end
        j += 1
    after = _trim_label(after)
    if len(after) >= 2:
        return " ".join(after)
    before = _before_words(tokens, start, 5)
    return " ".join(before + after)


def _find_years(tokens: list[_Tok]) -> list[ScriptSceneItem]:
    years: list[ScriptSceneItem] = []
    seen: set[str] = set()
    for tok in tokens:
        clean = tok.clean
        is_decade = bool(_DECADE.match(clean))
        if not (_YEAR.match(clean) or is_decade):
            continue
        nxt = tokens[tok.index + 1].clean.casefold() if tok.index + 1 < len(tokens) else ""
        prev = tokens[tok.index - 1].clean.casefold() if tok.index else ""
        if not is_decade and (nxt in _UNITISH or prev in _APPROX_BEFORE or "," in tok.raw.strip(_PUNCT)):
            continue
        if clean in seen:
            continue
        seen.add(clean)
        years.append(ScriptSceneItem(
            label=_context_label(tokens, tok.index, tok.index + 1),
            token=tok.raw, nth=tok.nth, text=clean,
            value=float(clean[:4]), animate=False,
        ))
    return years


def _find_quantities(tokens: list[_Tok]) -> list[_Quantity]:
    out: list[_Quantity] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        clean = tok.clean
        match = _DIGITS.match(clean)
        value: Optional[float] = None
        consumed = 1
        prefix, suffix, number_text_value = "", "", None
        if match:
            cur, digits, pct = match.groups()
            if _YEAR.match(clean) and not (
                (tokens[i + 1].clean.casefold() in _UNITISH if i + 1 < len(tokens) else False)
                or (i > 0 and tokens[i - 1].clean.casefold() in _APPROX_BEFORE)
            ):
                i += 1
                continue
            if (
                i > 0 and tokens[i - 1].clean[:1].isupper() and not cur and not pct
                and re.fullmatch(r"[0-9]{1,2}", digits) and not tokens[i - 1].sentence_end
                and tokens[i - 1].clean.casefold() not in _STOPWORDS
                and tokens[i - 1].clean.casefold() not in _NOT_A_TERM
            ) or (i > 0 and tokens[i - 1].clean.casefold() == "step"):
                i += 1  # "Voyager 2": part of a name, not a quantity
                continue
            try:
                number_text_value = float(digits.replace(",", ""))
            except ValueError:
                i += 1
                continue
            value = number_text_value
            prefix = cur
            suffix = "%" if pct else ""
        else:
            word_value, used = _parse_number_words(tokens, i)
            if word_value is None:
                i += 1
                continue
            value, consumed = word_value, used
            number_text_value = value
        end = i + consumed
        scale_mult = 1.0
        kind = "plain"
        if suffix == "%":
            kind = "percent"
        if match and end < len(tokens) and not tokens[end - 1].clause_end:
            low = tokens[end].clean.casefold()
            if low in _SCALE_DIGIT:
                scale_mult = _SCALE_DIGIT[low]
                suffix = f" {tokens[end].clean}"
                end += 1
        if end < len(tokens) and not tokens[end - 1].clause_end:
            low = tokens[end].clean.casefold()
            if low == "percent":
                kind = "percent"
                suffix = "%"
                end += 1
        label = _collect_unit_words(
            tokens, end, tokens[end - 1].clause_end if end > 0 else False
        )
        unit = label
        lead = " ".join(_before_words(tokens, i, 3))
        if not label:
            # "Sales grew 40 percent": name the value by the words that lead into it.
            label = lead
        text, decimals = _format_number(number_text_value if match else value)
        if not match:
            number_text_value = value
            text, decimals = _format_number(value)
        display_number = number_text_value
        item = ScriptSceneItem(
            label=label, token=tok.raw, nth=tok.nth, unit=unit, lead=lead,
            text=f"{prefix}{text}{suffix}", number=display_number,
            prefix=prefix, suffix=suffix, decimals=decimals, animate=True,
            value=(number_text_value or 0.0) * scale_mult,
        )
        out.append(_Quantity(
            item=item, kind=kind,
            unit_key="%" if kind == "percent" else (prefix or _unit_key(label)),
            start=i,
        ))
        i = max(end, i + 1)
    return out


def _find_steps(tokens: list[_Tok]) -> list[ScriptSceneItem]:
    markers: list[int] = []
    for tok in tokens:
        low = tok.clean.casefold()
        starts = tok.clause_start or (
            tok.index > 0 and tokens[tok.index - 1].clean.casefold() in ("and", "but")
        )
        if low in _STEP_MARKERS and starts:
            markers.append(tok.index)
        elif low == "step" and starts and tok.index + 1 < len(tokens):
            markers.append(tok.index)
    steps: list[ScriptSceneItem] = []
    for n, start in enumerate(markers):
        stop = markers[n + 1] if n + 1 < len(markers) else len(tokens)
        words: list[str] = []
        j = start + 1
        if tokens[start].clean.casefold() == "step" and j < len(tokens):
            j += 1  # skip the step number
        while j < stop and len(words) < 6:
            low = tokens[j].clean.casefold()
            if not words and (low in _STEP_PRONOUNS or low in ("and",)):
                j += 1
                continue
            words.append(tokens[j].clean)
            if tokens[j].sentence_end:
                break
            j += 1
        while words and words[-1].casefold() in (_TRAILING_DROP | {"and", "or", "but", "so"}):
            words.pop()
        label = " ".join(words)
        if label:
            steps.append(ScriptSceneItem(label=label, token=tokens[start].raw, nth=tokens[start].nth))
    return steps


def _find_terms(tokens: list[_Tok], subject: Optional[str]) -> list[ScriptSceneItem]:
    runs: list[tuple[int, int]] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        word = tok.clean
        if (
            word[:1].isupper() and word.casefold() not in _NOT_A_TERM
        ):
            j = i + 1
            while j < len(tokens) and not tokens[j - 1].clause_end and (
                tokens[j].clean[:1].isupper()
                and tokens[j].clean.casefold() not in _NOT_A_TERM
            ):
                j += 1
            if j < len(tokens) and not tokens[j - 1].clause_end and re.fullmatch(
                r"[0-9]{1,2}", tokens[j].clean
            ):
                j += 1  # "Voyager 2"
            sentence_initial = tok.clause_start and (i == 0 or tokens[i - 1].sentence_end)
            nxt = tokens[i + 1].clean if i + 1 < len(tokens) else ""
            nxt2 = tokens[i + 2].clean if i + 2 < len(tokens) else ""
            listed = nxt[:1].isupper() or (
                nxt.casefold() in ("and", "or") and nxt2[:1].isupper()
            )
            if not sentence_initial or j - i > 1 or listed:
                runs.append((i, j))
            i = j
        else:
            i += 1
    terms: list[ScriptSceneItem] = []
    seen: set[str] = set()
    if subject:
        low = subject.casefold()
        for idx, tok in enumerate(tokens):
            if tok.clean.casefold() == low.split()[0]:
                terms.append(ScriptSceneItem(label=subject.strip(), token=tok.raw, nth=tok.nth))
                seen.add(low)
                break
    for start, end in runs:
        label = " ".join(t.clean for t in tokens[start:end])
        key = label.casefold()
        if key in seen or any(key in s or s in key for s in seen if len(s) > 3 and len(key) > 3):
            continue
        seen.add(key)
        terms.append(ScriptSceneItem(
            label=label, token=tokens[start].raw, nth=tokens[start].nth,
        ))
    return terms


def extract_scene_content(
    text: str, *, intent: Optional[str] = None, subject: Optional[str] = None,
) -> Optional[ScriptSceneContent]:
    """Return the script-specific scene content for one line, or None.

    ``intent`` is the Director intent value (``timeline``, ``map``, ``diagram``,
    ``evidence``...). It orders the layout preference and gates the layouts that
    are only meaningful for some intents: a concept diagram needs a
    ``diagram``/``evidence`` shot and a journey chain needs a ``map`` shot, so
    atmospheric shots never turn into text-heavy diagrams.
    """
    if not isinstance(text, str) or not text.strip() or not _is_latin_only(text):
        return None
    tokens = _tokenize(text)
    if not tokens:
        return None
    intent = (intent or "").casefold()
    years = _find_years(tokens)
    quantities = [q for q in _find_quantities(tokens)]
    plain = [q for q in quantities if q.kind != "year"]

    def cap(layout: str, items: list[ScriptSceneItem]) -> tuple[ScriptSceneItem, ...]:
        return tuple(items[: MAX_ITEMS[layout]])

    def timeline() -> Optional[ScriptSceneContent]:
        if len(years) < 2:
            return None
        ordered = sorted(years[: MAX_ITEMS[TIMELINE]], key=lambda it: it.value or 0)
        return ScriptSceneContent(TIMELINE, tuple(ordered), text)

    def compare() -> Optional[ScriptSceneContent]:
        groups: dict[str, list[_Quantity]] = {}
        for q in plain:
            groups.setdefault(q.unit_key, []).append(q)
        for group in groups.values():
            positives = [q for q in group if (q.item.value or 0) > 0]
            if len(positives) < 2:
                continue
            chosen = positives[: MAX_ITEMS[COMPARE]]
            values = [q.item.value for q in chosen]
            if max(values) / min(values) > MAX_COMPARE_RATIO or len(set(values)) < 2:
                continue
            named = tuple(
                ScriptSceneItem(**{**q.item.__dict__, "label": q.item.lead or q.item.unit})
                for q in chosen
            )
            return ScriptSceneContent(COMPARE, named, text)
        return None

    def stats() -> Optional[ScriptSceneContent]:
        items = [q.item for q in plain]
        if items:
            return ScriptSceneContent(STATS, cap(STATS, items), text)
        if len(years) == 1:
            return ScriptSceneContent(STATS, (years[0],), text)
        return None

    def steps() -> Optional[ScriptSceneContent]:
        found = _find_steps(tokens)
        return ScriptSceneContent(STEPS, cap(STEPS, found), text) if len(found) >= 2 else None

    def terms() -> Optional[ScriptSceneContent]:
        found = _find_terms(tokens, subject)
        return ScriptSceneContent(TERMS, cap(TERMS, found), text) if len(found) >= 2 else None

    def journey() -> Optional[ScriptSceneContent]:
        # A list of proper nouns is not evidence of a geographic journey.
        # Only draw a route chain when the narration itself contains an explicit
        # travel/route relation; otherwise leave the map shot to its map motif
        # or verified geographic visual instead of implying an invented route.
        route_signal = re.search(
            r"\b(?:travel(?:led|ed|ing)?|journey(?:ed|ing)?|flew|sailed|"
            r"moved|crossed|passed|reached|departed|arrived|went|"
            r"from\s+\w+\s+to|between\s+\w+\s+and)\b",
            text.casefold(),
        )
        if route_signal is None:
            return None
        found = _find_terms(tokens, None)
        return ScriptSceneContent(JOURNEY, cap(JOURNEY, found), text) if len(found) >= 2 else None

    def diagram() -> Optional[ScriptSceneContent]:
        # A diagram should explain relationships or a sequence, not turn one
        # incidental number into a rolling statistic. Prefer comparable data,
        # then explicit steps, then named concepts; allow multiple unrelated
        # quantities as a data layout only when the narration supplies them.
        for build in (compare, steps, terms):
            content = build()
            if content is not None:
                return content
        # A single narrated statistic remains valid static ScriptScene data;
        # the Film builder blocks rolling Counter animation for diagram shots.
        return stats()

    order = {
        # A timeline requires at least two narrated dates. A lone year or
        # unrelated quantity is not silently substituted for chronology.
        "timeline": (timeline,),
        "map": (journey, timeline, stats),
        "diagram": (diagram,),
        "evidence": (compare, stats, timeline, terms),
    }.get(intent, (timeline, compare, steps, stats))
    for build in order:
        content = build()
        if content is not None:
            return content
    return None
