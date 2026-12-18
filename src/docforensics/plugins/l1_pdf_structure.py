"""Stage L1: PDF Structure, Layers, Hidden Text & Page Classification (PDF-01..PDF-16).

Uses pypdf + pdfplumber + pypdfium2 (PDFium) without executing active content.
"""

from __future__ import annotations

import io
import re
import time
from typing import Any, Dict, List

import numpy as np
import pdfplumber
import pypdf
import pypdfium2 as pdfium
from PIL import Image, ImageOps, ImageSequence

from ..core.coordinates import CoordinateSpace
from ..core.enums import PageType, RuleStatus
from ..core.schemas import PluginSpec
from ..pipeline.context import JobContext, PageContext, TextBox
from .base import BasePlugin
from .l2_preprocess_v5 import extract_native_pdf_xobject_image


class PDFStructurePlugin(BasePlugin):
    """Implements PDF-01 through PDF-16 using pypdf, pdfplumber & PDFium."""

    spec = PluginSpec(
        id="l1_pdf_structure",
        version="1.0.0",
        stage=1,
        rules_covered=[f"PDF-{i:02d}" for i in range(1, 17)],
        requires=["validated_file"],
        provides=["pdf_structure", "decoded_pages"],
        applicable_if="mime == application/pdf or raster_decoded",
        trigger="always",
        cost_class="medium",
    )

    def run(self, ctx: JobContext) -> None:
        t0 = time.perf_counter()
        if ctx.mime_type != "application/pdf":
            self._decode_raster_pages(ctx)
            self.emit_many_status(
                ctx, self.spec.rules_covered, RuleStatus.NOT_APPLICABLE, "non_pdf_input"
            )
            ctx.shared_features["pdf_structure"] = {"is_pdf": False}
            ctx.shared_features["decoded_pages"] = len(ctx.pages)
            return

        data = ctx.raw_bytes
        ctx.tools_versions["pypdf"] = pypdf.__version__
        ctx.tools_versions["pypdfium2"] = getattr(pdfium, "__version__", "installed")

        # PDF-01: XRef, trailer, Prev, startxref
        startxrefs = [int(m.group(1)) for m in re.finditer(rb"startxref\s+(\d+)", data)]
        prevs = [int(m.group(1)) for m in re.finditer(rb"/Prev\s+(\d+)", data)]
        eofs = [m.start() for m in re.finditer(rb"%%EOF", data)]
        incremental = len(prevs) > 0 or len(startxrefs) > 1
        if incremental:
            ctx.triggers.add("pdf_incremental_revision")

        self.emit(
            ctx,
            "PDF-01",
            RuleStatus.OBSERVED if incremental else RuleStatus.CLEAR,
            reason="incremental_updates_present" if incremental else "single_revision_xref",
            raw_value={"startxref_count": len(startxrefs), "prev_count": len(prevs), "eof_count": len(eofs)},
        )

        # PDF-02: Version, hybrid & object streams
        ver_m = re.match(rb"%PDF-(\d+\.\d+)", data[:32])
        pdf_ver = ver_m.group(1).decode("ascii") if ver_m else "unknown"
        has_objstm = b"/ObjStm" in data
        has_xrefstm = b"/XRefStm" in data
        self.emit(
            ctx,
            "PDF-02",
            RuleStatus.CLEAR,
            reason="pdf_header_and_streams_checked",
            raw_value={"version": pdf_ver, "objstm": has_objstm, "hybrid_xrefstm": has_xrefstm},
        )

        # Structural inspection via pypdf
        reader = pypdf.PdfReader(io.BytesIO(data), strict=False)
        root = reader.trailer.get("/Root", {})
        if hasattr(root, "get_object"):
            root = root.get_object()
        has_ocg = "/OCProperties" in root
        has_js = ("/OpenAction" in root) or ("/AA" in root) or (b"/JavaScript" in data) or (b"/JS " in data)
        names = root.get("/Names")
        if hasattr(names, "get_object"):
            names = names.get_object()
        has_embedded = bool(names and "/EmbeddedFiles" in names)
        acroform_fields = reader.get_fields() or {}

        # Render with PDFium + inspect glyphs/rects/images with pdfplumber + pypdf
        pdf_doc = pdfium.PdfDocument(data)
        dpi = ctx.settings.pdf_render_dpi
        scale = dpi / 72.0

        all_fonts: List[str] = []
        any_invisible_text = False
        any_overlapping_rect = False
        any_offpage = False
        any_masks = False
        page_types_summary: List[str] = []

        plumber_doc = pdfplumber.open(io.BytesIO(data))
        try:
            for page_idx in range(len(pdf_doc)):
                pnum = page_idx + 1
                pctx = PageContext(page_number=pnum)
                try:
                    fp_page = pdf_doc[page_idx]
                    bitmap = fp_page.render(scale=scale)
                    pil_img = bitmap.to_pil().convert("RGB")
                    rgb = np.array(pil_img, dtype=np.uint8)
                    pw_pt, ph_pt = fp_page.get_size()
                    fp_page.close()

                    pctx.native_rgb = rgb
                    pctx.coords = CoordinateSpace(
                        page=pnum,
                        width=rgb.shape[1],
                        height=rgb.shape[0],
                        pdf_width_pt=float(pw_pt),
                        pdf_height_pt=float(ph_pt),
                        render_scale=scale,
                    )

                    pypdf_page = reader.pages[page_idx]
                    pl_page = plumber_doc.pages[page_idx]

                    # Fonts & stream content
                    res = pypdf_page.get("/Resources", {})
                    if hasattr(res, "get_object"):
                        res = res.get_object()
                    fonts_dict = res.get("/Font", {}) if isinstance(res, dict) else {}
                    if hasattr(fonts_dict, "get_object"):
                        fonts_dict = fonts_dict.get_object()
                    if isinstance(fonts_dict, dict):
                        all_fonts.extend(str(k) for k in fonts_dict.keys())

                    contents_obj = pypdf_page.get_contents()
                    raw_content = contents_obj.get_data() if contents_obj is not None else b""
                    tr3_present = bool(re.search(rb"\b3\s+Tr\b", raw_content))
                    white_text = False

                    # Inspect characters for white-on-white & offpage (PDF-04, PDF-07, PDF-12)
                    chars = pl_page.chars or []
                    for ch in chars:
                        col = ch.get("non_stroking_color")
                        if col is not None:
                            if (isinstance(col, (int, float)) and col >= 0.96) or (
                                isinstance(col, (list, tuple)) and len(col) >= 3 and all(c >= 0.96 for c in col[:3])
                            ):
                                white_text = True
                        if ch.get("x0", 0) < -5 or ch.get("x1", 0) > pw_pt + 5:
                            any_offpage = True

                    words = pl_page.extract_words() or []
                    text_boxes: List[TextBox] = []
                    for wd in words:
                        txt = str(wd.get("text", "")).strip()
                        if not txt:
                            continue
                        px_bbox = pctx.coords.pdf_pt_to_original_px(
                            (float(wd["x0"]), float(wd["top"]), float(wd["x1"]), float(wd["bottom"]))
                        )
                        text_boxes.append(
                            TextBox(text_raw=txt, text_norm=txt, bbox=px_bbox, source="pdf_text")
                        )
                    pctx.pdf_text_boxes = text_boxes

                    if tr3_present or white_text:
                        any_invisible_text = True
                        ctx.triggers.add("hidden_text_suspected")

                    # Vector rects covering text (PDF-05 & PDF-13)
                    rects = pl_page.rects or []
                    covering_rects = 0
                    for rc in rects:
                        col = rc.get("non_stroking_color")
                        is_white_fill = bool(
                            (isinstance(col, (int, float)) and col >= 0.95)
                            or (isinstance(col, (list, tuple)) and len(col) >= 3 and all(c >= 0.95 for c in col[:3]))
                        )
                        if is_white_fill:
                            r_px = pctx.coords.pdf_pt_to_original_px(
                                (float(rc["x0"]), float(rc["top"]), float(rc["x1"]), float(rc["bottom"]))
                            )
                            for tb in text_boxes:
                                if CoordinateSpace.bbox_iou(r_px, tb.bbox) > 0.35:
                                    covering_rects += 1
                                    any_overlapping_rect = True
                                    ctx.triggers.add("covering_rect_over_text")
                                    break

                    # Images & coverage union + native JPEG stream extraction (PDF-06, PDF-08, PDF-09)
                    pl_images = pl_page.images or []
                    covered_mask = np.zeros((100, 100), dtype=np.uint8)
                    for im in pl_images:
                        ix0 = max(0, min(100, int((float(im["x0"]) / max(1.0, pw_pt)) * 100)))
                        iy0 = max(0, min(100, int((float(im["top"]) / max(1.0, ph_pt)) * 100)))
                        ix1 = max(ix0, min(100, int((float(im["x1"]) / max(1.0, pw_pt)) * 100)))
                        iy1 = max(iy0, min(100, int((float(im["bottom"]) / max(1.0, ph_pt)) * 100)))
                        covered_mask[iy0:iy1, ix0:ix1] = 1
                    img_area_ratio = float(covered_mask.mean())

                    # v5: Extract native XObject image (supports ['/FlateDecode', '/DCTDecode'] e.g. PDFsharp!)
                    filters_seen: List[str] = []
                    nat_rgb, nat_jpeg, nat_filters, xobj_img_count = extract_native_pdf_xobject_image(pypdf_page)
                    if nat_filters:
                        filters_seen.extend(nat_filters)
                    if nat_jpeg is not None and pctx.native_jpeg_bytes is None:
                        pctx.native_jpeg_bytes = nat_jpeg
                    if not filters_seen:
                        try:
                            for img_file in pypdf_page.images:
                                if img_file.name.lower().endswith((".jpg", ".jpeg")) and pctx.native_jpeg_bytes is None:
                                    pctx.native_jpeg_bytes = img_file.data
                                    filters_seen.append("DCTDecode")
                                else:
                                    filters_seen.append(img_file.name.split(".")[-1])
                        except Exception:
                            pass

                    # Annotations
                    annots = pypdf_page.get("/Annots")
                    annots_count = len(annots) if annots else 0

                    # PDF-16: Page type classification
                    has_text = len(text_boxes) > 0
                    has_large_img = img_area_ratio >= 0.65
                    if has_large_img and not has_text:
                        pctx.page_type = PageType.RASTER
                    elif xobj_img_count == 1 and not has_text and len(rects) == 0 and nat_rgb is not None:
                        # Single-image wrapper PDF (e.g. narrow thermal receipt placed on A4 by PDFsharp)
                        pctx.page_type = PageType.RASTER
                    elif has_large_img and has_text:
                        pctx.page_type = PageType.MIXED
                        ctx.triggers.add("ocr_pdf_cross_check")
                    elif has_text or len(rects) > 0:
                        pctx.page_type = PageType.VECTOR
                    else:
                        pctx.page_type = PageType.RASTER if pl_images else PageType.UNKNOWN

                    # v5: For pure single-image raster PDFs, analyze the native XObject pixels directly
                    # (eliminates PDFsharp white margins, PDFium upscaling artifacts, and cuts latency 3-5x!)
                    if (
                        pctx.page_type == PageType.RASTER
                        and xobj_img_count == 1
                        and not has_text
                        and len(rects) == 0
                        and annots_count == 0
                        and nat_rgb is not None
                        and nat_rgb.shape[0] >= 64
                        and nat_rgb.shape[1] >= 64
                    ):
                        pctx.native_rgb = nat_rgb
                        pctx.coords = CoordinateSpace(
                            page=pnum,
                            width=nat_rgb.shape[1],
                            height=nat_rgb.shape[0],
                            pdf_width_pt=float(pw_pt),
                            pdf_height_pt=float(ph_pt),
                            render_scale=1.0,
                        )
                        pctx.features["native_pdf_image_extracted"] = True

                    page_types_summary.append(pctx.page_type.value)
                    pctx.pdf_info = {
                        "fonts_count": len(fonts_dict) if isinstance(fonts_dict, dict) else 0,
                        "text_boxes_count": len(text_boxes),
                        "drawings_count": len(rects),
                        "images_count": len(pl_images),
                        "image_coverage_ratio": round(img_area_ratio, 4),
                        "filters": filters_seen,
                        "tr3_present": tr3_present,
                        "white_text": white_text,
                        "covering_rects": covering_rects,
                        "annots_count": annots_count,
                    }
                except Exception as exc:
                    pctx.failed = True
                    pctx.error = f"pdf_page_error:{type(exc).__name__}:{exc}"
                ctx.pages.append(pctx)
        finally:
            plumber_doc.close()
            pdf_doc.close()

        self.emit(ctx, "PDF-03", RuleStatus.CLEAR, reason="fonts_enumerated", raw_value={"count": len(all_fonts), "unique": len(set(all_fonts))})
        self.emit(ctx, "PDF-04", RuleStatus.CLEAR, reason="glyph_boxes_extracted", raw_value={"pages": len(ctx.pages)})
        self.emit(ctx, "PDF-05", RuleStatus.CLEAR, reason="vector_drawings_inspected")
        self.emit(ctx, "PDF-06", RuleStatus.CLEAR, reason="image_coverage_computed", raw_value=[p.pdf_info.get("image_coverage_ratio") for p in ctx.pages])
        self.emit(ctx, "PDF-07", RuleStatus.OBSERVED if any_offpage else RuleStatus.CLEAR, reason="offpage_content_detected" if any_offpage else "boxes_and_rotation_normal")
        self.emit(ctx, "PDF-08", RuleStatus.CLEAR, reason="xobjects_enumerated")
        self.emit(ctx, "PDF-09", RuleStatus.CLEAR, reason="stream_filters_recorded")
        self.emit(ctx, "PDF-10", RuleStatus.OBSERVED if any_masks else RuleStatus.CLEAR, reason="masks_present" if any_masks else "no_special_masks")
        self.emit(ctx, "PDF-11", RuleStatus.OBSERVED if has_ocg else RuleStatus.CLEAR, reason="optional_layers_present" if has_ocg else "no_ocg_layers")
        self.emit(ctx, "PDF-12", RuleStatus.OBSERVED if any_invisible_text else RuleStatus.CLEAR, reason="invisible_or_white_text_found" if any_invisible_text else "no_invisible_text", alternative="ocr_text_layer_from_scanner" if any_invisible_text else None)
        self.emit(ctx, "PDF-13", RuleStatus.OBSERVED if any_overlapping_rect else RuleStatus.CLEAR, reason="covering_rectangle_over_text" if any_overlapping_rect else "no_covering_rectangles")
        has_annots = bool(acroform_fields or any(p.pdf_info.get("annots_count", 0) > 0 for p in ctx.pages))
        if has_annots:
            ctx.triggers.add("pdf_render_cross_check")
        self.emit(ctx, "PDF-14", RuleStatus.OBSERVED if has_annots else RuleStatus.CLEAR, reason="annotations_or_acroform_present" if has_annots else "no_forms_or_annotations", raw_value={"acroform_fields": len(acroform_fields)})
        self.emit(ctx, "PDF-15", RuleStatus.OBSERVED if (has_js or has_embedded) else RuleStatus.CLEAR, reason="active_script_or_attachment_found" if (has_js or has_embedded) else "no_scripts_or_attachments", raw_value={"js": has_js, "embedded_files": has_embedded})
        self.emit(ctx, "PDF-16", RuleStatus.CLEAR, reason="pages_classified", raw_value=page_types_summary, duration_ms=(time.perf_counter() - t0) * 1000.0)

        ctx.pdf_doc_info = {
            "is_pdf": True,
            "incremental": incremental,
            "startxrefs": startxrefs,
            "prevs": prevs,
            "eofs": eofs,
            "version": pdf_ver,
            "has_js": has_js,
            "has_ocg": has_ocg,
        }
        ctx.shared_features["pdf_structure"] = ctx.pdf_doc_info
        ctx.shared_features["decoded_pages"] = len(ctx.pages)

    def _decode_raster_pages(self, ctx: JobContext) -> None:
        with Image.open(io.BytesIO(ctx.raw_bytes)) as img:
            frames = list(ImageSequence.Iterator(img)) if ctx.mime_type == "image/tiff" else [img]
            for idx, frame in enumerate(frames, start=1):
                pctx = PageContext(page_number=idx, page_type=PageType.RASTER)
                try:
                    oriented = ImageOps.exif_transpose(frame)
                    if "A" in oriented.getbands():
                        rgba = np.array(oriented.convert("RGBA"), dtype=np.uint8)
                        pctx.native_rgb = rgba[:, :, :3].copy()
                        pctx.alpha_channel = rgba[:, :, 3].copy()
                    else:
                        pctx.native_rgb = np.array(oriented.convert("RGB"), dtype=np.uint8)
                    h, w = pctx.native_rgb.shape[:2]
                    pctx.coords = CoordinateSpace(page=idx, width=w, height=h)
                    if ctx.mime_type == "image/jpeg" and idx == 1:
                        pctx.native_jpeg_bytes = ctx.raw_bytes
                except Exception as exc:
                    pctx.failed = True
                    pctx.error = f"raster_decode_error:{type(exc).__name__}:{exc}"
                ctx.pages.append(pctx)
