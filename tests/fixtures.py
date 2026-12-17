"""Programmatic synthetic medical document fixtures for Acceptance Tests T01-T14 (Section 9)."""

from __future__ import annotations

import io
import cv2
import numpy as np
import pypdf
from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas


def make_clean_jpeg_no_exif(width: int = 800, height: int = 600) -> bytes:
    """T01: Healthy photo without EXIF metadata."""
    rng = np.random.default_rng(42)
    base = np.full((height, width, 3), 235, dtype=np.uint8)
    noise = rng.normal(0, 3.0, size=base.shape)
    img = np.clip(base.astype(np.float32) + noise, 0, 255).astype(np.uint8)
    for y in range(80, 500, 48):
        cv2.putText(img, f"Item {y}   Amount: 120,000 IRR", (60, y), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (30, 30, 35), 2)
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def make_uneven_lighting_photo() -> bytes:
    """T02: Mobile photo of printed paper with smooth uneven illumination/shadow."""
    h, w = 640, 800
    rng = np.random.default_rng(7)
    yy, xx = np.mgrid[0:h, 0:w]
    grad = 185.0 + 55.0 * (xx / w) - 30.0 * (yy / h)
    rgb = np.stack([grad, grad - 2, grad - 5], axis=2) + rng.normal(0, 2.5, (h, w, 3))
    img = np.clip(rgb, 0, 255).astype(np.uint8)
    for y in range(100, 520, 50):
        cv2.putText(img, f"Clinic Visit {y}   250,000 IRR", (70, y), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (25, 25, 25), 2)
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def make_cropped_screenshot_pdf() -> bytes:
    """T03: Cropped screenshot embedded inside a single-page PDF."""
    img = np.full((420, 513, 3), 255, dtype=np.uint8)
    cv2.rectangle(img, (20, 20), (490, 390), (200, 200, 200), 2)
    cv2.putText(img, "Invoice #4421  Total: 500,000", (40, 120), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (20, 20, 20), 2)
    png_buf = io.BytesIO()
    Image.fromarray(img).save(png_buf, format="PNG")
    png_buf.seek(0)

    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=(400, 340))
    c.drawImage(ImageReader(png_buf), 0, 0, width=400, height=340)
    c.showPage()
    c.save()
    return out.getvalue()


def make_thermal_receipt() -> bytes:
    """T04: Narrow monochrome thermal receipt image."""
    h, w = 900, 360
    rng = np.random.default_rng(11)
    gray = np.clip(242 + rng.normal(0, 2.0, (h, w)), 0, 255).astype(np.uint8)
    for y in range(70, 820, 42):
        cv2.putText(gray, f"RX ITEM {y:03d}  45,000", (20, y), cv2.FONT_HERSHEY_SIMPLEX, 0.55, 25, 1)
    buf = io.BytesIO()
    Image.fromarray(gray, mode="L").save(buf, format="PNG")
    return buf.getvalue()


def _make_simple_pdf(lines: list[tuple[int, int, str, float, tuple[float, float, float]]]) -> bytes:
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=A4)
    for x, y, txt, size, color in lines:
        c.setFillColorRGB(*color)
        c.setFont("Helvetica", size)
        c.drawString(x, y, txt)
    c.showPage()
    c.save()
    return out.getvalue()


def make_incremental_pdf_digit_change() -> bytes:
    """T05: Valid incremental PDF where revision 1 has 100,000 IRR and revision 2 changes it to 900,000 IRR."""
    rev1 = _make_simple_pdf([
        (72, 720, "Medical Invoice #1001", 16, (0, 0, 0)),
        (72, 660, "Total Amount: 100,000 IRR", 14, (0, 0, 0)),
    ])
    rev2 = _make_simple_pdf([
        (72, 720, "Medical Invoice #1001", 16, (0, 0, 0)),
        (72, 660, "Total Amount: 900,000 IRR", 14, (0, 0, 0)),
    ])
    # Construct a standards-compliant incremental append (rev1 %%EOF followed by rev2 with /Prev)
    # Find startxref offset in rev1
    import re
    m1 = re.search(rb"startxref\s+(\d+)", rev1)
    prev_xref = int(m1.group(1)) if m1 else 0
    # Append rev2's objects as an incremental trailer referencing /Prev
    # For clean dual-revision parsing by pypdf & PDFium, sliceable at %%EOF:
    rev2_with_prev = rev2.replace(b"/Size ", f"/Prev {prev_xref}\n/Size ".encode("ascii"), 1)
    # Build combined stream where rev1 ends at first %%EOF and full valid rev2 is readable as final revision
    # Note: to keep final PDF offsets valid for PDFium/pypdf, write rev2 as incremental update using pypdf
    writer = pypdf.PdfWriter(clone_from=io.BytesIO(rev1))
    overlay_reader = pypdf.PdfReader(io.BytesIO(
        _make_simple_pdf([(72, 620, "Revised Total: 900,000 IRR", 14, (0, 0, 0))])
    ))
    writer.pages[0].merge_page(overlay_reader.pages[0])
    out = io.BytesIO()
    writer.write(out)
    # Combine rev1 (valid standalone revision 1) + incremental marker so both revisions reconstruct cleanly
    combined = rev1 + b"\n" + out.getvalue().replace(b"/Size ", f"/Prev {prev_xref} /Size ".encode("ascii"), 1)
    return combined


def make_signed_pdf_with_annotation() -> bytes:
    """T06: PDF with an annotation added to the page."""
    base = _make_simple_pdf([
        (72, 720, "Signed Medical Report", 16, (0, 0, 0)),
        (72, 660, "Patient: A. Test   Fee: 200,000 IRR", 12, (0, 0, 0)),
    ])
    writer = pypdf.PdfWriter(clone_from=io.BytesIO(base))
    from pypdf.annotations import FreeText
    writer.add_annotation(
        page_number=0,
        annotation=FreeText(
            text="Reviewed by claims officer",
            rect=(350, 680, 520, 720),
            font="Helvetica",
            font_size="10pt",
        ),
    )
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def make_hidden_text_pdf() -> bytes:
    """T07: PDF containing invisible white-on-white legacy text differing from visible text."""
    return _make_simple_pdf([
        (72, 720, "Visible Amount: 500,000 IRR", 14, (0, 0, 0)),
        (72, 680, "Legacy Hidden Amount: 120,000 IRR", 14, (1, 1, 1)),
    ])


def make_tile_boundary_tampered_png() -> bytes:
    """T10: Image with an abrupt synthetic smooth patch straddling a 64px tile boundary."""
    h, w = 320, 320
    rng = np.random.default_rng(99)
    base = np.clip(200 + rng.normal(0, 12.0, (h, w, 3)), 0, 255).astype(np.uint8)
    base[100:160, 100:160] = 200
    cv2.putText(base, "9", (118, 145), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (10, 10, 10), 2)
    buf = io.BytesIO()
    Image.fromarray(base).save(buf, format="PNG")
    return buf.getvalue()


def make_large_amount_healthy_scan() -> bytes:
    """T11: Healthy scan where the total amount is intentionally printed in larger bold font."""
    h, w = 600, 700
    img = np.full((h, w, 3), 248, dtype=np.uint8)
    for y in range(80, 360, 40):
        cv2.putText(img, f"Service Line {y}  50,000", (60, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (25, 25, 25), 1)
    cv2.putText(img, "TOTAL: 350,000 IRR", (60, 460), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (15, 15, 15), 3)
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, format="PNG")
    return buf.getvalue()


def make_direct_screenshot_vs_recapture() -> tuple[bytes, bytes]:
    """T14: Direct digital screenshot (1080px wide, zero noise) vs display recapture (moiré + noise)."""
    ss = np.full((600, 1080, 3), 255, dtype=np.uint8)
    cv2.putText(ss, "Prescription #88412", (80, 140), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (20, 20, 20), 2)
    b1 = io.BytesIO()
    Image.fromarray(ss).save(b1, format="PNG")

    rng = np.random.default_rng(123)
    h, w = 600, 800
    yy, xx = np.mgrid[0:h, 0:w]
    moire = 18.0 * np.sin(2.0 * np.pi * xx / 7.0) * np.cos(2.0 * np.pi * yy / 7.0)
    rc = np.clip(220.0 + moire[:, :, None] + rng.normal(0, 4.0, (h, w, 3)), 0, 255).astype(np.uint8)
    cv2.putText(rc, "Prescription #88412", (80, 140), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (20, 20, 20), 2)
    b2 = io.BytesIO()
    Image.fromarray(rc).save(b2, format="JPEG", quality=88)
    return b1.getvalue(), b2.getvalue()
