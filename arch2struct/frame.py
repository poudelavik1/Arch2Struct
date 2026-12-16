"""Extrude a reviewed typical plan into the version 1 intermediate model."""

import math

from .model import validate_model


def _unique_records(records, what):
    indexed = {}
    for record in records:
        if not record.id.strip() or record.id.casefold() in indexed:
            raise ValueError(f"Every {what} needs a unique, nonempty ID. Check {record.id!r}.")
        indexed[record.id.casefold()] = record
    return {record.id: record for record in indexed.values()}


def _section_dimension(value, member_id, name):
    if value is None or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{member_id}: confirm a positive {name} in metres.")
    return value


def build_frame_model(grids, columns, beams, levels, *, material, beam_depths, beam_levels):
    """Repeat the confirmed plan over the included levels and validate the resulting frame."""
    material = material.strip()
    if not material:
        raise ValueError("Enter the confirmed concrete material name.")
    grid_by_id = _unique_records(grids, "grid line")
    columns_by_id = _unique_records(columns, "column")
    _unique_records(beams, "beam")
    if not columns or not beams:
        raise ValueError("The reviewed moment-frame plan needs columns and beams.")

    grid_ids = {"x": set(), "y": set()}
    axes = {"x": [], "y": []}
    for grid in grids:
        if grid.axis not in axes:
            raise ValueError(f"{grid.id}: select grid axis X or Y.")
        label = grid.label.strip()
        if not label or label.casefold() in grid_ids[grid.axis]:
            raise ValueError(f"{grid.id}: enter a nonempty grid bubble label unique on this axis.")
        grid_ids[grid.axis].add(label.casefold())
        axes[grid.axis].append({"id": label, "coordinate": grid.coordinate})
    for lines in axes.values():
        lines.sort(key=lambda item: item["coordinate"])

    stories = [level for level in levels if level.include]
    if len(stories) < 2:
        raise ValueError("Include a base elevation and at least one level above it.")
    story_names = set()
    for level in stories:
        label = level.label.strip()
        if not label or label.casefold() in story_names or level.elevation is None or not math.isfinite(level.elevation):
            raise ValueError(f"Each included level needs a unique name and a finite elevation. Check {level.label!r}.")
        story_names.add(label.casefold())
    stories.sort(key=lambda level: level.elevation)
    beam_levels = set(beam_levels)
    if not beam_levels or not beam_levels <= {story.label.strip() for story in stories}:
        raise ValueError("Select one or more included levels for the typical-plan beams.")

    nodes = []
    frame_columns = []
    frame_beams = []
    sections = {}

    def section(width, depth, member_id):
        dimensions = (_section_dimension(width, member_id, "width"), _section_dimension(depth, member_id, "depth"))
        if dimensions not in sections:
            sections[dimensions] = {
                "id": f"RC{len(sections) + 1:03d}", "kind": "rectangular", "material": material,
                "width": dimensions[0], "depth": dimensions[1],
            }
        return sections[dimensions]["id"]

    occupied = set()
    node_ids = {}
    for column in columns:
        gx, gy = grid_by_id.get(column.x_grid), grid_by_id.get(column.y_grid)
        if gx is None or gy is None or gx.axis != "x" or gy.axis != "y":
            raise ValueError(f"{column.id}: select an X and a Y grid ID.")
        joint = (gx.id, gy.id)
        if joint in occupied:
            raise ValueError(f"{column.id}: another column already occupies {gx.label}/{gy.label}.")
        occupied.add(joint)
        # For an upright ETABS frame, local 2 is +X and local 3 is +Y.
        section_id = section(column.size_y, column.size_x, column.id)
        stack = []
        for story in stories:
            node_id = f"N{len(nodes) + 1:04d}"
            nodes.append({"id": node_id, "x": gx.coordinate, "y": gy.coordinate, "level_id": story.label.strip()})
            stack.append(node_id)
        node_ids[column.id] = stack
        for lower, upper in zip(stack, stack[1:]):
            frame_columns.append({
                "id": f"C{len(frame_columns) + 1:04d}", "node_ids": [lower, upper], "section_id": section_id,
            })

    for beam in beams:
        if beam.start not in columns_by_id or beam.end not in columns_by_id or beam.start == beam.end:
            raise ValueError(f"{beam.id}: select two different reviewed column IDs.")
        section_id = section(beam.width, beam_depths.get(beam.id), beam.id)
        for index, story in enumerate(stories):
            if story.label.strip() in beam_levels:
                frame_beams.append({
                    "id": f"B{len(frame_beams) + 1:04d}",
                    "node_ids": [node_ids[beam.start][index], node_ids[beam.end][index]],
                    "section_id": section_id,
                })
    model = {
        "schema_version": "1.0", "units": "m", "grids": axes,
        "levels": [{"id": story.label.strip(), "elevation": story.elevation} for story in stories],
        "nodes": nodes, "columns": frame_columns, "beams": frame_beams, "slabs": [],
        "sections": list(sections.values()),
    }
    validate_model(model)
    return model
