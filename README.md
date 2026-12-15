# Arch2Struct

Arch2Struct v1 turns 2D DXF plans and elevations into an editable ETABS model of a reinforced-concrete moment frame on a rectangular grid. This repository currently contains the Phase 0 setup.

- [v1 scope and acceptance criteria](docs/v1-scope.md)
- [Drawing reference collection](data/README.md)

## Windows setup

Use 64-bit Python 3.12 and ETABS 21 for the initial integration target. Run these commands in PowerShell from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -c "import ezdxf, shapely, numpy, comtypes.client"
```

ETABS automation requires a licensed local installation with the CSI COM API registered. The ETABS installation includes `CSI API ETABS v1.chm`. See the [CSI developer reference](https://www.csiamerica.com/developer).

The Git remote is [poudelavik1/Arch2Struct](https://github.com/poudelavik1/Arch2Struct). Keep source changes there and store original project drawings in the ignored `data/raw/` directory.
