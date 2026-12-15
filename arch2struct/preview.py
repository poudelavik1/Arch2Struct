"""Matplotlib geometry preview of a validated intermediate model."""

import numpy as np
from matplotlib import pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from mpl_toolkits.mplot3d.art3d import Line3DCollection, Poly3DCollection

from .model import node_positions


def create_preview(model):
    """Return a Matplotlib figure for a model that has passed validation."""
    positions = node_positions(model)
    figure = plt.figure(figsize=(10, 7), layout="constrained")
    figure.get_layout_engine().set(h_pad=0.16)
    view = figure.add_subplot(projection="3d", proj_type="ortho")
    view.view_init(elev=25, azim=-57)
    view.grid(False)

    x_lines = [line["coordinate"] for line in model["grids"]["x"]]
    y_lines = [line["coordinate"] for line in model["grids"]["y"]]
    levels = sorted(model["levels"], key=lambda level: level["elevation"])
    base = levels[0]["elevation"]
    grid_segments = [
        [(x, min(y_lines), base), (x, max(y_lines), base)] for x in x_lines
    ] + [
        [(min(x_lines), y, base), (max(x_lines), y, base)] for y in y_lines
    ]
    grid_color = "#8b9dae"
    view.add_collection3d(Line3DCollection(grid_segments, colors=grid_color, linestyles="dashed", linewidths=1))
    legend = [Line2D([], [], color=grid_color, linestyle="dashed", label="Grid")]

    for collection, color, label in (("columns", "#18375e", "Columns"), ("beams", "#bd512e", "Beams")):
        segments = [[positions[node] for node in member["node_ids"]] for member in model[collection]]
        if segments:
            view.add_collection3d(Line3DCollection(segments, colors=color, linewidths=2.5))
            legend.append(Line2D([], [], color=color, linewidth=2.5, label=label))

    surfaces = [[positions[node] for node in slab["node_ids"]] for slab in model["slabs"]]
    if surfaces:
        slab_color = "#55b6a4"
        view.add_collection3d(
            Poly3DCollection(surfaces, facecolors=slab_color, edgecolors="#288879", alpha=0.28, linewidths=0.8)
        )
        legend.append(Patch(facecolor=slab_color, alpha=0.45, label="Slabs"))

    if positions:
        joint_color = "#182235"
        view.scatter(*zip(*positions.values()), s=14, color=joint_color, depthshade=False)
        legend.append(
            Line2D([], [], marker="o", linestyle="none", color=joint_color, markersize=4, label="Nodes")
        )

    elevations = [level["elevation"] for level in levels]
    view.set_zticks(elevations, labels=[f"{level['id']}  {level['elevation']:g}" for level in levels])
    view.tick_params(axis="z", pad=9)
    view.set(xlabel="X (m)", ylabel="Y (m)")
    view.set_zlabel("Z (m)", labelpad=23)
    _fit_model(view, positions, x_lines, y_lines, elevations)
    view.legend(handles=legend, loc="upper left", frameon=False)
    figure.suptitle("Arch2Struct · Intermediate model", fontsize=18, fontweight="bold")
    return figure


def _fit_model(view, positions, x_lines, y_lines, elevations):
    points = np.array(
        [
            (min(x_lines), min(y_lines), min(elevations)),
            (max(x_lines), max(y_lines), max(elevations)),
            *positions.values(),
        ],
        dtype=float,
    )
    low, high = points.min(axis=0), points.max(axis=0)
    spans = high - low
    padding = np.maximum(spans * 0.06, spans.max() * 0.04)
    limits = np.column_stack((low - padding, high + padding))
    view.set_xlim(*limits[0])
    view.set_ylim(*limits[1])
    view.set_zlim(*limits[2])
    view.set_box_aspect(spans + 2 * padding)
