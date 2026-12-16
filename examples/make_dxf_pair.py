"""Generate a dimensioned demonstration plan and matching elevation."""

import argparse
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment


_MM = 4
_XS = (0, 4200, 9500)
_YS = (0, 4800)


def _drawing():
    drawing = ezdxf.new("R2013", units=_MM)
    for name in ("GRID", "COLUMN", "BEAM", "WALL", "LEVEL"):
        drawing.layers.new(name)
    return drawing


def _bubble(space, point, label):
    space.add_circle(point, 160, dxfattribs={"layer": "GRID"})
    space.add_text(label, height=130, dxfattribs={"layer": "GRID"}).set_placement(
        point, align=TextEntityAlignment.MIDDLE_CENTER,
    )


def _grid(space, start, end, label):
    space.add_line(start, end, dxfattribs={"layer": "GRID"})
    _bubble(space, start, label)
    _bubble(space, end, label)


def _edges(space, start, end, width, layer):
    along_x = start[1] == end[1]
    for shift in (-width / 2, width / 2):
        dx, dy = (0, shift) if along_x else (shift, 0)
        space.add_line((start[0] + dx, start[1] + dy), (end[0] + dx, end[1] + dy),
                       dxfattribs={"layer": layer})


def make_plan():
    drawing = _drawing()
    space = drawing.modelspace()
    for x, label in zip(_XS, "ABC"):
        _grid(space, (x, -550), (x, 5350), label)
    for y, label in zip(_YS, "12"):
        _grid(space, (-550, y), (10050, y), label)
    for x in _XS:
        for y in _YS:
            perimeter = [(x - 200, y - 150), (x + 200, y - 150), (x + 200, y + 150), (x - 200, y + 150)]
            space.add_lwpolyline(perimeter, close=True, dxfattribs={"layer": "COLUMN"})
            hatch = space.add_hatch(dxfattribs={"layer": "COLUMN"})
            hatch.paths.add_polyline_path(perimeter, is_closed=True)
        _edges(space, (x, 150), (x, 4650), 250, "BEAM")
    for y in _YS:
        for left, right in zip(_XS, _XS[1:]):
            _edges(space, (left + 200, y), (right - 200, y), 250, "BEAM")
    _edges(space, (200, 4800), (4000, 4800), 160, "WALL")
    return drawing


def make_elevation():
    drawing = _drawing()
    space = drawing.modelspace()
    for x, label in zip(_XS, "ABC"):
        _grid(space, (x, -450), (x, 7100), label)
    for elevation, label, value in ((0, "Base", "±0.000"), (3200, "FFL", "+3.200"), (6650, "Roof", "+6.650")):
        space.add_text(label, height=120, dxfattribs={"layer": "LEVEL"}).set_placement((-1850, elevation))
        space.add_text(value, height=120, dxfattribs={"layer": "LEVEL"}).set_placement((-1100, elevation))
        space.add_line((-400, elevation), (9900, elevation), dxfattribs={"layer": "LEVEL"})
    return drawing


def write_pair(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name, factory in (("typical-plan.dxf", make_plan), ("frame-elevation.dxf", make_elevation)):
        factory().saveas(folder / name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=Path("output/dxf-example"))
    write_pair(parser.parse_args().folder)
