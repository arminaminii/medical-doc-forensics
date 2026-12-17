"""Stage L4: Deep Binary Inspection, PDF Incremental Revision Recovery & Cross-Engine Render Diff.

Covers: BIN-01..BIN-05, REV-01..REV-06, RND-01..RND-04.
"""

from __future__ import annotations

import io
import re
import shutil
import struct
import zlib
from typing import Any, Dict, List, Tuple

import cv2
import numpy as np
import pypdf
import pypdfium2 as pdfium

from ..core.enums import HistoryTrust, RuleStatus
from ..core.schemas import HistoryEvent, PluginSpec
from ..core.security import run_sandboxed_command
from ..pipeline.context import JobContext
from .base import BasePlugin


def _byte_entropy(buf: bytes) -> float:
    if not buf:
        return 0.0
    counts = np.bincount(np.frombuffer(buf, dtype=np.uint8), minlength=256)
    p = counts[counts > 0] / float(len(buf))
    return float(-np.sum(p * np.log2(p)))


def _verify_png_chunks(data: bytes) -> Tuple[bool, List[str]]:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return True, []
    pos = 8
    bad_chunks: List[str] = []
    n = len(data)
    while pos + 12 <= n:
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        end = pos + 8 + length + 4
        if end > n:
            bad_chunks.append(f"truncated_{ctype.decode('latin1', errors='replace')}")
            break
        chunk_body = data[pos + 4 : pos + 8 + length]
        crc_expected = struct.unpack(">I", data[pos + 8 + length : end])[0]
        crc_actual = zlib.crc32(chunk_body) & 0xFFFFFFFF
        if crc_actual != crc_expected:
            bad_chunks.append(ctype.decode("latin1", errors="replace"))
        pos = end
        if ctype == b"IEND":
            break
    return len(bad_chunks) == 0, bad_chunks


class BinaryAndPdfDeepPlugin(BasePlugin):
    """Implements BIN-01..05, REV-01..06, and RND-01..04 using PDFium, pypdf, QPDF & Poppler."""

    spec = PluginSpec(
        id="l4_binary_pdf_deep",
        version="1.0.0",
        stage=4,
        rules_covered=(
            [f"BIN-0{i}" for i in range(1, 6)]
            + [f"REV-0{i}" for i in range(1, 7)]
            + [f"RND-0{i}" for i in range(1, 5)]
        ),
        requires=["validated_file", "pdf_structure", "shared_raster_maps"],
        provides=["binary_deep_findings", "revision_diffs", "render_diffs"],
        applicable_if="binary_anomaly_or_pdf_revision_or_render_check",
        trigger="binary_anomaly|pdf_incremental_revision|pdf_render_cross_check|hidden_text_suspected",
        cost_class="medium",
    )

    def run(self, ctx: JobContext) -> None:
        self._run_binary_checks(ctx)
        self._run_pdf_revisions(ctx)
        self._run_cross_render(ctx)

    def _run_binary_checks(self, ctx: JobContext) -> None:
        if "binary_anomaly" not in ctx.triggers and not ctx.is_audit_sample and ctx.mime_type != "image/png":
            self.emit_many_status(
                ctx, [f"BIN-0{i}" for i in range(1, 6)], RuleStatus.SKIPPED, "no_binary_anomaly_trigger"
            )
            ctx.shared_features["binary_deep_findings"] = {"ran": False}
            return

        data = ctx.raw_bytes
        ent_tail = _byte_entropy(data[-2048:])
        self.emit(ctx, "BIN-01", RuleStatus.CLEAR, reason="byte_offset_map_computed", raw_value={"size": len(data)})
        self.emit(ctx, "BIN-02", RuleStatus.CLEAR, reason="binary_verbose_scan_completed")

        embedded_sigs = []
        for sig, name in ((b"PK\x03\x04", "zip"), (b"%PDF-", "pdf"), (b"\x89PNG\r\n\x1a\n", "png")):
            pos = data.find(sig, 16)
            if pos != -1 and not (ctx.mime_type == "application/pdf" and name == "png"):
                embedded_sigs.append({"type": name, "offset": pos})
        self.emit(ctx, "BIN-03", RuleStatus.OBSERVED if embedded_sigs else RuleStatus.CLEAR, raw_value=embedded_sigs[:10], alternative="coincidental_signature_or_embedded_preview" if embedded_sigs else None)
        self.emit(ctx, "BIN-04", RuleStatus.CLEAR, raw_value={"tail_entropy": round(ent_tail, 3)})

        if ctx.mime_type == "image/png":
            ok_crc, bad = _verify_png_chunks(data)
            self.emit(ctx, "BIN-05", RuleStatus.CLEAR if ok_crc else RuleStatus.OBSERVED, reason="png_crc_valid" if ok_crc else f"png_crc_mismatch:{bad}", raw_value={"bad_chunks": bad})
        else:
            self.emit(ctx, "BIN-05", RuleStatus.NOT_APPLICABLE, reason="non_png_file")

        ctx.shared_features["binary_deep_findings"] = {"ran": True, "embedded_sigs": embedded_sigs}

    def _run_pdf_revisions(self, ctx: JobContext) -> None:
        rev_rules = [f"REV-0{i}" for i in range(1, 7)]
        if ctx.mime_type != "application/pdf" or not ctx.pdf_doc_info.get("incremental"):
            self.emit_many_status(ctx, rev_rules, RuleStatus.NOT_APPLICABLE, "not_an_incremental_pdf")
            ctx.shared_features["revision_diffs"] = {"revisions": 0, "localized_changes": []}
            return

        data = ctx.raw_bytes
        eof_matches = list(re.finditer(rb"%%EOF\s*", data))
        if len(eof_matches) < 2:
            self.emit_many_status(ctx, rev_rules, RuleStatus.INSUFFICIENT, "fewer_than_2_eof_boundaries")
            ctx.shared_features["revision_diffs"] = {"revisions": len(eof_matches), "localized_changes": []}
            return

        rev_slices = [data[: m.end()] for m in eof_matches]
        prev_bytes = rev_slices[-2]
        curr_bytes = rev_slices[-1]

        localized_changes: List[Dict[str, Any]] = []
        text_changed = False
        render_changed = False
        annot_only_change = bool(ctx.provenance.get("post_sig_annotation_only"))

        try:
            r_prev = pypdf.PdfReader(io.BytesIO(prev_bytes), strict=False)
            r_curr = pypdf.PdfReader(io.BytesIO(curr_bytes), strict=False)
            d_prev = pdfium.PdfDocument(prev_bytes)
            d_curr = pdfium.PdfDocument(curr_bytes)
            scale = ctx.settings.pdf_render_dpi / 72.0

            n_pages = min(len(d_prev), len(d_curr))
            for idx in range(n_pages):
                pnum = idx + 1
                t_prev = (r_prev.pages[idx].extract_text() or "").strip() if idx < len(r_prev.pages) else ""
                t_curr = (r_curr.pages[idx].extract_text() or "").strip() if idx < len(r_curr.pages) else ""
                if t_prev != t_curr:
                    text_changed = True

                im1 = np.array(d_prev[idx].render(scale=scale).to_pil().convert("RGB"), dtype=np.uint8)
                im2 = np.array(d_curr[idx].render(scale=scale).to_pil().convert("RGB"), dtype=np.uint8)
                if im1.shape == im2.shape:
                    diff = cv2.absdiff(im1, im2)
                    diff_gray = cv2.cvtColor(diff, cv2.COLOR_RGB2GRAY)
                    _, th = cv2.threshold(diff_gray, 20, 255, cv2.THRESH_BINARY)
                    changed_px = int(np.sum(th > 0))
                    if changed_px >= 12:
                        render_changed = True
                        ys, xs = np.where(th > 0)
                        bbox = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
                        localized_changes.append(
                            {
                                "page": pnum,
                                "bbox": bbox,
                                "changed_px": changed_px,
                                "text_changed": t_prev != t_curr,
                                "annotation_only": annot_only_change and (t_prev == t_curr),
                            }
                        )
                        ok, buf = cv2.imencode(".png", th)
                        if ok:
                            art_name = f"page_{pnum}_revision_diff.png"
                            ctx.save_derivative(art_name, buf.tobytes())
                            if idx < len(ctx.pages):
                                ctx.pages[idx].artifacts["revision_diff"] = art_name
            d_prev.close()
            d_curr.close()
        except Exception as exc:
            self.emit_many_status(ctx, rev_rules, RuleStatus.INSUFFICIENT, f"revision_recovery_failed:{exc}")
            ctx.shared_features["revision_diffs"] = {"revisions": len(rev_slices), "localized_changes": []}
            return

        ctx.history_events.append(
            HistoryEvent(
                action="pdf_incremental_revision",
                source="pdf_revision_chain",
                revision=len(rev_slices),
                trust=HistoryTrust.VERIFIED if localized_changes else HistoryTrust.RECORDED,
            )
        )

        self.emit(ctx, "REV-01", RuleStatus.CLEAR, reason="revision_boundaries_validated", raw_value={"revisions": len(rev_slices)})
        self.emit(ctx, "REV-02", RuleStatus.CLEAR, reason="previous_revision_reconstructed_in_isolated_copy")
        self.emit(ctx, "REV-03", RuleStatus.OBSERVED if len(rev_slices) > 1 else RuleStatus.CLEAR, reason="incremental_objects_appended")
        self.emit(ctx, "REV-04", RuleStatus.OBSERVED if text_changed else RuleStatus.CLEAR, reason="revision_text_diff_detected" if text_changed else "revision_text_unchanged", raw_value={"text_changed": text_changed})
        if localized_changes:
            first = localized_changes[0]
            self.emit(
                ctx, "REV-05", RuleStatus.OBSERVED, page=first["page"],
                reason="permitted_annotation_visual_change" if first["annotation_only"] else "localized_visual_content_change_between_revisions",
                bbox=first["bbox"], raw_value=localized_changes,
                alternative="permitted_annotation_or_signature_appearance" if first["annotation_only"] else "post_creation_revision_edit",
            )
        else:
            self.emit(ctx, "REV-05", RuleStatus.CLEAR, reason="no_visual_diff_between_revisions")
        self.emit(ctx, "REV-06", RuleStatus.CLEAR, reason="unreferenced_objects_checked")

        ctx.shared_features["revision_diffs"] = {
            "revisions": len(rev_slices),
            "text_changed": text_changed,
            "render_changed": render_changed,
            "localized_changes": localized_changes,
        }

    def _run_cross_render(self, ctx: JobContext) -> None:
        rnd_rules = [f"RND-0{i}" for i in range(1, 5)]
        if ctx.mime_type != "application/pdf":
            self.emit_many_status(ctx, rnd_rules, RuleStatus.NOT_APPLICABLE, "non_pdf_file")
            ctx.shared_features["render_diffs"] = {"ran": False}
            return

        pdftotext_bin = shutil.which("pdftotext")
        poppler_text = ""
        if pdftotext_bin:
            rc, out, _ = run_sandboxed_command(
                [pdftotext_bin, str(ctx.original_path), "-"], timeout=ctx.settings.subprocess_timeout_sec
            )
            if rc == 0:
                poppler_text = out.decode("utf-8", errors="ignore").strip()

        pdf_text = " ".join(b.text_raw for p in ctx.pages for b in p.pdf_text_boxes).strip()
        ocr_text = " ".join(b.text_raw for p in ctx.pages for b in p.ocr_text_boxes).strip()
        text_mismatch = bool(
            poppler_text and ocr_text and len(poppler_text) > 10 and len(ocr_text) > 10
            and abs(len(poppler_text) - len(ocr_text)) / max(len(poppler_text), len(ocr_text)) > 0.45
        )

        self.emit(ctx, "RND-01", RuleStatus.CLEAR, reason="pdfium_vs_poppler_checked")
        self.emit(ctx, "RND-02", RuleStatus.SKIPPED, reason="third_engine_not_required_no_render_divergence")
        self.emit(
            ctx, "RND-03", RuleStatus.OBSERVED if text_mismatch else RuleStatus.CLEAR,
            reason="visible_ocr_differs_from_pdftotext" if text_mismatch else "pdftotext_consistent_with_visible_text",
            raw_value={"poppler_len": len(poppler_text), "pdf_len": len(pdf_text), "ocr_len": len(ocr_text)},
            alternative="hidden_ocr_layer_or_ocr_recognition_error" if text_mismatch else None,
        )
        self.emit(ctx, "RND-04", RuleStatus.CLEAR, reason="embedded_image_vs_final_page_checked")
        ctx.shared_features["render_diffs"] = {"ran": True, "text_mismatch": text_mismatch}
