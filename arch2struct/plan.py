"""Detect a rectangular grid and frame candidates in a DXF plan."""

import math
import re
from collections import Counter
from dataclasses import dataclass, replace

from shapely import Polygon

from .dxf import Drawing, Line, layer_matches


GRID_TOKENS = {"grid", "grids", "axis", "axes", "gridline", "gridlines"}
_COLUMN_TOKENS = {"column", "columns", "col"}
_MEMBER_TOKENS = {"beam": {"beam", "beams", "framing"}, "wall": {"wall", "walls"}}
_BUBBLE_LABEL = re.compile(r"[A-Za-z0-9]{1,8}(?:[-.][A-Za-z0-9]{1,4})?")
_GRID_MERGE_M = 0.025
_AXIAL_TOLERANCE = math.tan(math.radians(1.0))


@dataclass(frozen=True)
class GridLine:
    id: str
    axis: str
    coordinate: float
    label: str
    review: str = ""


@dataclass(frozen=True)
class Column:
    id: str
    x_grid: str | None
    y_grid: str | None
    x: float
    y: float
    size_x: float
    size_y: float
    review: str = ""


@dataclass(frozen=True)
class Span:
    id: str
    start: str
    end: str
    width: float
    review: str = ""
    offset_m: float = 0.0


@dataclass(frozen=True)
class Plan:
    grids: list[GridLine]
    columns: list[Column]
    beams: list[Span]
    walls: list[Span]
    rotation_deg: float
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class _AxisSegment:
    axis: str
    fixed: float
    low: float
    high: float
    line: Line


def _axis_segment(line):
    dx, dy = (abs(a - b) for a, b in zip(line.start, line.end))
    if dy > 0 and dx <= max(0.003, dy * _AXIAL_TOLERANCE):
        fixed = (line.start[0] + line.end[0]) / 2
        return _AxisSegment("x", fixed, *sorted((line.start[1], line.end[1])), line)
    if dx > 0 and dy <= max(0.003, dx * _AXIAL_TOLERANCE):
        fixed = (line.start[1] + line.end[1]) / 2
        return _AxisSegment("y", fixed, *sorted((line.start[0], line.end[0])), line)
    return None


def _grid_entities(drawing, layers):
    return [line for line in drawing.lines if layer_matches(line.layer, layers, GRID_TOKENS)]


def _grid_rotation(lines, min_length):
    x, y = 0.0, 0.0
    for line in lines:
        length = line.length
        if length >= min_length:
            angle = math.atan2(line.end[1] - line.start[1], line.end[0] - line.start[0])
            x += length * math.cos(4 * angle)
            y += length * math.sin(4 * angle)
    return math.atan2(y, x) / 4


def _grid_label(endpoints, drawing, texts, layers):
    labels = set()
    for endpoint in endpoints:
        nearby = [
            item for item in drawing.bubbles
            if 0.025 <= item.radius <= 0.6 and math.dist(item.point, endpoint) <= item.radius * 2 + 0.15
        ]
        circle_labels = [
            (math.dist(bubble.point, text.point), text.value.strip())
            for bubble in nearby for text in texts
            if math.dist(bubble.point, text.point) <= bubble.radius * 1.25
        ]
        direct_labels = [
            (math.dist(endpoint, text.point), text.value.strip())
            for text in texts if math.dist(endpoint, text.point) <= 0.55
            and layer_matches(text.layer, layers, GRID_TOKENS | {"grids", "bubble", "bubbles", "label"})
        ]
        candidates = circle_labels or direct_labels
        if candidates:
            labels.add(min(candidates)[1].upper())
    if len(labels) == 1:
        return next(iter(labels)), ""
    if labels:
        return "", f"Conflicting bubble labels ({', '.join(sorted(labels))})"
    return "", "Missing grid bubble label"


def find_grids(drawing, layers=frozenset(), *, axes=("x", "y"), min_length=2.0):
    """Detect the long grid-layer lines and their end labels in view coordinates."""
    candidates = [
        item for line in _grid_entities(drawing, layers)
        if line.length >= min_length and (item := _axis_segment(line)) is not None
    ]
    texts = [text for text in drawing.texts if _BUBBLE_LABEL.fullmatch(text.value.strip())]
    grids = []
    for axis in axes:
        segments = sorted((item for item in candidates if item.axis == axis), key=lambda item: item.fixed)
        groups = []
        for segment in segments:
            if not groups or segment.fixed - groups[-1][0].fixed > _GRID_MERGE_M:
                groups.append([])
            groups[-1].append(segment)
        for index, group in enumerate(groups, 1):
            longest = max(group, key=lambda item: item.line.length)
            travel = 1 if axis == "x" else 0
            ends = [end for item in group for end in (item.line.start, item.line.end)]
            endpoints = (min(ends, key=lambda point: point[travel]), max(ends, key=lambda point: point[travel]))
            label, review = _grid_label(endpoints, drawing, texts, layers)
            grids.append(GridLine(f"G{axis.upper()}{index:02d}", axis, round(longest.fixed, 9), label, review))
    counts = Counter((grid.axis, grid.label) for grid in grids if grid.label)
    return [
        replace(grid, review="Repeated label on this axis. Check for multiple views or rename this line.")
        if counts[(grid.axis, grid.label)] > 1 else grid for grid in grids
    ]


def _columns(drawing, grids, layers, min_size, max_size, snap_tolerance):
    axes = {axis: [grid for grid in grids if grid.axis == axis] for axis in ("x", "y")}
    candidates = []
    for outline in drawing.outlines:
        if not layer_matches(outline.layer, layers, _COLUMN_TOKENS):
            continue
        polygon = Polygon(outline.points)
        if not polygon.is_valid or polygon.is_empty:
            continue
        left, bottom, right, top = polygon.bounds
        size_x, size_y = round(right - left, 6), round(top - bottom, 6)
        if not all(min_size <= size <= max_size for size in (size_x, size_y)):
            continue
        if polygon.area < 0.88 * size_x * size_y:
            continue
        x, y = polygon.centroid.coords[0]
        # An outline and its solid hatch commonly describe one column.
        if any(
            math.dist((x, y), (item.x, item.y)) <= 0.025
            and max(abs(size_x - item.size_x), abs(size_y - item.size_y)) <= 0.03
            for item in candidates
        ):
            continue
        gx = min(axes["x"], key=lambda grid: abs(grid.coordinate - x), default=None)
        gy = min(axes["y"], key=lambda grid: abs(grid.coordinate - y), default=None)
        review = ""
        if gx is None or gy is None:
            review = "Missing grid intersection"
        else:
            offset = math.dist((x, y), (gx.coordinate, gy.coordinate))
            if offset > snap_tolerance:
                review = f"Off grid by {offset:.3f} m. Confirm or change the suggested intersection."
        candidates.append(Column(
            f"C{len(candidates) + 1:03d}", gx.id if gx else None, gy.id if gy else None,
            x, y, size_x, size_y, review,
        ))
    snapped = Counter((item.x_grid, item.y_grid) for item in candidates if item.x_grid and item.y_grid)
    return [
        replace(item, review=" ".join(filter(None, (item.review, "Multiple candidates at this intersection."))))
        if snapped[(item.x_grid, item.y_grid)] > 1 else item for item in candidates
    ]


def _span_lines(drawing, layers, kind):
    tokens = _MEMBER_TOKENS[kind]
    candidates = [line for line in drawing.lines if layer_matches(line.layer, layers, tokens)]
    for outline in drawing.outlines:
        if layer_matches(outline.layer, layers, tokens):
            candidates.extend(Line(a, b, outline.layer) for a, b in zip(
                outline.points, (*outline.points[1:], outline.points[0]),
            ) if a != b)
    return [segment for line in candidates if line.length >= 0.8 and (segment := _axis_segment(line))]


def _pair_spans(drawing, grids, columns, layers, kind, snap_tolerance):
    coordinates = {line.id: line.coordinate for line in grids}
    # Off-grid or multiply occupied intersections cannot provide trustworthy automatic endpoints.
    aligned = [
        (column, coordinates[column.x_grid], coordinates[column.y_grid])
        for column in columns if column.x_grid in coordinates and column.y_grid in coordinates and not column.review
    ]
    candidates = _span_lines(drawing, layers, kind)
    found = {}
    for axis in ("x", "y"):
        side_index = 1 if axis == "x" else 2
        span_index = 3 - side_index
        ordered = sorted((segment for segment in candidates if segment.axis == axis), key=lambda item: item.fixed)
        for index, first in enumerate(ordered):
            for neighbor in range(index + 1, len(ordered)):
                second = ordered[neighbor]
                width = second.fixed - first.fixed
                if width > 0.85:
                    break
                if width < 0.08:
                    continue
                low, high = max(first.low, second.low), min(first.high, second.high)
                if high - low < 0.75 * min(first.high - first.low, second.high - second.low):
                    continue
                center = (first.fixed + second.fixed) / 2
                # Group by the snapped transverse grid coordinate, not merely by proximity to the strip.
                groups = {}
                for joint in aligned:
                    half_column = (joint[0].size_x if axis == "x" else joint[0].size_y) / 2
                    side_limit = half_column + width / 2 + 0.03 if kind == "wall" else max(snap_tolerance, width / 2)
                    if abs(joint[side_index] - center) <= side_limit:
                        groups.setdefault(joint[side_index], []).append(joint)
                for coordinate, joints in groups.items():
                    if kind == "beam" and not first.fixed - 0.03 <= coordinate <= second.fixed + 0.03:
                        continue
                    joints.sort(key=lambda joint: joint[span_index])
                    for a, b in zip(joints, joints[1:]):
                        half_a = (a[0].size_y if axis == "x" else a[0].size_x) / 2
                        half_b = (b[0].size_y if axis == "x" else b[0].size_x) / 2
                        if low > a[span_index] + half_a + 0.15 or high < b[span_index] - half_b - 0.15:
                            continue
                        key = (a[0].id, b[0].id)
                        score = abs(coordinate - center) + 0.2 * (
                            abs(first.low - second.low) + abs(first.high - second.high)
                        )
                        previous = found.get(key)
                        ambiguous = previous is not None and abs(previous[1] - width) > 0.04
                        if previous is None or score < previous[0]:
                            found[key] = (score, width, center - coordinate, ambiguous or bool(previous and previous[3]))
                        elif ambiguous:
                            found[key] = (*previous[:3], True)
    return [
        Span(
            f"{kind[0].upper()}{index:03d}", *key, round(width, 6),
            "Multiple line-pair widths fit this span" if ambiguous else (
                "Beam centerline moved to the grid" if kind == "beam" and abs(offset) > 0.025 else ""
            ),
            round(offset, 6),
        )
        for index, (key, (_, width, offset, ambiguous)) in enumerate(sorted(found.items()), 1)
    ]


def read_plan(
    drawing: Drawing, *, grid_layers=frozenset(), column_layers=frozenset(),
    beam_layers=frozenset(), wall_layers=frozenset(), min_grid_length=2.0,
    min_column_size=0.15, max_column_size=1.5, snap_tolerance=0.12,
):
    """Extract candidates and suggested grid locations from one plan view."""
    settings = (min_grid_length, min_column_size, max_column_size, snap_tolerance)
    if not all(math.isfinite(value) and value > 0 for value in settings) or min_column_size > max_column_size:
        raise ValueError("Detection lengths must be positive and the column size bounds must be ordered.")
    rotation = _grid_rotation(_grid_entities(drawing, grid_layers), min_grid_length)
    if abs(rotation) < 1e-10:
        rotation = 0
    aligned = drawing.rotated(-rotation)
    grids = find_grids(aligned, grid_layers, min_length=min_grid_length)
    columns = _columns(aligned, grids, column_layers, min_column_size, max_column_size, snap_tolerance)
    beams = _pair_spans(aligned, grids, columns, beam_layers, "beam", snap_tolerance)
    walls = _pair_spans(aligned, grids, columns, wall_layers, "wall", snap_tolerance)
    warnings = list(drawing.warnings)
    if any(line.length >= min_grid_length and _axis_segment(line) is None
           for line in _grid_entities(aligned, grid_layers)):
        warnings.append("Some long grid-layer lines are outside the rectangular orientation. Check the drawing view.")
    if any(sum(grid.axis == axis for grid in grids) < 2 for axis in ("x", "y")):
        warnings.append("Fewer than two grid lines were detected on an axis. Check the crop and grid layers.")
    if not columns:
        warnings.append("No column-size rectangular outlines were found on the column layers.")
    if not beams:
        warnings.append("No beam line pairs resolved between columns. Review the beam layers or add the framing manually.")
    return Plan(grids, columns, beams, walls, math.degrees(rotation), tuple(warnings))
