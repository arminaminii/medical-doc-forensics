"""Stage L2: Native JPEG Stream & Quantization Table Inspection (JPG-01..JPG-02)."""

from __future__ import annotations

import struct
from typing import Any, Dict, List

import cv2
import numpy as np

from ..core.enums import RuleStatus
from ..core.schemas import PluginSpec
from ..pipeline.context import JobContext
from .base import BasePlugin


def parse_jpeg_markers(data: bytes) -> Dict[str, Any]:
    """Parse DQT (quantization tables), SOF (subsampling), and DHT (Huffman) from native JPEG bytes."""
    if not data or not data.startswith(b"\xff\xd8"):
        return {"valid": False}

    qtables: List[List[int]] = []
    huffman_tables = 0
    subsampling = "unknown"
    sof_marker = None
    i = 2
    n = len(data)
    while i + 3 < n:
        if data[i] != 0xFF:
            i += 1
            continue
        while i < n and data[i] == 0xFF:
            i += 1
        if i >= n:
            break
        marker = data[i]
        i += 1
        if marker in (0xD9, 0xDA):  # EOI or SOS (scan data begins)
            break
        if marker in (0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0x01):
            continue
        if i + 2 > n:
            break
        length = struct.unpack(">H", data[i : i + 2])[0]
        seg = data[i + 2 : i + length]
        i += length

        if marker == 0xDB:  # DQT
            pos = 0
            while pos < len(seg):
                pq_tq = seg[pos]
                prec = pq_tq >> 4
                pos += 1
                if prec == 0 and pos + 64 <= len(seg):
                    qtables.append(list(seg[pos : pos + 64]))
                    pos += 64
                elif prec == 1 and pos + 128 <= len(seg):
                    qtables.append(list(struct.unpack(">64H", seg[pos : pos + 128])))
                    pos += 128
                else:
                    break
        elif marker == 0xC4:  # DHT
            huffman_tables += 1
        elif marker in (0xC0, 0xC2) and len(seg) >= 6:  # SOF0 / SOF2
            sof_marker = "baseline" if marker == 0xC0 else "progressive"
            ncomp = seg[5]
            if ncomp == 1:
                subsampling = "4:0:0"
            elif ncomp >= 3 and len(seg) >= 6 + 3 * 3:
                hv = seg[7]
                h0, v0 = hv >> 4, hv & 0x0F
                if (h0, v0) == (2, 2):
                    subsampling = "4:2:0"
                elif (h0, v0) == (2, 1):
                    subsampling = "4:2:2"
                elif (h0, v0) == (1, 1):
                    subsampling = "4:4:4"

    est_quality = None
    if qtables:
        q_mean = float(np.mean(qtables[0]))
        est_quality = max(1, min(100, int(round(100.0 - q_mean * 1.15))))

    return {
        "valid": True,
        "qtables_count": len(qtables),
        "qtable_luma_mean": round(float(np.mean(qtables[0])), 2) if qtables else None,
        "qtable_luma_sum": int(sum(qtables[0])) if qtables else None,
        "est_quality": est_quality,
        "huffman_tables": huffman_tables,
        "subsampling": subsampling,
        "sof": sof_marker,
    }


class JpegStreamPlugin(BasePlugin):
    """Implements JPG-01 & JPG-02 strictly on original JPEG or extracted PDF DCTDecode streams."""

    spec = PluginSpec(
        id="l2_jpeg_stream",
        version="1.0.0",
        stage=2,
        rules_covered=["JPG-01", "JPG-02"],
        requires=["decoded_pages", "shared_raster_maps"],
        provides=["jpeg_stream_info"],
        applicable_if="native_jpeg_stream_available",
        trigger="always",
        cost_class="low",
    )

    def run(self, ctx: JobContext) -> None:
        any_jpeg = False
        for pctx in ctx.pages:
            if pctx.failed:
                continue
            if not pctx.native_jpeg_bytes:
                # Section 5: Never synthesize JPEG from a non-JPEG PDF render
                self.emit_many_status(
                    ctx,
                    self.spec.rules_covered,
                    RuleStatus.NOT_APPLICABLE,
                    "no_native_jpeg_or_dctdecode_stream",
                    page=pctx.page_number,
                )
                continue

            any_jpeg = True
            info = parse_jpeg_markers(pctx.native_jpeg_bytes)
            pctx.features["jpeg_info"] = info

            # JPG-01: 8x8 DCT coefficient distribution on native raster
            dct_ac_zero_ratio = None
            if pctx.gray is not None:
                h, w = pctx.gray.shape
                h8, w8 = (h // 8) * 8, (w // 8) * 8
                if h8 >= 16 and w8 >= 16:
                    crop = pctx.gray[:h8, :w8].astype(np.float32) - 128.0
                    # Sample up to 256 blocks for fast L2 DCT summary
                    blocks = crop.reshape(h8 // 8, 8, w8 // 8, 8).transpose(0, 2, 1, 3).reshape(-1, 8, 8)
                    step = max(1, len(blocks) // 256)
                    sampled = blocks[::step]
                    ac_vals = []
                    for blk in sampled:
                        d = cv2.dct(blk)
                        ac_vals.append(d.ravel()[1:])
                    ac_arr = np.concatenate(ac_vals)
                    dct_ac_zero_ratio = round(float(np.mean(np.abs(ac_arr) < 1.0)), 4)
                    pctx.features["dct_ac_zero_ratio"] = dct_ac_zero_ratio

            self.emit(
                ctx,
                "JPG-01",
                RuleStatus.CLEAR,
                page=pctx.page_number,
                reason="native_dct_coefficients_analyzed",
                raw_value={"ac_near_zero_ratio": dct_ac_zero_ratio},
            )
            self.emit(
                ctx,
                "JPG-02",
                RuleStatus.CLEAR if info.get("qtables_count", 0) > 0 else RuleStatus.INSUFFICIENT,
                page=pctx.page_number,
                reason="quantization_tables_extracted",
                raw_value=info,
            )
            # Trigger L4 JPEG forensics when JPEG stream is present
            ctx.triggers.add("jpeg_stream_present")

        ctx.shared_features["jpeg_stream_info"] = {"any_jpeg": any_jpeg}
