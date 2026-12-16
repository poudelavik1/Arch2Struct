"""Local Streamlit review app for Arch2Struct DXF inputs."""

import hashlib
import json
import math
import os
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
import matplotlib
import pandas as pd
import streamlit as st

from arch2struct.dxf import UNIT_FACTORS, layer_names, read_drawing
from arch2struct.elevation import Level, match_elevation, read_elevation
from arch2struct.frame import build_frame_model
from arch2struct.plan import Column, GridLine, Span, read_plan
from arch2struct.vision import SUPPORTED_SUFFIXES, read_raster

matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle

from arch2struct.preview import create_preview


ROOT = Path(__file__).resolve().parent
_UNIT_OPTIONS = ["Automatic", *UNIT_FACTORS]
_COLOR = {"grid": "#60788b", "beam": "#126b9a", "wall": "#806192", "column": "#16395c", "review": "#a45113"}


def _crop(value):
    if not value.strip():
        return None
    try:
        points = tuple(float(part) for part in value.split(","))
        if len(points) == 4:
            return points
    except ValueError:
        pass
    raise ValueError("Enter a crop as min X, min Y, max X, max Y in raw drawing coordinates.")


def _view_options(side):
    unit = st.selectbox(f"{side} drawing units", _UNIT_OPTIONS)
    crop = st.text_input(f"{side} crop", placeholder="min X, min Y, max X, max Y")
    scale_mode = st.selectbox(f"{side} coordinates", ["Full-size model space", "Paper size from title scale", "Manual paper scale"])
    scale = st.number_input(f"{side} manual scale denominator", min_value=0.001, value=100.0,
                            help="Used when the coordinate option is Manual paper scale.")
    pixels_per_metre = st.number_input(
        f"{side} raster calibration (pixels per metre)", min_value=0.001, value=100.0,
        help="Required for PDF/image inputs. Calibrate from a known printed dimension; the detector never infers physical scale.",
    )
    page = st.number_input(f"{side} PDF page", min_value=1, value=1, step=1)
    dpi = st.number_input(f"{side} PDF render DPI", min_value=36, max_value=600, value=180, step=12)
    use_ocr = st.checkbox(f"{side} local PaddleOCR", value=True)
    return dict(unit=None if unit == "Automatic" else unit, crop=crop,
                paper_scale=scale if scale_mode == "Manual paper scale" else None,
                use_title_scale=scale_mode == "Paper size from title scale",
                pixels_per_metre=pixels_per_metre, page=int(page), dpi=int(dpi), use_ocr=use_ocr)


def _read_view(path, filename, options, *, view, layers, sizes, annotation_unit):
    suffix = Path(filename).suffix.casefold()
    if suffix == ".dxf":
        drawing = read_drawing(path, **{**options, "crop": _crop(options["crop"])})
    elif suffix in SUPPORTED_SUFFIXES:
        drawing = read_raster(
            path, pixels_per_metre=options["pixels_per_metre"], page=options["page"], dpi=options["dpi"],
            weights=os.environ.get("ARCH2STRUCT_YOLO_WEIGHTS"), view=view,
            minimum_line_m=sizes["min_grid_length"], crop=_crop(options["crop"]), use_ocr=options["use_ocr"],
        )
    else:
        raise ValueError(f"Unsupported drawing type {suffix!r}.")
    if view == "plan":
        return read_plan(
            drawing, **{name: layers[name] for name in ("grid_layers", "column_layers", "beam_layers", "wall_layers")},
            **sizes,
        ), drawing.unit_note
    return read_elevation(
        drawing, grid_layers=layers["elevation_grid_layers"], level_layers=layers["level_layers"],
        annotation_unit=annotation_unit, min_grid_length=sizes["min_grid_length"],
    ), drawing.unit_note


def _detect(plan_file, elevation_file, plan_options, elevation_options, layers, sizes, annotation_unit):
    with TemporaryDirectory(prefix="arch2struct-dxf-") as folder:
        files = (plan_file, elevation_file)
        paths = [Path(folder) / (name + Path(file.name).suffix.casefold())
                 for name, file in zip(("plan", "elevation"), files)]
        for path, file in zip(paths, files):
            path.write_bytes(file.getvalue())
        plan, plan_units = _read_view(paths[0], plan_file.name, plan_options, view="plan", layers=layers,
                                      sizes=sizes, annotation_unit=annotation_unit)
        elevation, elevation_units = _read_view(paths[1], elevation_file.name, elevation_options, view="elevation",
                                                layers=layers, sizes=sizes, annotation_unit=annotation_unit)
    return plan, elevation, plan_units, elevation_units


def _source_panel():
    with st.expander("DXF inputs", expanded="detection" not in st.session_state):
        with st.form("detection", border=False):
            left, right = st.columns(2)
            with left:
                extensions = [item.lstrip(".") for item in sorted(SUPPORTED_SUFFIXES)]
                plan_file = st.file_uploader("Typical floor plan DXF, PDF or image", type=extensions)
            with right:
                elevation_file = st.file_uploader("Elevation DXF, PDF or image", type=extensions,
                                                 help="Leave blank when the elevation is in the plan file. Set separate crops below.")
            with st.expander("Units, crops and layers"):
                left, right = st.columns(2)
                with left:
                    plan_options = _view_options("Plan")
                    layers = {
                        f"{kind.lower()}_layers": layer_names(st.text_input(f"Plan {kind.lower()} layer names"))
                        for kind in ("Grid", "Column", "Beam", "Wall")
                    }
                with right:
                    elevation_options = _view_options("Elevation")
                    layers["elevation_grid_layers"] = layer_names(st.text_input("Elevation grid layer names"))
                    layers["level_layers"] = layer_names(st.text_input("Elevation level text layers"))
                    annotation_unit = st.selectbox("Unit of level numbers without a suffix", list(UNIT_FACTORS), index=2)
                st.caption("Raster inputs need a trained YOLO model at ARCH2STRUCT_YOLO_WEIGHTS and a pixels-per-metre calibration. PDF pages render locally; OCR and object detection use optional local dependencies. Raster crops use pixel bounds; DXF crops use drawing coordinates.")
                first, second, third, fourth = st.columns(4)
                sizes = {
                    "min_grid_length": first.number_input("Minimum grid length (m)", min_value=0.1, value=2.0),
                    "min_column_size": second.number_input("Minimum column size (m)", min_value=0.01, value=0.15),
                    "max_column_size": third.number_input("Maximum column size (m)", min_value=0.01, value=1.5),
                    "snap_tolerance": fourth.number_input("Off-grid flag above (m)", min_value=0.001, value=0.12),
                }
            submitted = st.form_submit_button("Detect drawing geometry", type="primary")
        if submitted:
            if not plan_file:
                st.error("Upload a typical floor plan DXF.")
                return
            elevation_file = elevation_file or plan_file
            try:
                with st.spinner("Reading drawing geometry…"):
                    result = _detect(plan_file, elevation_file, plan_options, elevation_options, layers, sizes, annotation_unit)
            except Exception as error:
                st.error(f"Could not read the drawing inputs. {error}")
                return
            st.session_state.pop("validated", None)
            st.session_state.pop("edb", None)
            st.session_state["detection"] = (*result, plan_file.name, elevation_file.name)
            st.session_state["revision"] = st.session_state.get("revision", 0) + 1


def _table(key, rows, fields, *, text=(), flags=(), readonly=(), titles=None):
    """Use fixed dtypes so an empty detection can still be edited."""
    frame = pd.DataFrame(rows, columns=fields)
    for name in fields:
        if name in text:
            frame[name] = frame[name].astype("string")
        elif name in flags:
            frame[name] = frame[name].astype("boolean")
        else:
            frame[name] = frame[name].astype("Float64")
    titles = titles or {}
    config = {name: st.column_config.Column(titles.get(name, name)) for name in fields}
    for name in fields:
        if name not in text and name not in flags:
            config[name] = st.column_config.NumberColumn(titles.get(name, name), format="%.4f")
    edited = st.data_editor(
        frame.style.map(lambda value: "background-color: #fff0d5; color: #763709" if pd.notna(value) and value else "",
                        subset=["review"]) if "review" in fields else frame,
        key=f"{st.session_state['revision']}:{key}", num_rows="dynamic", hide_index=True,
        column_config=config, disabled=list(readonly), width="stretch",
    )
    return [{k: None if pd.isna(v) else v for k, v in row.items()} for row in edited.to_dict("records")]


def _text(row, key):
    return str(row[key]).strip() if row[key] is not None else ""


def _grid_editor(key, grids):
    fields = ("id", "axis", "label", "coordinate", "review")
    edits = _table(key, list(map(asdict, grids)), fields, text=("id", "axis", "label", "review"),
                   readonly=("review",), titles={"coordinate": "Coordinate (m)", "review": "Source flag", "label": "Bubble"})
    return [
        GridLine(_text(row, "id"), _text(row, "axis").lower(), row["coordinate"], _text(row, "label"), _text(row, "review"))
        for row in edits
    ]


def _column_editor(columns):
    fields = ("id", "x_grid", "y_grid", "size_x", "size_y", "x", "y", "review")
    rows = _table("columns", [asdict(c) for c in columns], fields,
                  text=("id", "x_grid", "y_grid", "review"), readonly=("x", "y", "review"),
                  titles={"x_grid": "X grid ID", "y_grid": "Y grid ID", "size_x": "Size X (m)", "size_y": "Size Y (m)",
                          "x": "Source X (m)", "y": "Source Y (m)", "review": "Source flag"})
    return [
        Column(_text(row, "id"), _text(row, "x_grid"), _text(row, "y_grid"), row["x"], row["y"],
               row["size_x"], row["size_y"], _text(row, "review"))
        for row in rows
    ]


def _span_editor(kind, spans):
    extra = "depth" if kind == "beams" else "offset_m"
    fields = ("id", "start", "end", "width", extra, "review")
    rows = _table(kind, [asdict(span) for span in spans], fields, text=("id", "start", "end", "review"),
                  readonly=("review",), titles={"start": "Start column", "end": "End column", "depth": "Depth (m)",
                                               "width": "Width (m)", "offset_m": "Grid offset (m)", "review": "Source flag"})
    return (
        [Span(_text(row, "id"), _text(row, "start"), _text(row, "end"), row["width"], _text(row, "review"),
              row.get("offset_m") or 0.0) for row in rows],
        {_text(row, "id"): row[extra] for row in rows},
    )


def _level_editor(levels):
    known = [level.elevation for level in levels if level.include and level.elevation is not None]
    base = min(known, default=0)
    data = [
        {**asdict(level), "beams": bool(level.include and level.elevation is not None and level.elevation > base)}
        for level in levels
    ]
    fields = ("include", "label", "elevation", "beams", "source", "review")
    rows = _table("levels", data, fields, text=("label", "source", "review"), flags=("include", "beams"),
                  readonly=("source", "review"), titles={"elevation": "Elevation (m)", "beams": "Place beams",
                                                         "source": "DXF text", "review": "Source flag"})
    levels = [
        Level(_text(row, "label"), row["elevation"], _text(row, "source"), _text(row, "review"), bool(row["include"]))
        for row in rows
    ]
    return levels, [level.label for level, row in zip(levels, rows) if level.include and row["beams"]]


def _finite(value):
    return value is not None and math.isfinite(value)


def _draw_plan(grids, columns, beams, walls):
    figure, view = plt.subplots(figsize=(8, 4.4), layout="constrained")
    coordinates = {line.id: line for line in grids if line.axis in ("x", "y") and _finite(line.coordinate)}
    centers = {}
    for line in coordinates.values():
        position = line.coordinate
        color = _COLOR["review" if line.review or not line.label else "grid"]
        if line.axis == "x":
            view.axvline(position, color=color, linestyle="--", alpha=0.65, linewidth=1)
            view.text(position, 0.995, line.label or line.id, transform=view.get_xaxis_transform(),
                      color=color, ha="center", va="top", fontsize=9)
        else:
            view.axhline(position, color=color, linestyle="--", alpha=0.65, linewidth=1)
            view.text(0.01, position, line.label or line.id, transform=view.get_yaxis_transform(),
                      color=color, ha="left", va="bottom", fontsize=9)
    for column in columns:
        gx, gy = coordinates.get(column.x_grid), coordinates.get(column.y_grid)
        raw = (column.x, column.y)
        has_raw = all(map(_finite, raw))
        snapped = (gx.coordinate, gy.coordinate) if gx and gy and gx.axis == "x" and gy.axis == "y" else None
        point = snapped or (raw if has_raw else None)
        if point is None:
            continue
        centers[column.id] = point
        color = _COLOR["review" if column.review or snapped is None else "column"]
        view.plot(*point, ".", color=color)
        if _finite(column.size_x) and _finite(column.size_y) and column.size_x > 0 and column.size_y > 0:
            view.add_patch(Rectangle(
                (point[0] - column.size_x / 2, point[1] - column.size_y / 2), column.size_x, column.size_y,
                facecolor=color, edgecolor="white", linewidth=0.7, zorder=4,
            ))
        view.annotate(column.id, point, xytext=(5, 7), textcoords="offset points", color=color, fontsize=8, zorder=5)
        if has_raw and column.review and snapped:
            view.plot(*zip(raw, snapped), ".:", color=_COLOR["review"], zorder=3)
    for spans, kind, style in ((beams, "beam", "-"), (walls, "wall", ":")):
        for span in spans:
            if span.start in centers and span.end in centers:
                color = _COLOR["review" if span.review else kind]
                x, y = map(list, zip(centers[span.start], centers[span.end]))
                if kind == "wall":
                    transverse = x if x[0] == x[1] else y
                    transverse[:] = [position + span.offset_m for position in transverse]
                view.plot(x, y, linestyle=style, color=color,
                          linewidth=2 if kind == "beam" else 2.8, zorder=2)
    view.margins(0.13)
    view.set(aspect="equal", xlabel="Plan X (m)", ylabel="Plan Y (m)")
    view.legend(handles=[Line2D([], [], color=_COLOR[kind], linestyle=style, label=label)
                         for kind, style, label in (("grid", "--", "Grid"), ("column", "-", "Column"),
                                                    ("beam", "-", "Beam"), ("wall", ":", "Wall"),
                                                    ("review", "-", "Review flag"))],
                loc="upper center", bbox_to_anchor=(0.5, -0.16), frameon=False, ncol=5, fontsize=8)
    st.pyplot(figure, width="stretch")
    plt.close(figure)


def _export_download(model_json, catalog):
    with TemporaryDirectory(prefix="arch2struct-review-") as folder:
        source, output = (Path(folder) / name for name in ("reviewed-frame.json", "reviewed-frame.edb"))
        source.write_text(model_json, encoding="utf-8")
        args = [sys.executable, "-m", "arch2struct", "export-etabs", str(source), str(output)]
        if catalog:
            args.extend(["--catalog-material", *catalog])
        result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=180, env={**os.environ, "PYTHONUTF8": "1"})
        if result.returncode or not output.is_file():
            raise ValueError(result.stderr.strip() or "ETABS did not produce a native model.")
        return output.read_bytes()


def _export_panel(grids, columns, beams, beam_depths, levels, beam_levels, match):
    left, right = st.columns(2)
    material = left.text_input("Confirmed ETABS concrete material", placeholder="4000Psi")
    typical_depth = right.number_input("Beam depth for blank rows (m)", min_value=0.001, value=None, format="%.3f")
    if match.review:
        st.warning(match.review)
        manual = st.checkbox("I verified that the elevation and the reviewed plan belong to the same frame.")
    else:
        manual = False
        st.success(f"Elevation matched plan {match.axis.upper()} via {', '.join(match.labels)}."
                   + (" Elevation is mirrored." if match.mirrored else ""))
    confirmed = st.checkbox("I verified the flags and member sizes, and confirmed that this typical plan repeats at the selected levels.")
    effective_depths = {beam.id: beam_depths[beam.id] if beam_depths[beam.id] is not None else typical_depth for beam in beams}
    state = json.dumps([list(map(asdict, records)) for records in (grids, columns, beams, levels)])
    digest = hashlib.sha256(repr((state, effective_depths, material, beam_levels, asdict(match), manual, confirmed)).encode()).hexdigest()
    if st.button("Validate reviewed model", type="primary", disabled=not confirmed or bool(match.review and not manual)):
        st.session_state.pop("validated", None)
        st.session_state.pop("edb", None)
        try:
            if any(not _finite(grid.coordinate) for grid in grids):
                raise ValueError("Enter a finite coordinate for each grid line.")
            model = build_frame_model(grids, columns, beams, levels, material=material,
                                      beam_depths=effective_depths, beam_levels=beam_levels)
        except ValueError as error:
            st.error(str(error))
        else:
            st.session_state["validated"] = (digest, model)

    validated = st.session_state.get("validated")
    if not validated or validated[0] != digest:
        st.info("Validate the current review to preview the 3D frame and unlock export.")
        return

    model = validated[1]
    st.success(f"Validated {len(model['nodes'])} joints, {len(model['columns'])} columns and {len(model['beams'])} beams.")
    figure = create_preview(model)
    st.pyplot(figure, width="stretch")
    plt.close(figure)
    model_json = json.dumps(model, indent=2, allow_nan=False) + "\n"
    st.download_button("Download reviewed JSON", model_json, "reviewed-frame.json", "application/json", on_click="ignore")
    with st.expander("ETABS catalog material (optional)"):
        st.caption("Fill all three fields when the material is absent from a new ETABS model.")
        left, middle, right = st.columns(3)
        details = left.text_input("Region"), middle.text_input("Standard"), right.text_input("Grade")
    catalog = (material.strip(), *(value.strip() for value in details)) if all(details) else ()
    export_key = (digest, catalog)
    if st.button("Create native ETABS model", disabled=sys.platform != "win32" or (any(details) and not all(details))):
        st.session_state.pop("edb", None)
        try:
            with st.spinner("Creating the .edb in a separate ETABS instance…"):
                content = _export_download(model_json, catalog)
            st.session_state["edb"] = (export_key, content)
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            st.error(f"Native ETABS export failed. {error}")
    if sys.platform != "win32":
        st.caption("Native export is available from a Windows session with ETABS 21.")
    edb = st.session_state.get("edb")
    if edb and edb[0] == export_key:
        st.download_button("Download ETABS .edb", edb[1], "reviewed-frame.edb", "application/octet-stream", on_click="ignore")


def main():
    st.set_page_config(page_title="Arch2Struct · DXF review", page_icon="🏗", layout="wide")
    st.title("Arch2Struct")
    st.caption("Review a rectangular reinforced-concrete frame before exporting to ETABS 21.")
    _source_panel()
    detection = st.session_state.get("detection")
    if not detection:
        st.info("Upload a typical plan and its elevation. Use the drawing options to isolate views on combined sheets.")
        return

    plan, elevation, plan_units, elevation_units, plan_filename, elevation_filename = detection
    st.caption(f"Plan: {plan_filename} · {plan_units} | Elevation: {elevation_filename} · {elevation_units}")
    for warning in dict.fromkeys((*plan.warnings, *elevation.warnings)):
        st.warning(warning)
    plan_tab, elevation_tab, export_tab = st.tabs(["Plan review", "Elevation review", "Validate and export"])
    with plan_tab:
        if plan.rotation_deg:
            st.caption(f"Plan coordinates are aligned to the detected grid ({plan.rotation_deg:.2f}° from drawing X).")
        st.subheader("Grid lines")
        grids = _grid_editor("plan-grid", plan.grids)
        st.subheader("Columns")
        columns = _column_editor(plan.columns)
        st.subheader("Beams")
        beams, depths = _span_editor("beams", plan.beams)
        with st.expander("Wall references"):
            st.caption("Wall spans are visual references for this frame model.")
            walls, _ = _span_editor("walls", plan.walls)
        _draw_plan(grids, columns, beams, walls)
    with elevation_tab:
        st.subheader("Levels")
        levels, beam_levels = _level_editor(elevation.levels)
        st.subheader("Elevation grid labels")
        elevation_grids = _grid_editor("elevation-grid", elevation.grids)
        match = match_elevation([grid for grid in grids if _finite(grid.coordinate)],
                                [grid for grid in elevation_grids if _finite(grid.coordinate)])
        if match.review:
            st.warning(match.review)
        else:
            st.success(f"Matched plan axis {match.axis.upper()} through {', '.join(match.labels)}.")
    with export_tab:
        _export_panel(grids, columns, beams, depths, levels, beam_levels, match)


if __name__ == "__main__":
    main()
