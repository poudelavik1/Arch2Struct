"""Write a validated simple moment frame to a new native ETABS 21 model."""

import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from .model import node_positions, validate_model


class EtabsExportError(RuntimeError):
    """ETABS could not create the requested native model."""


def _checked(result, operation):
    sequence = isinstance(result, (tuple, list))
    status = result[-1] if sequence else result
    if status != 0:
        raise EtabsExportError(f"{operation} failed in ETABS (code {status}).")
    return result[:-1] if sequence else None


def _write_stories(target, levels):
    names = [level["id"] for level in levels[1:]]
    heights = [high["elevation"] - low["elevation"] for low, high in zip(levels, levels[1:])]
    count = len(heights)
    _checked(target.Story.SetStories_2(
        levels[0]["elevation"], count, names, heights, [True] * count, [""] * count,
        [False] * count, [0.0] * count, [0x777777] * count,
    ), "Set stories")
    base, _, actual_names, elevations, *_ = _checked(
        target.Story.GetStories_2(0.0, 0, [], [], [], [], [], [], [], []), "Read stories back"
    )
    if (
        tuple(names) != tuple(actual_names)
        or not math.isclose(base, levels[0]["elevation"], rel_tol=0, abs_tol=1e-7)
        or any(not math.isclose(a, b["elevation"], rel_tol=0, abs_tol=1e-7) for a, b in zip(elevations, levels[1:]))
    ):
        raise EtabsExportError("ETABS story names or elevations differ from the reviewed model.")


def _write_grid(target, grids):
    _, names = _checked(target.GridSys.GetNameList(0, []), "Find default grid system")
    if len(names) != 1:
        raise EtabsExportError("ETABS did not initialize a single Cartesian grid system.")
    grid_name = names[0]
    tables = target.DatabaseTables
    key = "Grid Definitions - Grid Lines"
    version, fields, _, _ = _checked(
        tables.GetTableForEditingArray(key, "", 0, [], 0, []), "Read editable grid table"
    )
    required = {"Name", "LineType", "ID", "Ordinate", "BubbleLoc", "Visible"}
    if not required.issubset(fields):
        raise EtabsExportError("This ETABS version returned an unsupported grid table layout.")

    data, expected = [], {}
    for axis, lines in grids.items():
        for line in lines:
            line_type = f"{axis.upper()} (Cartesian)"
            expected[line_type, line["id"]] = line["coordinate"]
            row = {
                "Name": grid_name, "LineType": line_type, "ID": line["id"],
                "Ordinate": str(line["coordinate"]), "BubbleLoc": "End" if axis == "x" else "Start",
                "Visible": "Yes",
            }
            data.extend(row.get(field, "") for field in fields)

    _checked(tables.SetTableForEditingArray(key, version, fields, len(expected), data), "Write grid lines")
    fatal, errors, _, _, log = _checked(tables.ApplyEditedTables(True, 0, 0, 0, 0, ""), "Apply grid lines")
    if fatal or errors:
        raise EtabsExportError(f"ETABS rejected the grid lines. {log}")

    _, output_fields, _, values = _checked(
        tables.GetTableForEditingArray(key, "", 0, [], 0, []), "Read grid lines back"
    )
    _checked(tables.CancelTableEditing(), "Close grid table")
    length = len(output_fields)
    rows = [dict(zip(output_fields, values[i:i + length])) for i in range(0, len(values), length)]
    actual = {(row["LineType"], row["ID"]): float(row["Ordinate"]) for row in rows if row["Name"] == grid_name}
    if actual.keys() != expected.keys() or any(
        not math.isclose(value, actual[line], rel_tol=0, abs_tol=1e-7) for line, value in expected.items()
    ):
        raise EtabsExportError("ETABS grid labels or coordinates differ from the reviewed model.")


def _write_frame(target, source, api, catalog_materials):
    concrete_type = api.eMatType_Concrete
    _, names = _checked(target.PropMaterial.GetNameList(0, [], concrete_type), "List concrete materials")
    concrete_names = set(names)
    active_ids = {member["section_id"] for member in (*source["columns"], *source["beams"])}
    for section in source["sections"]:
        if section["id"] not in active_ids:
            continue
        name = section["material"]
        if name not in concrete_names:
            catalog = catalog_materials.get(name)
            if not catalog:
                available = ", ".join(sorted(concrete_names)) or "none"
                raise EtabsExportError(
                    f"Concrete material {name!r} is unavailable in a new ETABS model. "
                    f"Available: {available}. Confirm an available material or supply its CSI catalog definition."
                )
            added, = _checked(target.PropMaterial.AddMaterial("", concrete_type, *catalog, name), f"Add material {name}")
            if added != name:
                raise EtabsExportError(f"ETABS added {added!r} instead of the confirmed concrete material {name!r}.")
            concrete_names.add(name)
        _checked(target.PropFrame.SetRectangle(
            section["id"], name, section["depth"], section["width"],
        ), f"Define section {section['id']}")

    positions = node_positions(source)
    points = {}
    for node, coordinates in positions.items():
        object_name, = _checked(target.PointObj.AddCartesian(*coordinates, "", node), f"Add joint {node}")
        points[node] = object_name
    if len(set(points.values())) != len(points):
        raise EtabsExportError("ETABS merged distinct joints. Check minimum spacing in the reviewed model.")
    for member in (*source["columns"], *source["beams"]):
        start, end = (points[node] for node in member["node_ids"])
        name, = _checked(target.FrameObj.AddByPoint(
            start, end, "", member["section_id"], member["id"],
        ), f"Add member {member['id']}")
        if member.get("rotation_deg"):
            _checked(target.FrameObj.SetLocalAxes(name, member["rotation_deg"]), f"Set roll for {member['id']}")
    if target.FrameObj.Count() != len(source["columns"]) + len(source["beams"]):
        raise EtabsExportError("ETABS member count differs from the reviewed model.")


def _write_native(model, filename, installation, catalog_materials):
    import comtypes.client

    api = comtypes.client.GetModule(str(installation / "ETABSv1.tlb"))
    helper = comtypes.client.CreateObject(api.Helper, interface=api.cHelper)
    instance = helper.CreateObject(str(installation / "ETABS.exe"))
    try:
        _checked(instance.ApplicationStart(), "Start a separate ETABS instance")
        target = instance.SapModel
        _checked(target.InitializeNewModel(api.eUnits_kN_m_C), "Initialize ETABS in kN and metres")
        levels = sorted(model["levels"], key=lambda level: level["elevation"])
        first_height = levels[1]["elevation"] - levels[0]["elevation"]
        # Create the default Cartesian system, then replace its template stories and grid ordinates.
        _checked(target.File.NewGridOnly(1, first_height, first_height, 2, 2, 1.0, 1.0), "Create frame model")
        _write_stories(target, levels)
        _write_grid(target, model["grids"])
        _write_frame(target, model, api, catalog_materials)
        _checked(target.File.Save(str(filename)), "Save native .edb")
    except Exception as failure:
        try:
            _checked(instance.ApplicationExit(False), "Close the export instance")
        except Exception as cleanup_error:
            failure.add_note(str(cleanup_error))
        raise
    else:
        _checked(instance.ApplicationExit(False), "Close the export instance")


def export_etabs(model, output, *, catalog_materials=None):
    """Create an .edb without modifying an existing file or the active ETABS session."""
    validate_model(model)
    if model["slabs"]:
        raise EtabsExportError("Native v1 export covers the moment frame. Remove slabs from the export model explicitly.")
    if len(model["levels"]) < 2 or not model["columns"] or not model["beams"]:
        raise EtabsExportError("Native export needs at least two levels and a frame with beams and columns.")
    output = Path(output).resolve()
    if output.suffix.lower() != ".edb" or output.exists():
        raise EtabsExportError("Choose a new output path ending in .edb.")
    if os.name != "nt":
        raise EtabsExportError("Native export requires ETABS 21 with COM on Windows.")
    installation = Path(os.environ.get("ARCH2STRUCT_ETABS_DIR") or (
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Computers and Structures" / "ETABS 21"
    ))
    if not all((installation / name).is_file() for name in ("ETABS.exe", "ETABSv1.tlb")):
        raise EtabsExportError("ETABS 21 was not found. Set ARCH2STRUCT_ETABS_DIR to its local installation directory.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="arch2struct-etabs-", dir=output.parent) as folder:
        temporary = Path(folder) / output.name
        try:
            _write_native(model, temporary, installation, catalog_materials or {})
        except EtabsExportError:
            raise
        except Exception as error:
            raise EtabsExportError(f"Could not complete ETABS COM export: {error}") from error
        if not temporary.is_file() or temporary.stat().st_size == 0:
            raise EtabsExportError("ETABS reported success without producing an .edb file.")
        temporary.rename(output)
    return output
