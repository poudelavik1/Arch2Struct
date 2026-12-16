"""Read level annotations and align an elevation using shared grid labels."""

import math
import re
from collections import Counter
from dataclasses import dataclass, replace
from statistics import median

from .dxf import UNIT_FACTORS, Drawing, Text, layer_matches
from .plan import GRID_TOKENS, GridLine, find_grids


_LEVEL_TOKENS = {"level", "levels", "elevation", "elevations", "datum"}
_LEVEL_NAME = re.compile(
    r"\b(?:f\.?\s*f\.?\s*l\.?|r\.?\s*l\.?|el\.?|roof|terrace|plinth|base|ground|basement|storey|story|floor|level|parapet)\b",
    re.IGNORECASE,
)
_ANCILLARY_NAME = re.compile(r"\b(?:parapet|sill|lintel|headroom|ridge|ceiling|eaves)\b", re.IGNORECASE)
_ELEVATION = re.compile(
    r"(?<![\w.])([+\-−±]?\d+(?:[.,]\d+)?)(?:\s*(mm|cm|m|in|ft)\b)?(?![\w.:])",
    re.IGNORECASE,
)
_LEVEL_MERGE_M = 0.002


@dataclass(frozen=True)
class Level:
    label: str
    elevation: float | None
    source: str
    review: str = ""
    include: bool = True


@dataclass(frozen=True)
class Elevation:
    grids: list[GridLine]
    levels: list[Level]
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class GridMatch:
    axis: str | None
    labels: tuple[str, ...]
    mirrored: bool
    max_error_m: float | None
    review: str


def _marker(text, default_unit, layers):
    """Read a value with an explicit sign, unit, named level or designated annotation layer."""
    text_value = text.value.replace("+/-", "±")
    on_level_layer = layer_matches(text.layer, layers, _LEVEL_TOKENS)
    is_level_text = _LEVEL_NAME.search(text_value) or _ANCILLARY_NAME.search(text_value)
    numbers = []
    for match in _ELEVATION.finditer(text_value):
        token, suffix = match.groups()
        signed = token.startswith(("+", "-", "−", "±"))
        decimal = "." in token or "," in token
        if not (signed or suffix or decimal and (on_level_layer or is_level_text)
                or on_level_layer and match[0].strip() == text_value.strip()):
            continue
        # A signed value in a general note is not a level marker.
        if not (is_level_text or on_level_layer or match[0].strip() == text_value.strip()):
            continue
        numeric = float(token.replace("−", "-").replace("±", "+").replace(",", "."))
        value = numeric * UNIT_FACTORS[suffix.lower() if suffix else default_unit]
        if not math.isfinite(value) or token.startswith("±") and numeric != 0:
            continue
        numbers.append((match, value))
    if len(numbers) != 1:
        return None
    match, value = numbers[0]
    label = (text_value[:match.start()] + text_value[match.end():]).strip(" -–:;=\n")
    return value, label if is_level_text else ""


def _levels(drawing, default_unit, layers):
    values, names = [], []
    for item in drawing.texts:
        # Multiline MTEXT frequently puts the level name above the elevation.
        lines = [line.strip() for line in item.value.splitlines() if line.strip()]
        text = Text(" ".join(lines), item.point, item.layer)
        marker = _marker(text, default_unit, layers)
        if marker:
            values.append((text, *marker))
        elif len(text.value) <= 55 and (_LEVEL_NAME.search(text.value) or _ANCILLARY_NAME.search(text.value)):
            names.append(text)

    matched_names = set()
    candidates = []
    for text, value, label in values:
        if not label:
            nearby = [
                (abs(name.point[1] - text.point[1]), math.dist(text.point, name.point), index)
                for index, name in enumerate(names)
                if abs(name.point[1] - text.point[1]) <= 0.35 and math.dist(text.point, name.point) <= 1.4
            ]
            if nearby:
                index = min(nearby)[-1]
                matched_names.add(index)
                label = names[index].value
        candidates.append((value, label, text.value))
    candidates.sort()
    grouped = []
    for candidate in candidates:
        if not grouped or candidate[0] - grouped[-1][0][0] > _LEVEL_MERGE_M:
            grouped.append([])
        grouped[-1].append(candidate)

    result = []
    for index, group in enumerate(grouped, 1):
        names_here = sorted({label for _, label, _ in group if label}, key=str.casefold)
        structural = [label for label in names_here if not _ANCILLARY_NAME.search(label)]
        chosen = structural or names_here
        label = chosen[0] if chosen else f"Level {index}"
        generic = bool(re.fullmatch(r"(?:f\.?\s*f\.?\s*l\.?|level|floor)", label, re.IGNORECASE))
        if generic:
            label = f"{label} {index}"
        include = bool(structural or not names_here)
        review = ""
        if not chosen:
            review = "Missing level name. Confirm that this value denotes a structural level."
        elif len(chosen) > 1 or group[0][0] != group[-1][0]:
            review = "Multiple annotations found at this elevation. Confirm the name and height."
        elif not include:
            review = "Secondary elevation marker"
        elif any(re.search(r"\d,\d", source) for _, _, source in group):
            review = "Comma in elevation text. Confirm the decimal convention."
        value = next(value for value, name, _ in group if name == (chosen[0] if chosen else ""))
        result.append(Level(label, value, " / ".join(dict.fromkeys(source for _, _, source in group)), review, include))

    for index, text in enumerate(names):
        if index not in matched_names and not _ANCILLARY_NAME.search(text.value):
            result.append(Level(text.value, None, text.value, "Level text has no nearby numeric elevation", False))
    counts = Counter(level.label.casefold() for level in result if level.include)
    return [
        replace(level, review="Repeated level name at different elevations")
        if counts[level.label.casefold()] > 1 else level for level in result
    ]


def _bubble_grids(drawing, layers):
    """Recover a row of unique grid bubbles when vertical grid lines are fragmented."""
    labels = [text for text in drawing.texts if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,7}", text.value.strip())]
    labeled = []
    for bubble in drawing.bubbles:
        if not 0.025 <= bubble.radius <= 0.6:
            continue
        candidates = [
            (math.dist(bubble.point, label.point), label.value.strip().upper())
            for label in labels if math.dist(bubble.point, label.point) <= bubble.radius * 1.25
            and any(layer_matches(item.layer, layers, GRID_TOKENS) for item in (bubble, label))
        ]
        if candidates:
            labeled.append((bubble.point, min(candidates)[1]))
    rows = []
    for item in sorted(labeled, key=lambda item: item[0][1]):
        if not rows or item[0][1] - rows[-1][0][0][1] > 0.25:
            rows.append([])
        rows[-1].append(item)
    distinct = [
        sorted({(round(point[0], 9), label) for point, label in row}) for row in rows
    ]
    best = max(distinct, key=lambda row: len({label for _, label in row}), default=[])
    if len({label for _, label in best}) < 2:
        return []
    return [
        GridLine(f"GX{index:02d}", "x", coordinate, label, "Bubble-only match. Confirm its vertical projection.")
        for index, (coordinate, label) in enumerate(best, 1)
    ]


def read_elevation(drawing: Drawing, *, grid_layers=frozenset(), level_layers=frozenset(),
                   annotation_unit="m", min_grid_length=2.0):
    if annotation_unit not in UNIT_FACTORS:
        raise ValueError("Select a supported unit for elevation annotations.")
    if not math.isfinite(min_grid_length) or min_grid_length <= 0:
        raise ValueError("Minimum grid length must be finite and positive.")
    grids = find_grids(drawing, grid_layers, axes=("x",), min_length=min_grid_length)
    levels = _levels(drawing, annotation_unit, level_layers)
    warnings = list(drawing.warnings)
    if sum(bool(grid.label) for grid in grids) < 2:
        fallback = _bubble_grids(drawing, grid_layers)
        if fallback:
            grids = fallback
            warnings.append("Elevation grid positions come from a row of bubbles. Confirm their projection onto the frame.")
        else:
            warnings.append("Fewer than two elevation grid bubbles were read. Check the grid layers and labels.")
    if sum(level.include for level in levels) < 2:
        warnings.append("Fewer than two numeric structural levels were found. Review or add levels.")
    return Elevation(grids, levels, tuple(warnings))


def _unique_label_positions(grids):
    grids = tuple(grids)
    counts = Counter(grid.label.strip().casefold() for grid in grids)
    return {
        label: grid.coordinate for grid in grids
        if (label := grid.label.strip().casefold()) and counts[label] == 1
    }


def match_elevation(plan_grids, elevation_grids):
    """Match unique shared labels and compare spacing, including a mirrored view."""
    elevation = _unique_label_positions(elevation_grids)
    options = []
    for axis in ("x", "y"):
        plan = _unique_label_positions(grid for grid in plan_grids if grid.axis == axis)
        shared = sorted(plan.keys() & elevation.keys(), key=plan.get)
        if len(shared) < 2:
            continue
        plan_span = plan[shared[-1]] - plan[shared[0]]
        if plan_span <= _LEVEL_MERGE_M:
            continue
        direction = 1 if elevation[shared[-1]] > elevation[shared[0]] else -1
        offsets = [elevation[label] - direction * plan[label] for label in shared]
        center = median(offsets)
        error = max(abs(offset - center) for offset in offsets)
        limit = max(0.025, min(0.08, plan_span * 0.005))
        options.append((error <= limit, len(shared), error, axis, shared, direction))
    if not options:
        return GridMatch(None, (), False, None, "Match needs at least two unique grid labels shared with one plan axis.")
    options.sort(key=lambda item: (not item[0], -item[1], item[2]))
    fits, count, error, axis, shared, direction = options[0]
    names = tuple(label.upper() for label in shared)
    if not fits:
        return GridMatch(axis, names, direction < 0, error, "Shared labels disagree on spacing. Check units, crop and labels.")
    if len(options) > 1 and options[1][0] and options[1][1] == count:
        return GridMatch(None, names, False, error, "Both plan axes match. Correct the labels or confirm the view manually.")
    return GridMatch(axis, names, direction < 0, error, "")
