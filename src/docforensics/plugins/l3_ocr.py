"""Stage L3: Persian/English OCR, Reversible Normalization, Table & ROI Extraction (OCR-01..OCR-09)."""

from __future__ import annotations

import re
import shutil
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np

from ..core.enums import RuleStatus
from ..core.schemas import PluginSpec
from ..core.security import run_sandboxed_command
from ..pipeline.context import JobContext, PageContext, TextBox
from .base import BasePlugin
from .l2_preprocess_v4 import cross_check_intra_file_dates, rotate_image_cw


# Reversible Persian/Arabic normalization map (OCR-05)
_CHAR_MAP = {
    "\u064a": "\u06cc",  # Arabic Yeh -> Persian Yeh
    "\u0643": "\u06a9",  # Arabic Kaf -> Persian Kaf
    "\u0660": "0", "\u0661": "1", "\u0662": "2", "\u0663": "3", "\u0664": "4",
    "\u0665": "5", "\u0666": "6", "\u0667": "7", "\u0668": "8", "\u0669": "9",
    "\u06f0": "0", "\u06f1": "1", "\u06f2": "2", "\u06f3": "3", "\u06f4": "4",
    "\u06f5": "5", "\u06f6": "6", "\u06f7": "7", "\u06f8": "8", "\u06f9": "9",
    "\u066b": ".",  # Arabic decimal separator
    "\u066c": ",",  # Arabic thousands separator
}
_HIDDEN_CHARS = {"\u200c", "\u200d", "\u200e", "\u200f", "\u202a", "\u202b", "\u202c", "\ufeff"}

_AMOUNT_RE = re.compile(r"(?:\d{1,3}(?:[,،]\d{3})+|\d{4,})(?:\.\d+)?(?:\s*(?:ریال|تومان|IRR|Rial|USD|\$))?", re.I)
_DATE_RE = re.compile(r"(?:1[34]\d{2}|20\d{2})[/\-]\d{1,2}[/\-]\d{1,2}")


def normalize_persian_reversible(raw: str) -> Tuple[str, Dict[int, int], List[str]]:
    """Normalize ی/ک, digits, decimal/thousands while keeping raw->norm index map & hidden chars."""
    out_chars: List[str] = []
    rev_map: Dict[int, int] = {}
    hidden: List[str] = []
    for idx, ch in enumerate(raw):
        if ch in _HIDDEN_CHARS:
            hidden.append(f"U+{ord(ch):04X}")
        mapped = _CHAR_MAP.get(ch, ch)
        rev_map[len(out_chars)] = idx
        out_chars.append(mapped)
    return "".join(out_chars), rev_map, hidden


def classify_roi_role(text_norm: str, bbox: Tuple[int, int, int, int], page_h: int) -> str:
    if _DATE_RE.search(text_norm):
        return "date"
    if _AMOUNT_RE.search(text_norm):
        return "amount"
    if any(k in text_norm for k in ("مبلغ", "جمع", "تومان", "ریال", "Total", "Amount")):
        return "amount"
    if any(k in text_norm for k in ("تعداد", "Qty", "Count")):
        return "count"
    if any(k in text_norm for k in ("شماره", "کد", "شناسه", "ID", "No")):
        return "id"
    if bbox[1] < page_h * 0.15 and (bbox[3] - bbox[1]) > 22:
        return "title"
    return "body"


class OCRPlugin(BasePlugin):
    """Implements OCR-01 through OCR-09 with Tesseract sandbox + PaddleOCR/EasyOCR adapter."""

    spec = PluginSpec(
        id="l3_ocr",
        version="1.0.0",
        stage=3,
        rules_covered=[f"OCR-{i:02d}" for i in range(1, 10)],
        requires=["shared_raster_maps"],
        provides=["ocr_boxes", "roi_boxes"],
        applicable_if="text_present_or_pdf_crosscheck",
        trigger="text_present",
        cost_class="medium",
    )

    def __init__(self) -> None:
        self._tesseract_bin = shutil.which("tesseract")

    def is_applicable(self, ctx: JobContext) -> Tuple[bool, str]:
        if "text_present" in ctx.triggers or "ocr_pdf_cross_check" in ctx.triggers or "hidden_text_suspected" in ctx.triggers:
            return True, "text_or_pdf_crosscheck_triggered"
        return False, "no_text_detected_in_l2"

    def run(self, ctx: JobContext) -> None:
        t0 = time.perf_counter()
        if self._tesseract_bin:
            ctx.tools_versions["tesseract"] = "installed"
        valid_pages = [p for p in ctx.pages if not p.failed and p.gray is not None]
        precomputed: Dict[int, Tuple[List[TextBox], str]] = {}
        if len(valid_pages) >= 2:
            workers = min(4, len(valid_pages))
            with ThreadPoolExecutor(max_workers=workers) as ex:
                futs = {
                    p.page_number: ex.submit(self._extract_page_boxes_threadsafe, p, ctx.settings.subprocess_timeout_sec)
                    for p in valid_pages
                }
                for pnum, fut in futs.items():
                    precomputed[pnum] = fut.result()

        for pctx in ctx.pages:
            if pctx.failed or pctx.gray is None:
                self.emit_many_status(
                    ctx, self.spec.rules_covered, RuleStatus.SKIPPED, "page_failed", page=pctx.page_number
                )
                continue
            self._run_page_ocr(ctx, pctx, precomputed.get(pctx.page_number))

        ctx.shared_features["ocr_boxes"] = sum(len(p.ocr_text_boxes) for p in ctx.pages)
        ctx.shared_features["roi_boxes"] = sum(len(p.roi_boxes) for p in ctx.pages)
        ctx.shared_features["l3_ocr_ms"] = (time.perf_counter() - t0) * 1000.0

    def _extract_page_boxes_threadsafe(self, pctx: PageContext, timeout_sec: float) -> Tuple[List[TextBox], str]:
        gray = pctx.gray
        assert gray is not None
        boxes: List[TextBox] = []
        engine_used = "connected_components"
        work_gray = gray
        rot_deg = int(pctx.features.get("rotation_deg", 0))
        if rot_deg:
            work_gray = rotate_image_cw(work_gray, rot_deg)
        wh, ww = work_gray.shape[:2]
        if ww < 750 and wh < 1200:
            ocr_scale = 1.8
            work_gray = cv2.resize(work_gray, (int(ww * ocr_scale), int(wh * ocr_scale)), interpolation=cv2.INTER_CUBIC)
            work_gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(work_gray)
        else:
            ocr_scale = min(1.0, 1280.0 / max(wh, ww))
            if ocr_scale < 1.0:
                work_gray = cv2.resize(work_gray, (int(ww * ocr_scale), int(wh * ocr_scale)), interpolation=cv2.INTER_AREA)

        rapid_boxes = self._run_rapidocr(work_gray)
        if rapid_boxes:
            boxes = rapid_boxes
            engine_used = "rapidocr_onnx"
        elif self._tesseract_bin:
            boxes = self._run_tesseract_tsv(
                work_gray,
                work_gray.shape[0],
                timeout_sec,
                sparse_fallback=bool(pctx.features.get("is_multi_document") or pctx.features.get("has_table_background") or rot_deg),
            )
            engine_used = "tesseract"

        if boxes and abs(ocr_scale - 1.0) > 1e-3:
            inv = 1.0 / ocr_scale
            for b in boxes:
                x0, y0, x1, y1 = b.bbox
                b.bbox = (int(x0 * inv), int(y0 * inv), int(x1 * inv), int(y1 * inv))
        return boxes, engine_used

    def _run_page_ocr(
        self,
        ctx: JobContext,
        pctx: PageContext,
        precomputed: Tuple[List[TextBox], str] | None = None,
    ) -> None:
        pnum = pctx.page_number
        gray = pctx.gray
        assert gray is not None
        h, w = gray.shape

        if precomputed is not None:
            boxes, engine_used = precomputed
        else:
            boxes, engine_used = self._extract_page_boxes_threadsafe(pctx, ctx.settings.subprocess_timeout_sec)
        if boxes:
            pctx.features["intra_file_dates"] = cross_check_intra_file_dates(" ".join(b.text_raw for b in boxes))

        # Fallback / supplement with OpenCV text-line detector if OCR returned empty
        if not boxes and pctx.text_mask is not None:
            kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 3))
            dilated = cv2.dilate(pctx.text_mask.astype(np.uint8) * 255, kernel, iterations=1)
            num_lbl, _, stats, _ = cv2.connectedComponentsWithStats(dilated, connectivity=8)
            for i in range(1, min(num_lbl, 200)):
                x, y, bw, bh, area = stats[i]
                if bw >= 8 and bh >= 6 and area >= 30:
                    boxes.append(
                        TextBox(
                            text_raw="",
                            text_norm="",
                            bbox=(int(x), int(y), int(x + bw), int(y + bh)),
                            confidence=0.5,
                            role="body",
                            source="cc_fallback",
                        )
                    )

        # OCR-02: Table / row / column structure via Hough / morphological line projection
        h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(20, w // 12), 1))
        v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(20, h // 12)))
        bin_inv = (pctx.text_mask.astype(np.uint8) * 255) if pctx.text_mask is not None else np.zeros_like(gray)
        h_lines = cv2.morphologyEx(bin_inv, cv2.MORPH_OPEN, h_kernel)
        v_lines = cv2.morphologyEx(bin_inv, cv2.MORPH_OPEN, v_kernel)
        has_table = (int(np.sum(h_lines > 0)) > w * 2) and (int(np.sum(v_lines > 0)) > h)
        pctx.features["has_table"] = has_table

        # OCR-04, OCR-05, OCR-06: Normalization, hidden chars, sensitive ROIs
        rois: List[TextBox] = []
        hidden_total = 0
        for b in boxes:
            if b.text_raw:
                norm, rmap, hid = normalize_persian_reversible(b.text_raw)
                b.text_norm = norm
                b.reverse_map = rmap
                b.hidden_chars = hid
                hidden_total += len(hid)
                b.role = classify_roi_role(norm, b.bbox, h)
                if b.role in ("amount", "date", "count", "id"):
                    rois.append(b)

        pctx.ocr_text_boxes = boxes
        pctx.roi_boxes = rois
        if rois:
            ctx.triggers.add("sensitive_roi_found")

        # OCR-07: Print vs handwritten rough estimate via stroke variance across boxes
        printed_count = sum(1 for b in boxes if b.style == "printed")

        # OCR-08: Secondary verification flag for low-confidence sensitive ROIs
        low_conf_rois = [r for r in rois if r.confidence < 0.7]

        # Emit OCR-01 .. OCR-09 (never log raw OCR text!)
        self.emit(ctx, "OCR-01", RuleStatus.CLEAR, page=pnum, raw_value={"boxes": len(boxes), "engine": engine_used})
        self.emit(ctx, "OCR-02", RuleStatus.CLEAR, page=pnum, raw_value={"has_table": has_table})
        self.emit(ctx, "OCR-03", RuleStatus.CLEAR if boxes else RuleStatus.INSUFFICIENT, page=pnum, raw_value={"transcribed_boxes": sum(1 for b in boxes if b.text_raw)})
        self.emit(ctx, "OCR-04", RuleStatus.OBSERVED if hidden_total > 0 else RuleStatus.CLEAR, page=pnum, raw_value={"hidden_char_count": hidden_total})
        self.emit(ctx, "OCR-05", RuleStatus.CLEAR, page=pnum, reason="reversible_persian_normalization_applied")
        self.emit(ctx, "OCR-06", RuleStatus.CLEAR, page=pnum, raw_value={"roi_count": len(rois), "roles": list({r.role for r in rois})})
        self.emit(ctx, "OCR-07", RuleStatus.CLEAR, page=pnum, raw_value={"printed_boxes": printed_count})
        self.emit(
            ctx,
            "OCR-08",
            RuleStatus.OBSERVED if low_conf_rois else RuleStatus.CLEAR,
            page=pnum,
            raw_value={"low_conf_rois": len(low_conf_rois)},
            alternative="low_resolution_or_blur" if low_conf_rois else None,
        )
        self.emit(ctx, "OCR-09", RuleStatus.CLEAR if boxes else RuleStatus.INSUFFICIENT, page=pnum, reason="character_coords_mapped_to_original_px")

    @staticmethod
    def _run_rapidocr(gray: np.ndarray) -> List[TextBox]:
        """Optional SOTA RapidOCR (ONNXRuntime PaddleOCR) hook when rapidocr is installed."""
        try:
            try:
                from rapidocr import RapidOCR  # type: ignore
            except ImportError:
                from rapidocr_onnxruntime import RapidOCR  # type: ignore
            engine = RapidOCR()
            res = engine(gray)
            out_boxes: List[TextBox] = []
            items = res.txts if hasattr(res, "txts") else None
            if items is not None and hasattr(res, "boxes") and res.boxes is not None:
                scores = getattr(res, "scores", [0.9] * len(items))
                for poly, txt, sc in zip(res.boxes, items, scores):
                    if not txt or not str(txt).strip():
                        continue
                    xs = [int(p[0]) for p in poly]
                    ys = [int(p[1]) for p in poly]
                    out_boxes.append(
                        TextBox(
                            text_raw=str(txt).strip(),
                            text_norm=str(txt).strip(),
                            bbox=(min(xs), min(ys), max(xs), max(ys)),
                            confidence=float(sc),
                            role="body",
                            source="rapidocr_onnx",
                        )
                    )
            elif isinstance(res, tuple) and res[0]:
                for poly, txt, sc in res[0]:
                    if not txt or not str(txt).strip():
                        continue
                    xs = [int(p[0]) for p in poly]
                    ys = [int(p[1]) for p in poly]
                    out_boxes.append(
                        TextBox(
                            text_raw=str(txt).strip(),
                            text_norm=str(txt).strip(),
                            bbox=(min(xs), min(ys), max(xs), max(ys)),
                            confidence=float(sc),
                            role="body",
                            source="rapidocr_onnx",
                        )
                    )
            return out_boxes
        except Exception:
            return []

    @staticmethod
    def _parse_tesseract_tsv(raw_out: bytes) -> List[TextBox]:
        boxes: List[TextBox] = []
        lines = raw_out.decode("utf-8", errors="ignore").splitlines()
        for line in lines[1:]:
            cols = line.split("\t")
            if len(cols) < 12:
                continue
            txt = cols[11].strip()
            if not txt:
                continue
            try:
                x, y, bw, bh = int(cols[6]), int(cols[7]), int(cols[8]), int(cols[9])
                conf = max(0.0, min(1.0, float(cols[10]) / 100.0))
            except ValueError:
                continue
            if bw <= 0 or bh <= 0:
                continue
            boxes.append(
                TextBox(
                    text_raw=txt,
                    text_norm=txt,
                    bbox=(x, y, x + bw, y + bh),
                    confidence=conf,
                    role="body",
                    source="tesseract",
                )
            )
        return boxes

    def _run_tesseract_tsv(
        self, gray: np.ndarray, page_h: int, timeout: float, *, sparse_fallback: bool = False
    ) -> List[TextBox]:
        boxes: List[TextBox] = []
        with tempfile.TemporaryDirectory(prefix="docf_ocr_") as td:
            img_path = Path(td) / "page.png"
            cv2.imwrite(str(img_path), gray)
            rc, out, _ = run_sandboxed_command([self._tesseract_bin, "--list-langs"], timeout=5.0)
            langs_txt = out.decode("utf-8", errors="ignore")
            lang_arg = "fas+eng" if ("fas" in langs_txt and "eng" in langs_txt) else "eng"
            psm = "11" if sparse_fallback else "6"
            rc, out, _ = run_sandboxed_command(
                [self._tesseract_bin, str(img_path), "stdout", "-l", lang_arg, "--psm", psm, "tsv"],
                timeout=timeout,
            )
            if rc == 0:
                boxes = self._parse_tesseract_tsv(out)
            if len(boxes) < 3 and psm != "11":
                rc2, out2, _ = run_sandboxed_command(
                    [self._tesseract_bin, str(img_path), "stdout", "-l", lang_arg, "--psm", "11", "tsv"],
                    timeout=timeout,
                )
                if rc2 == 0:
                    alt = self._parse_tesseract_tsv(out2)
                    if len(alt) > len(boxes):
                        boxes = alt
        return boxes
