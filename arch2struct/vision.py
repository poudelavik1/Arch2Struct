"""Optional raster/PDF recognition that feeds the existing geometry readers.

Model weights and heavy computer-vision libraries are intentionally external: no
weights are downloaded, and physical dimensions always come from user calibration.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path

from .dxf import Bubble, Drawing, Line, Outline, Text


SUPPORTED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}
SUPPORTED_SUFFIXES = SUPPORTED_IMAGE_SUFFIXES | {".pdf"}
CLASS_ALIASES = {
    "column": "column", "columns": "column", "col": "column",
    "grid_bubble": "grid_bubble", "grid bubble": "grid_bubble", "bubble": "grid_bubble",
    "level_mark": "level_mark", "level mark": "level_mark", "level": "level_mark",
}


def render_page(source, *, page=1, dpi=180):
    """Load an image or render a one-based PDF page to an RGB Pillow image."""
    path = Path(source)
    suffix = path.suffix.casefold()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError(f"Unsupported raster input {suffix!r}. Use PDF, PNG, JPEG, TIFF or BMP.")
    if page < 1:
        raise ValueError("PDF page numbers start at 1.")
    if not math.isfinite(dpi) or not 36 <= dpi <= 600:
        raise ValueError("Rendering DPI must be between 36 and 600.")
    try:
        from PIL import Image
    except ImportError as error:
        raise ValueError("Install Pillow to read raster drawings.") from error
    if suffix == ".pdf":
        try:
            import fitz
        except ImportError as error:
            raise ValueError("Install the vision dependencies to render PDF sheets (PyMuPDF).") from error
        with fitz.open(path) as document:
            if page > document.page_count:
                raise ValueError(f"PDF has {document.page_count} page(s), not page {page}.")
            pixmap = document.load_page(page - 1).get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72), alpha=False)
            return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    with Image.open(path) as image:
        return image.convert("RGB")


def _ocr(image, *, enabled=True):
    if not enabled:
        return [], ("OCR disabled. Add labels manually during review.",)
    try:
        from paddleocr import PaddleOCR
    except ImportError as error:
        raise ValueError("PaddleOCR is not installed. Install requirements-vision.txt or turn OCR off.") from error
    # PaddleOCR is cached between Streamlit reruns when invoked through its resource cache.
    engine = _ocr.engine()
    if hasattr(engine, "predict"):
        result = engine.predict(input=image)
        rows = []
        for page_result in result or []:
            texts = getattr(page_result, "rec_texts", None)
            scores = getattr(page_result, "rec_scores", None)
            boxes = getattr(page_result, "rec_polys", None)
            if boxes is None:
                boxes = getattr(page_result, "dt_polys", None)
            if texts is not None:
                for index, value in enumerate(texts):
                    if boxes is not None and index < len(boxes):
                        rows.append((str(value), boxes[index], float(scores[index]) if scores is not None else 0.5))
        return rows, ()
    result = engine.ocr(image, cls=True)
    rows = []
    for page_result in result or []:
        for detection in page_result or []:
            box, (value, score) = detection
            rows.append((str(value), box, float(score)))
    return rows, ()


@lru_cache(maxsize=2)
def _ocr_engine():
    # Kept separate so callers can cache the costly local model.
    from paddleocr import PaddleOCR

    try:
        return PaddleOCR(use_angle_cls=True, lang="en", show_log=False)
    except (TypeError, ValueError):
        return PaddleOCR(lang="en")


_ocr.engine = _ocr_engine


@lru_cache(maxsize=2)
def _yolo_engine(weights):
    from ultralytics import YOLO

    return YOLO(weights)


def _box_bounds(box):
    points = [(float(point[0]), float(point[1])) for point in box]
    return min(x for x, _ in points), min(y for _, y in points), max(x for x, _ in points), max(y for _, y in points)


def _detect(image, weights, confidence):
    if not weights:
        raise ValueError("Set ARCH2STRUCT_YOLO_WEIGHTS to a trained local model file before raster detection.")
    path = Path(weights).expanduser()
    if not path.is_file():
        raise ValueError(f"YOLO weights file does not exist: {path}")
    try:
        from ultralytics import YOLO
    except ImportError as error:
        raise ValueError("Ultralytics is not installed. Install requirements-vision.txt to use YOLO.") from error
    model = _yolo_engine(str(path))
    prediction = model.predict(source=image, conf=confidence, verbose=False)[0]
    names = prediction.names
    items = []
    if prediction.boxes is None:
        return items, ("YOLO returned no object detections.",)
    for box in prediction.boxes:
        class_id = int(box.cls[0].item())
        raw_name = names[class_id] if isinstance(names, dict) else names[class_id]
        label = CLASS_ALIASES.get(str(raw_name).strip().casefold())
        if label:
            x1, y1, x2, y2 = (float(item) for item in box.xyxy[0].tolist())
            score = float(box.conf[0].item())
            items.append((label, (x1, y1, x2, y2), score))
    categories = {item[0] for item in items}
    warnings = []
    for category in ("column", "grid_bubble", "level_mark"):
        if category not in categories:
            warnings.append(f"YOLO found no {category.replace('_', ' ')} objects. Check weights and class labels.")
    return items, tuple(warnings)


def read_raster(source, *, pixels_per_metre, page=1, dpi=180, weights=None, confidence=0.25,
                use_ocr=True, view="plan", minimum_line_m=2.0, crop=None, image_cache=None):
    """Recognize a raster plan/elevation and convert its coordinates to metres.

    Pixel origin is the page centre; model Y points up on a plan and elevation.
    OCR and detector confidence < 0.45 is surfaced as a drawing warning.
    """
    if not math.isfinite(pixels_per_metre) or pixels_per_metre <= 0:
        raise ValueError("Enter a positive image calibration in pixels per metre.")
    if not math.isfinite(confidence) or not 0 < confidence <= 1:
        raise ValueError("YOLO confidence must be greater than zero and no more than one.")
    if view not in {"plan", "elevation"}:
        raise ValueError("Raster view must be plan or elevation.")
    image = image_cache(source, page, dpi) if image_cache else render_page(source, page=page, dpi=dpi)
    if crop is not None:
        left, top, right, bottom = crop
        if not all(math.isfinite(value) for value in crop) or left < 0 or top < 0 or right <= left or bottom <= top:
            raise ValueError("Raster crop needs positive pixel bounds: left, top, right, bottom.")
        if right > image.width or bottom > image.height:
            raise ValueError(f"Raster crop extends beyond the page image ({image.width} × {image.height} px).")
        image = image.crop(tuple(round(value) for value in crop))
    width, height = image.size
    if width * height > 45_000_000:
        raise ValueError("Rendered sheet is over 45 megapixels. Lower the PDF render DPI and retry.")
    x_origin, y_origin = width / 2, height / 2

    def point(px, py):
        return (px - x_origin) / pixels_per_metre, (y_origin - py) / pixels_per_metre

    image_rgb = image
    try:
        import numpy as np

        pixels = np.asarray(image_rgb)
    except ImportError as error:
        raise ValueError("Install the vision dependencies (NumPy) to process raster drawings.") from error

    detections, detector_warnings = _detect(image_rgb, weights, confidence)
    recognized, ocr_warnings = _ocr(pixels, enabled=use_ocr)
    lines, outlines, texts, bubbles, warnings = [], [], [], [], [*detector_warnings, *ocr_warnings]
    grid_layer = "GRID"
    column_layer = "COLUMN"
    level_layer = "LEVEL"
    for kind, bounds, score in detections:
        x1, y1, x2, y2 = bounds
        corners = (point(x1, y1), point(x2, y1), point(x2, y2), point(x1, y2))
        if kind == "column":
            outlines.append(Outline(corners, column_layer))
        elif kind == "grid_bubble":
            center = point((x1 + x2) / 2, (y1 + y2) / 2)
            radius = max(x2 - x1, y2 - y1) / (2 * pixels_per_metre)
            bubbles.append(Bubble(center, radius, grid_layer))
        if score < 0.45:
            warnings.append(f"Low-confidence {kind.replace('_', ' ')} detection ({score:.2f}).")

    try:
        import cv2
    except ImportError as error:
        raise ValueError("OpenCV is not installed. Install requirements-vision.txt to detect drawing lines.") from error
    gray = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(gray, 50, 150, apertureSize=3)
    min_pixels = max(25, round(minimum_line_m * pixels_per_metre))
    segments = cv2.HoughLinesP(edges, 1, math.pi / 720, threshold=max(20, min_pixels // 4),
                               minLineLength=min_pixels, maxLineGap=max(5, round(0.02 * pixels_per_metre)))
    if segments is not None:
        for raw in segments[:, 0, :]:
            x1, y1, x2, y2 = (int(value) for value in raw)
            length = math.hypot(x2 - x1, y2 - y1) / pixels_per_metre
            if length >= minimum_line_m:
                endpoints = (point(x1, y1), point(x2, y2))
                bubble_near_end = any(
                    math.dist(endpoint, bubble.point) <= bubble.radius * 2 + 0.15
                    for endpoint in endpoints for bubble in bubbles
                )
                # Long principal axes are grids; short parallel member edges feed
                # the existing geometric beam-pair detector.
                layer = grid_layer if bubble_near_end or length >= 0.65 * max(width, height) / pixels_per_metre else "BEAM"
                lines.append(Line(*endpoints, layer))
    if not lines:
        warnings.append("No long straight grid candidates found. Check the crop, resolution and scale.")

    # OCR coordinates are quads in Paddle's standard response format.
    for value, box, score in recognized:
        try:
            left, top, right, bottom = _box_bounds(box)
        except (TypeError, ValueError, IndexError):
            continue
        anchor = point((left + right) / 2, (top + bottom) / 2)
        nearby_level = any(kind == "level_mark" and not (
            x2 < left - 80 or x1 > right + 80 or y2 < top - 35 or y1 > bottom + 35
        ) for kind, (x1, y1, x2, y2), _ in detections)
        layer = level_layer if view == "elevation" and nearby_level else grid_layer
        texts.append(Text(value.strip(), anchor, layer))
        if score < 0.45:
            warnings.append(f"Low-confidence OCR text {value!r} ({score:.2f}).")
    dimension_text = [
        item.value.replace("\n", " ").strip() for item in texts
        if re.search(r"\d\s*(?:mm|cm|m|ft|in|['\"]|[×x])|\d+[.,]\d+", item.value, re.IGNORECASE)
    ]
    if dimension_text:
        sample = "; ".join(dict.fromkeys(dimension_text))
        warnings.append(f"OCR dimension candidates for confirmation: {sample[:600]}")
    if view == "elevation" and not any(layer == level_layer for _, _, _ in detections):
        # Numeric level notes remain available to the text reader even when no mark box was found.
        texts = [Text(item.value, item.point, level_layer if item.layer == grid_layer else item.layer) for item in texts]

    # On elevations the detected horizontal datums are the vertical grid projections;
    # the plan reader still expects image verticals as X grid axes.
    unit_note = f"Raster calibration ({pixels_per_metre:g} px/m), page {page}"
    warnings.append("Raster geometry is approximate. Confirm every detection and dimension in review.")
    return Drawing(tuple(lines), tuple(outlines), tuple(texts), tuple(bubbles), unit_note, tuple(dict.fromkeys(warnings)))

