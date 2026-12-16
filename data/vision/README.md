# Raster detector data

Phase 6 keeps all detector weights and labelled source sheets local. The repository does not redistribute third-party plan datasets, private CSI/Hints projects, or model weights. Check each dataset's current licence, attribution and redistribution terms before using CubiCasa5K, FloorPlanCAD or a Roboflow export. Do not upload confidential drawings to a hosted labelling service without permission.

## Detector labels

Train an Ultralytics detection model with these exact class names and order:

```yaml
names:
  0: column
  1: grid_bubble
  2: level_mark
```

Label each distinct column footprint, grid bubble, and structural level marker with a tight bounding box. Keep whole drawing sheets and near-duplicate revisions in the same train/validation/test split to avoid leaking the same project across splits. Include varied scan quality, scale, orientation, line weights and both plan and elevation views. The reader uses code for line geometry, grid spacing, column sizes, member pairing, snapping and level construction; object detection does not output structural dimensions.

FloorPlanCAD and CubiCasa5K are useful for sheet variety and pretraining experiments, but their native labels are not this project's three detection classes. Map only appropriate annotations, then hand-label and review project-specific samples. For a Roboflow export, select Ultralytics YOLO detection format and inspect the exported class order before training.

## Train and connect a local model

Install optional dependencies from the repository root:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-vision.txt
```

Prepare an Ultralytics dataset YAML with the class names above and `train`, `val`, and optionally `test` image paths. Use a local starter checkpoint or a permitted pretrained checkpoint:

```powershell
.\.venv\Scripts\yolo.exe detect train model=yolo11n.pt data=path\to\dataset.yaml imgsz=1024 epochs=100
$env:ARCH2STRUCT_YOLO_WEIGHTS = (Resolve-Path runs\detect\train\weights\best.pt).Path
.\.venv\Scripts\python.exe -m streamlit run review_app.py --server.address 127.0.0.1
```

The app loads that local checkpoint for PDF and image pages. OCR runs locally through PaddleOCR. No vision-language model is used to create geometry; it remains outside the geometry pipeline and is not needed for the JSON handoff.

## Calibration and review

Enter pixels per metre measured from a known dimension on each raster view. The origin is the cropped image centre, and the coordinate system is aligned to the page. Crop a combined sheet with `left, top, right, bottom` pixel bounds; rotate the source before upload when a plan is not square to the page. Choose the PDF page number and render DPI. Low YOLO/OCR confidence, incomplete grid labels, and off-grid columns remain visible in the normal review tables. A reviewer must verify sizes and confirm the typical-plan repetition before validation and ETABS export.

The OCR runtime expects English text. Validate OCR readings and decimal conventions against the original sheet; dimensions, grid labels and level annotations are never silently trusted as final structural data.
