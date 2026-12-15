"""Load and validate the versioned Arch2Struct JSON model."""

import json
import math
from collections import defaultdict
from pathlib import Path

from jsonschema import Draft202012Validator
from shapely import Point, Polygon, STRtree


GEOMETRY_TOLERANCE_M = 1e-6
SCHEMA_PATH = Path(__file__).with_name("model.schema.json")
_schema_validator = Draft202012Validator(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))


class ModelValidationError(ValueError):
    """One or more errors in an intermediate model."""

    def __init__(self, issues):
        self.issues = tuple(issues)
        super().__init__("\n".join(self.issues))


def _path(parts):
    pointer = "/".join(str(part).replace("~", "~0").replace("/", "~1") for part in parts)
    return f"/{pointer}" if pointer else "$"


def _finite_number_errors(value, parts=()):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _finite_number_errors(child, (*parts, key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _finite_number_errors(child, (*parts, index))
    elif isinstance(value, (int, float)):
        try:
            if math.isfinite(value):
                return
        except OverflowError:
            pass
        yield f"{_path(parts)}: expected a finite number representable as a float"


def _index_ids(records, path, issues):
    indexed = {}
    for index, record in enumerate(records):
        record_id = record["id"]
        if record_id in indexed:
            issues.append(f"{path}/{index}/id: duplicate ID {record_id!r}")
        else:
            indexed[record_id] = record
    return indexed


def _distinct_positions(records, key, path, issues):
    ordered = sorted(enumerate(records), key=lambda item: item[1][key])
    for (left_index, left), (right_index, right) in zip(ordered, ordered[1:]):
        if right[key] - left[key] <= GEOMETRY_TOLERANCE_M:
            issues.append(
                f"{path}/{right_index}/{key}: {right['id']!r} is coincident with "
                f"{left['id']!r} at {path}/{left_index}/{key}"
            )
    return [record[key] for _, record in ordered]


def _node_errors(nodes, levels, issues):
    by_level = defaultdict(list)
    for index, node in enumerate(nodes):
        level_id = node["level_id"]
        if level_id not in levels:
            issues.append(f"/nodes/{index}/level_id: unknown level {level_id!r}")
        by_level[level_id].append((index, node))

    for group in by_level.values():
        points = [Point(node["x"], node["y"]) for _, node in group]
        tree = STRtree(points)
        for position, point in enumerate(points):
            nearby = tree.query(point, predicate="dwithin", distance=GEOMETRY_TOLERANCE_M)
            earlier = min((other for other in nearby if other < position), default=None)
            if earlier is not None:
                other_index, other_node = group[earlier]
                index, node = group[position]
                issues.append(
                    f"/nodes/{index}: node {node['id']!r} is coincident with "
                    f"{other_node['id']!r} at /nodes/{other_index}"
                )


def _section_error(element, sections, kind, path, issues):
    section_id = element["section_id"]
    section = sections.get(section_id)
    if section is None:
        issues.append(f"{path}/section_id: unknown section {section_id!r}")
    elif section["kind"] != kind:
        issues.append(f"{path}/section_id: section {section_id!r} must have kind {kind!r}")


def _resolve_nodes(element, nodes, path, issues):
    resolved = []
    for index, node_id in enumerate(element["node_ids"]):
        if node_id in nodes:
            resolved.append(nodes[node_id])
        else:
            issues.append(f"{path}/node_ids/{index}: unknown node {node_id!r}")
    return resolved if len(resolved) == len(element["node_ids"]) else None


def _on_grid_line(first, second, axis, grid):
    return any(
        max(abs(first[axis] - coordinate), abs(second[axis] - coordinate)) <= GEOMETRY_TOLERANCE_M
        for coordinate in grid[axis]
    )


def _frame_geometry_error(first, second, collection, grid):
    dx = first["x"] - second["x"]
    dy = first["y"] - second["y"]
    same_level = first["level_id"] == second["level_id"]
    if collection == "columns":
        if same_level or math.hypot(dx, dy) > GEOMETRY_TOLERANCE_M:
            return "a column must be vertical and connect two different levels"
        if not all(_on_grid_line(first, second, axis, grid) for axis in ("x", "y")):
            return "a column must sit at a grid intersection"
        return None

    if not same_level:
        return "a beam must connect nodes on the same level"
    if abs(dx) > GEOMETRY_TOLERANCE_M and abs(dy) <= GEOMETRY_TOLERANCE_M:
        if _on_grid_line(first, second, "y", grid):
            return None
    if abs(dy) > GEOMETRY_TOLERANCE_M and abs(dx) <= GEOMETRY_TOLERANCE_M:
        if _on_grid_line(first, second, "x", grid):
            return None
    return "a beam must follow a grid line and have nonzero span"


def _frame_errors(model, nodes, sections, grid, issues):
    connections = {}
    for collection in ("columns", "beams"):
        for index, member in enumerate(model[collection]):
            path = f"/{collection}/{index}"
            _section_error(member, sections, "rectangular", path, issues)
            endpoints = _resolve_nodes(member, nodes, path, issues)
            if endpoints is None:
                continue

            pair = frozenset(member["node_ids"])
            if pair in connections:
                issues.append(f"{path}/node_ids: duplicates frame connectivity at {connections[pair]}")
            else:
                connections[pair] = path

            error = _frame_geometry_error(*endpoints, collection, grid)
            if error:
                issues.append(f"{path}/node_ids: {error}")


def _slab_errors(slabs, nodes, sections, issues):
    for index, slab in enumerate(slabs):
        path = f"/slabs/{index}"
        _section_error(slab, sections, "slab", path, issues)
        perimeter = _resolve_nodes(slab, nodes, path, issues)
        if perimeter is None:
            continue
        if len({node["level_id"] for node in perimeter}) != 1:
            issues.append(f"{path}/node_ids: slab vertices must be on one level")
            continue
        polygon = Polygon([(node["x"], node["y"]) for node in perimeter])
        if not polygon.is_valid or not math.isfinite(polygon.area) or polygon.area <= 0:
            issues.append(f"{path}/node_ids: slab perimeter must be simple and have positive finite area")


def validate_model(model):
    """Raise ModelValidationError on schema, reference or geometry failures."""
    issues = [
        f"{_path(error.absolute_path)}: {error.message}"
        for error in _schema_validator.iter_errors(model)
    ]
    issues.extend(_finite_number_errors(model))
    if issues:
        raise ModelValidationError(issues)

    grid = {}
    for axis in ("x", "y"):
        path = f"/grids/{axis}"
        _index_ids(model["grids"][axis], path, issues)
        grid[axis] = _distinct_positions(model["grids"][axis], "coordinate", path, issues)

    levels = _index_ids(model["levels"], "/levels", issues)
    nodes = _index_ids(model["nodes"], "/nodes", issues)
    sections = _index_ids(model["sections"], "/sections", issues)
    for collection in ("columns", "beams", "slabs"):
        _index_ids(model[collection], f"/{collection}", issues)
    _distinct_positions(model["levels"], "elevation", "/levels", issues)
    _node_errors(model["nodes"], levels, issues)
    _frame_errors(model, nodes, sections, grid, issues)
    _slab_errors(model["slabs"], nodes, sections, issues)
    if issues:
        raise ModelValidationError(issues)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ModelValidationError([f"duplicate JSON object key {key!r}"])
        result[key] = value
    return result


def load_model(path):
    """Read a JSON file and return the validated model."""
    with Path(path).open(encoding="utf-8-sig") as stream:
        model = json.load(stream, object_pairs_hook=_unique_object)
    validate_model(model)
    return model


def node_positions(model):
    """Return the global XYZ coordinates by node ID for a validated model."""
    elevations = {level["id"]: level["elevation"] for level in model["levels"]}
    return {
        node["id"]: (node["x"], node["y"], elevations[node["level_id"]])
        for node in model["nodes"]
    }
