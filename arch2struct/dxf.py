"""Read the planar DXF entities used by the plan and elevation readers."""

import math
import re
from dataclasses import dataclass, replace

import ezdxf
from ezdxf import path, units


XY = tuple[float, float]

UNIT_FACTORS = {"mm": 0.001, "cm": 0.01, "m": 1.0, "in": 0.0254, "ft": 0.3048}
_UNIT_WORDS = {
    **{name: name for name in UNIT_FACTORS},
    **dict.fromkeys(("millimeter", "millimeters", "millimetre", "millimetres"), "mm"),
    **dict.fromkeys(("centimeter", "centimeters", "centimetre", "centimetres"), "cm"),
    **dict.fromkeys(("meter", "meters", "metre", "metres"), "m"),
    **dict.fromkeys(("inch", "inches"), "in"),
    **dict.fromkeys(("foot", "feet"), "ft"),
}
_UNIT_DECLARATION = re.compile(
    r"\b(?:dimensions?|units?)\s*(?:are\s+)?(?:in\s+|[:=]\s*)?\b("
    + "|".join(sorted(_UNIT_WORDS, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)
_TITLE_SCALE = re.compile(r"\bscale\s*[:=]?\s*1\s*[:/]\s*(\d+(?:\.\d+)?)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Line:
    start: XY
    end: XY
    layer: str

    @property
    def length(self):
        return math.dist(self.start, self.end)


@dataclass(frozen=True)
class Outline:
    points: tuple[XY, ...]
    layer: str


@dataclass(frozen=True)
class Text:
    value: str
    point: XY
    layer: str


@dataclass(frozen=True)
class Bubble:
    point: XY
    radius: float
    layer: str


@dataclass(frozen=True)
class Drawing:
    lines: tuple[Line, ...]
    outlines: tuple[Outline, ...]
    texts: tuple[Text, ...]
    bubbles: tuple[Bubble, ...]
    unit_note: str
    warnings: tuple[str, ...] = ()

    def rotated(self, radians):
        """Rotate the view coordinates while retaining layer and unit information."""
        cosine, sine = math.cos(radians), math.sin(radians)

        def transform(point):
            x, y = point
            return x * cosine - y * sine, x * sine + y * cosine

        return replace(
            self,
            lines=tuple(Line(transform(line.start), transform(line.end), line.layer) for line in self.lines),
            outlines=tuple(Outline(tuple(map(transform, item.points)), item.layer) for item in self.outlines),
            texts=tuple(replace(text, point=transform(text.point)) for text in self.texts),
            bubbles=tuple(replace(bubble, point=transform(bubble.point)) for bubble in self.bubbles),
        )


def layer_matches(layer, names, tokens):
    """Match selected names exactly, or match common layer-name tokens in automatic mode."""
    if names:
        return layer.casefold() in names
    words = re.findall(r"[a-z]+", layer.casefold())
    return any(word in tokens for word in words)


def layer_names(value):
    return frozenset(part.strip().casefold() for part in value.split(",") if part.strip())


def _entities(entities, parent_layer="0", parents=()):
    for entity in entities:
        layer = entity.dxf.layer
        if layer == "0":
            layer = parent_layer
        if entity.dxftype() == "INSERT":
            block = entity.block()
            if block is None or block.block.is_xref or entity.dxf.name.casefold() in parents:
                continue
            inserts = entity.multi_insert() if entity.mcount > 1 else (entity,)
            for insert in inserts:
                yield from _entities(insert.attribs, layer, parents)
                yield from _entities(insert.virtual_entities(), layer, (*parents, entity.dxf.name.casefold()))
        elif entity.dxftype() == "MLINE":
            yield from _entities(entity.virtual_entities(), layer, parents)
        else:
            yield entity, layer


def _text_anchor(entity):
    if entity.dxftype() == "MTEXT":
        return entity.dxf.insert
    _, point, other = entity.get_placement()
    if other is not None:
        point = (point + other) / 2
    return entity.ocs().to_wcs(point)


def _unit_scale(document, title_text, unit, paper_scale, use_title_scale):
    declared = {_UNIT_WORDS[match.lower()] for text in title_text for match in _UNIT_DECLARATION.findall(text)}
    scales = {float(match) for text in title_text for match in _TITLE_SCALE.findall(text)}
    warnings = []
    try:
        header = units.conversion_factor(document.units, units.M)
    except (TypeError, ValueError, IndexError):
        header = None

    if unit is not None:
        if unit not in UNIT_FACTORS:
            raise ValueError(f"Unsupported drawing unit {unit!r}.")
        factor, note = UNIT_FACTORS[unit], f"Reviewer override ({unit})"
    elif header is not None:
        factor, note = header, f"DXF $INSUNITS ({units.unit_name(document.units)})"
        if any(not math.isclose(UNIT_FACTORS[item], factor) for item in declared):
            warnings.append("Title-block units differ from $INSUNITS. Check the coordinates against a known dimension.")
    elif len(declared) == 1:
        title_unit = next(iter(declared))
        factor, note = UNIT_FACTORS[title_unit], f"Title block ({title_unit})"
    elif declared:
        raise ValueError("The title block declares conflicting units. Select the drawing unit explicitly.")
    else:
        raise ValueError("Drawing units are unknown. Select the drawing unit explicitly before detection.")

    if use_title_scale:
        if paper_scale is not None or len(scales) != 1:
            raise ValueError("Paper-sized coordinates need one unambiguous title scale or a manual scale.")
        paper_scale = next(iter(scales))
    if paper_scale is not None:
        if not math.isfinite(paper_scale) or paper_scale <= 0:
            raise ValueError("The paper-to-model scale must be finite and positive.")
        factor *= paper_scale
        note += f", paper scale 1:{paper_scale:g}"
    elif scales:
        notes = ", ".join(f"1:{item:g}" for item in sorted(scales))
        warnings.append(f"Title scale {notes} is treated as a plotting scale. Model-space coordinates are full-size.")
    return factor, note, tuple(warnings)


def _straight_vertices(curve):
    if curve.has_curves:
        return ()
    return tuple(curve.control_vertices())


def read_drawing(filename, *, unit=None, paper_scale=None, use_title_scale=False, crop=None):
    """Return recognition geometry in metres from one DXF model-space view.

    A crop is (min X, min Y, max X, max Y) in raw drawing coordinates.
    """
    if crop is not None:
        left, bottom, right, top = crop
        if not all(map(math.isfinite, crop)) or left >= right or bottom >= top:
            raise ValueError("A view crop needs finite min X, min Y, max X and max Y with positive extents.")
    document = ezdxf.readfile(filename)
    text_types = {"TEXT", "MTEXT", "ATTRIB"}
    paper_titles = [
        entity.plain_text()
        for layout in document.layouts if layout.name != "Model"
        for entity, _ in _entities(layout) if entity.dxftype() in text_types
    ]
    entities = list(_entities(document.modelspace()))
    model_titles = [entity.plain_text() for entity, _ in entities if entity.dxftype() in text_types]
    factor, note, warnings = _unit_scale(document, [*model_titles, *paper_titles], unit, paper_scale, use_title_scale)

    def contains(point):
        return crop is None or left <= point.x <= right and bottom <= point.y <= top

    def scaled(point):
        return point.x * factor, point.y * factor

    lines, outlines, texts, bubbles = [], [], [], []
    for entity, layer in entities:
        kind = entity.dxftype()
        if kind == "LINE":
            start, end = entity.dxf.start, entity.dxf.end
            if contains(start) and contains(end) and start.xy != end.xy:
                lines.append(Line(scaled(start), scaled(end), layer))
        elif kind in text_types:
            point = _text_anchor(entity)
            value = entity.plain_text().strip()
            if value and contains(point):
                texts.append(Text(value, scaled(point), layer))
        elif kind == "CIRCLE":
            point = entity.ocs().to_wcs(entity.dxf.center)
            if contains(point):
                bubbles.append(Bubble(scaled(point), entity.dxf.radius * factor, layer))
        elif kind in {"LWPOLYLINE", "POLYLINE", "HATCH"}:
            if kind == "POLYLINE" and not entity.is_2d_polyline:
                continue
            curves = path.from_hatch(entity) if kind == "HATCH" else (path.make_path(entity),)
            for curve in curves:
                vertices = _straight_vertices(curve)
                if len(vertices) < 2 or not all(map(contains, vertices)):
                    continue
                points = tuple(map(scaled, vertices))
                if curve.is_closed:
                    outlines.append(Outline(points, layer))
                elif kind != "HATCH":
                    lines.extend(Line(a, b, layer) for a, b in zip(points, points[1:]) if a != b)
    return Drawing(tuple(lines), tuple(outlines), tuple(texts), tuple(bubbles), note, warnings)
