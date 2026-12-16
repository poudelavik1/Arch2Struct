# DXF review and ETABS export

## Read the drawings

1. Run the [Streamlit app](../README.md#review-a-dxf-drawing-set). Upload a typical floor plan DXF and its matching elevation DXF, or upload one DXF that contains both. Use separate crops to isolate views on a combined drawing. Enter each crop as `min X, min Y, max X, max Y` in raw DXF coordinates. Include the full grid lines, bubbles and elevation annotations.
2. Start with automatic layers or enter comma-separated exact DXF layer names. Common names such as `GRID`, `RC_GRID`, `COLUMN`, `BEAM` and `WALL` are recognized by their layer-name tokens. Set explicit layer names when the file uses a different convention or mixes structural and architectural views.
3. Check the reported units against a known span. The reader uses a manual unit override, then `$INSUNITS`, then an explicit title-block unit declaration. A title scale such as `1:100` normally describes plotting. If model-space coordinates were drawn at paper size, choose **Paper size from title scale** or enter the denominator manually. Choose the paper coordinate unit as well when it differs from the DXF unit.

The plan reader uses straight grid-layer lines and nearby text or circle bubbles. It can rotate a rectangular plan into its own grid axes. Candidate columns come from rectangular closed polylines and straight hatch boundaries on column layers. The table retains their drawn centers and suggests the nearest grid intersection. Beams and walls come from parallel edges on their corresponding layers where the edges span grid columns. Adjacent column locations split a continuous pair into separate spans.

The elevation reader recognizes text and attributes such as `FFL +3.200`, `±0.000` and `Roof +6.650 m`. It can associate nearby names and values on the same row. A value's explicit suffix takes precedence over the selected annotation unit, which defaults to metres. Parapet and other secondary annotations are excluded by default. Shared bubble labels and matching spacing identify the plan axis, including mirrored elevations.

## Confirm the frame

Edit the grids, columns, beams and levels in the review tables. Each grid row has an internal ID for the column table and a bubble label for ETABS. You can add rows for missed objects and remove false detections. Orange marks in the plan and **Source flag** cells identify uncertain items such as missing grid labels, conflicting beam widths and off-grid columns. Source flags stay visible after edits. If the elevation match is unresolved, compare the drawings and explicitly confirm the match before validating.

Beam line pairs establish a possible width. Enter the confirmed depth for each beam or supply a fallback depth for blank rows. Enter the confirmed ETABS concrete material. Include the base and upper levels, and select where to place the typical-plan beams. Columns repeat through every adjacent included level. The workflow assumes one typical plan repeats vertically. Review wall spans as context. Slabs, structural walls, loads, restraints, and design assignments are outside this export.

**Validate reviewed model** checks the Phase 1 contract and shows its 3D preview. Download the JSON or create a native ETABS model. Editing an input after validation requires a fresh validation before the updated model can be downloaded.

## Native ETABS 21

On Windows the exporter starts a separate ETABS 21 instance, sets the reviewed rectangular grid and story heights, creates shared joints and rectangular concrete frame sections, and saves a new `.edb`. ETABS calls the lowest level `Base`. It retains the reviewed base elevation and higher story names. The export checks story and grid coordinates against the reviewed JSON. The ETABS installation default is `C:\Program Files\Computers and Structures\ETABS 21`. Set `ARCH2STRUCT_ETABS_DIR` when the installation is elsewhere.

Use the confirmed material name found in a new ETABS model. To add a material from the installed CSI catalog, enter the exact region, standard and grade. The exporter reports unavailable materials and failed imports so they can be corrected. ETABS uses [its local axes](https://docs.csiamerica.com/help-files/etabs/Menus/Assign/Frame/Local_Axes_Frames.htm) and the [rectangular-section API](https://docs.csiamerica.com/help-files/etabs-api-2016/html/5cd12822-51cc-7148-0807-ccafcadb78e9.htm).

To export a reviewed JSON file from PowerShell:

```powershell
.\.venv\Scripts\python.exe -m arch2struct export-etabs output/reviewed-frame.json output/reviewed-frame.edb
```

## Try the demo

Generate a synthetic plan and elevation under `output/dxf-example/`.

```powershell
.\.venv\Scripts\python.exe examples/make_dxf_pair.py
```

Upload `typical-plan.dxf` and `frame-elevation.dxf` with automatic detection. The plan has a 4.2 m and 5.3 m bay in X and a 4.8 m bay in Y. The levels are 0 m, 3.2 m and 6.65 m. For this demo, enter `4000Psi` and a fallback beam depth of 0.50 m. Place beams at the two upper levels. The expected export has 18 joints, 12 columns and 14 beams.
