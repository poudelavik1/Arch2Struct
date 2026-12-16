# Intermediate model 1.0

The [JSON Schema](../arch2struct/model.schema.json) defines the interchange format. The Python validator also checks references and geometry within the document. Producers and consumers should run both checks through the same validator.

| Field | Contract |
| --- | --- |
| `schema_version`, `units` | Use `"1.0"` and `"m"`. Normalize every coordinate, elevation and section dimension to metres before writing the model. |
| `grids` | One rectangular grid with `x` and `y` lists. Each line has an ID and the fixed coordinate on that axis. Dimensions can vary by bay. |
| `levels` | Each level has an ID and an elevation relative to a shared datum. Use positive Z upwards. Negative elevations are allowed. |
| `nodes` | Each joint has an ID, X and Y coordinates, and a `level_id`. Its level supplies Z. Use one shared node ID wherever elements are intended to meet. |
| `columns`, `beams` | Each frame member has an ID, an ordered I/J pair in `node_ids`, and a `section_id`. An optional `rotation_deg` gives roll about the I-to-J axis from CSI's default local orientation. Omitting roll means zero. |
| `slabs` | Each slab has an ID, a perimeter `node_ids` list and a `section_id`. Supply an ordered exterior ring on a single level and omit the repeated closing vertex. Either winding works. The schema represents horizontal slabs without openings for preview. Slab export remains outside the Phase 0 ETABS scope. |
| `sections` | Reusable section definitions carry an ID, a `kind` and the project’s confirmed concrete `material` name. Rectangular frame sections use `width` (CSI t2, measured along local axis 3) and `depth` (CSI t3, measured along local axis 2). Slab sections use `thickness`. |

IDs are case-sensitive. They are unique within each collection, with separate grid ID namespaces for X and Y. Arrays can be in any order except for frame endpoints and slab perimeters. Sections and nodes can be shared across elements. Producers may leave element collections empty while assembling a model.

The validator rejects repeated IDs, unresolved references, coincident nodes, repeated frame connectivity and incompatible sections. It uses an absolute tolerance of 0.000001 m for coordinate comparisons and Euclidean distance for coincident nodes on one level. Grid lines on the same axis and levels must be farther apart than that tolerance. Columns are vertical between different levels at grid intersections. Beams are horizontal on one level and follow a grid line. Slabs require a simple perimeter with positive area. Split frame members at any intended intermediate joint and refer to that joint by ID. Geometric intersections create no implicit connectivity.

Use a new schema version for breaking changes and update the schema, validator and representative model together. This format records geometry and section assignments for engineering review. Design checks are outside its remit.

The validator reports paths into the JSON document, such as `/beams/2/node_ids/1` for the J endpoint of the third beam. Run the contract tests with `python -m unittest discover -s tests`. See the [CSI Analysis Reference](https://docs.csiamerica.com/manuals/etabs/Analysis%20Reference.pdf#page=137) for frame-section axes.
