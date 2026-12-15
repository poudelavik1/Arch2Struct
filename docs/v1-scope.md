# v1 scope

## Input

- One building on a single rectangular structural grid. The two grid directions are orthogonal and bay lengths may vary. Columns stack vertically at grid intersections. Beams follow grid lines.
- 2D DXF plans for each distinct level and one or more 2D DXF elevations or sections showing all modeled story levels. Indicate which file, layer or drawing region contains each view when a DXF includes multiple drawings.
- Use drawing units when declared. Require an explicit unit or scale for unitless or ambiguously scaled drawings. Associate repeated plans with the corresponding story names.
- Derive grid lines, column positions, beam connectivity and story elevations from explicit drawing information or engineer-confirmed inputs. Confirm the RC moment-frame system and obtain project-supplied section and material assignments. Where architectural sheets omit framing, use structural sheets or explicit user input.

## Output

- An editable native ETABS `.edb` model created through CSI's Windows COM API, targeting ETABS 21. Include the grid, stories, joints, RC frame members and their confirmed section and material assignments.
- Surface unresolved geometry, missing assignments and source conflicts with enough detail to locate the affected story or drawing feature. Require confirmation before exporting unresolved framing as a complete model.

The output is for engineering review. Slab, diaphragm and foundation modeling, load generation, analysis, member design, detailing and code checks are outside v1. Shear-wall and dual systems, nonorthogonal grids, transfer stories and sloping members are outside v1. PDF and DWG files may serve as drawing references. The import path accepts DXF.

## v1 acceptance

1. On a verified plan and elevation set, compare grid spacing, story elevations, member counts, section assignments and member connectivity with a manually checked reference.
2. Open the exported `.edb` in ETABS 21 and verify that the grid, stories and frame members match the checked reference.
3. Confirm that missing units, contradictory story levels and out-of-scope geometry produce actionable diagnostics without silently changing the structural layout.
