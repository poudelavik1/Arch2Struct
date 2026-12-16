# Arch2Struct

Arch2Struct converts a reviewed typical DXF plan and its elevation into an editable ETABS model of a reinforced-concrete moment frame on a rectangular grid.

- [v1 scope and acceptance criteria](docs/v1-scope.md)
- [Drawing reference collection](data/README.md)
- [Intermediate model contract](docs/intermediate-model.md)
- [JSON Schema](arch2struct/model.schema.json)
- [DXF detection, review and native export](docs/dxf-review.md)
- [PDF/image recognition and local training data](data/vision/README.md)

## Windows setup

Use 64-bit Python 3.12 and ETABS 21 for the initial integration target. Run these commands in PowerShell from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -c "import ezdxf, shapely, numpy, comtypes.client"
```

ETABS automation requires a licensed local installation with the CSI COM API registered. The ETABS installation includes `CSI API ETABS v1.chm`. See the [CSI developer reference](https://www.csiamerica.com/developer).

## Review a DXF drawing set

```powershell
.\.venv\Scripts\python.exe -m streamlit run review_app.py --server.address 127.0.0.1
```

Upload a typical floor plan and its elevation. Review the candidate grids, columns, beams and levels, confirm frame and material assignments, and generate a native `.edb` or intermediate JSON. For a worked example, generate the [synthetic DXF pair](docs/dxf-review.md#try-the-demo).

PDF, PNG, JPEG, TIFF and BMP views use the optional local recognition stack in [Phase 6](data/vision/README.md). Raster views require a locally trained YOLO checkpoint (`ARCH2STRUCT_YOLO_WEIGHTS`) and a reviewed pixels-per-metre calibration. DXF remains available without the vision extras.

## Validate and preview a model

```powershell
.\.venv\Scripts\python.exe -m arch2struct validate examples/two-storey-frame.json
.\.venv\Scripts\python.exe -m arch2struct preview examples/two-storey-frame.json --output output/two-storey-frame.png
```

Omit `--output` to open a rotatable Matplotlib window. Preview validates the model before drawing it. Both commands return a nonzero exit code for invalid input and print the errors to standard error. From Python, use `arch2struct.model.load_model(path)` for a JSON file or `validate_model(model)` for an in-memory document. These commands run without launching ETABS.

The Git remote is [poudelavik1/Arch2Struct](https://github.com/poudelavik1/Arch2Struct). Keep source changes there and store original project drawings in the ignored `data/raw/` directory.
