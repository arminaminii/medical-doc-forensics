"""Stage L1: Cryptographic Provenance & Digital Signature Inspection (PRV-01..PRV-04)."""

from __future__ import annotations

import io
import re
import time
from typing import Any, Dict, List

import pypdf

from ..core.enums import HistoryTrust, RuleStatus
from ..core.schemas import HistoryEvent, PluginSpec
from ..pipeline.context import JobContext
from .base import BasePlugin


class ProvenancePlugin(BasePlugin):
    """Implements PRV-01 through PRV-04 (C2PA manifest & PDF digital signature checks)."""

    spec = PluginSpec(
        id="l1_provenance",
        version="1.0.0",
        stage=1,
        rules_covered=["PRV-01", "PRV-02", "PRV-03", "PRV-04"],
        requires=["validated_file"],
        provides=["provenance_summary"],
        applicable_if="manifest_or_pdf_signature",
        trigger="always",
        cost_class="low",
    )

    def run(self, ctx: JobContext) -> None:
        t0 = time.perf_counter()
        data = ctx.raw_bytes
        has_c2pa = b"c2pa" in data[:65536] or b"jumb" in data[:65536]
        pdf_sigs: List[Dict[str, Any]] = []

        crypto_checks: List[Dict[str, Any]] = []
        if ctx.mime_type == "application/pdf":
            pdf_sigs = self._inspect_pdf_signatures(data)
            if pdf_sigs:
                crypto_checks = self._verify_with_pyhanko(data)

        if not has_c2pa and not pdf_sigs:
            ctx.provenance = {"present": False, "verified_capture": False}
            ctx.shared_features["provenance_summary"] = ctx.provenance
            self.emit_many_status(
                ctx,
                self.spec.rules_covered,
                RuleStatus.NOT_APPLICABLE,
                "no_c2pa_manifest_or_pdf_signature_present",
            )
            return

        covers_eof = False
        post_sig_bytes = 0
        post_sig_annotation_only = False

        if pdf_sigs:
            last_sig = pdf_sigs[-1]
            br = last_sig.get("byte_range")
            if br and len(br) == 4:
                signed_end = br[2] + br[3]
                post_sig_bytes = max(0, len(data) - signed_end)
                covers_eof = post_sig_bytes <= 16
                if post_sig_bytes > 16:
                    tail = data[signed_end:]
                    if b"/Annots" in tail or b"/Subtype /Text" in tail or b"/Subtype /Highlight" in tail:
                        post_sig_annotation_only = True
                    ctx.triggers.add("post_signature_incremental_update")

        ctx.provenance = {
            "present": True,
            "has_c2pa": has_c2pa,
            "pdf_signatures": pdf_sigs,
            "crypto_checks": crypto_checks,
            "covers_eof": covers_eof,
            "post_sig_bytes": post_sig_bytes,
            "post_sig_annotation_only": post_sig_annotation_only,
            "verified_capture": False,
        }
        ctx.shared_features["provenance_summary"] = ctx.provenance

        ctx.history_events.append(
            HistoryEvent(
                action="digital_signature_present" if pdf_sigs else "c2pa_manifest_present",
                source="provenance",
                trust=HistoryTrust.RECORDED,
            )
        )

        self.emit(ctx, "PRV-01", RuleStatus.CLEAR if covers_eof else RuleStatus.OBSERVED, reason="signature_covers_file" if covers_eof else "post_signature_bytes_detected", raw_value={"covers_eof": covers_eof, "post_sig_bytes": post_sig_bytes, "has_c2pa": has_c2pa})
        self.emit(ctx, "PRV-02", RuleStatus.INSUFFICIENT, reason="trust_chain_and_revocation_status_unavailable_offline", raw_value={"signatures_count": len(pdf_sigs), "has_c2pa": has_c2pa})
        self.emit(ctx, "PRV-03", RuleStatus.CLEAR, reason="provenance_claims_extracted", raw_value={"pdf_sigs": pdf_sigs, "has_c2pa": has_c2pa})
        if post_sig_bytes > 16:
            self.emit(
                ctx, "PRV-04", RuleStatus.OBSERVED,
                reason="post_signature_annotation_update" if post_sig_annotation_only else "post_signature_modification_detected",
                raw_value={"post_sig_bytes": post_sig_bytes, "annotation_only": post_sig_annotation_only},
                alternative="permitted_annotation_or_form_fill" if post_sig_annotation_only else None,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )
        else:
            self.emit(ctx, "PRV-04", RuleStatus.CLEAR, reason="no_post_signature_modification", duration_ms=(time.perf_counter() - t0) * 1000.0)

    @staticmethod
    def _inspect_pdf_signatures(data: bytes) -> List[Dict[str, Any]]:
        sigs: List[Dict[str, Any]] = []
        for m in re.finditer(rb"/ByteRange\s*\[\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*\]", data):
            sigs.append({"byte_range": [int(m.group(i)) for i in range(1, 5)]})
        if not sigs:
            try:
                reader = pypdf.PdfReader(io.BytesIO(data), strict=False)
                fields = reader.get_fields() or {}
                for fname, fobj in fields.items():
                    if str(fobj.get("/FT", "")) == "/Sig":
                        sigs.append({"field_name": fname, "byte_range": None})
            except Exception:
                pass
        return sigs

    @staticmethod
    def _verify_with_pyhanko(data: bytes) -> List[Dict[str, Any]]:
        """Cryptographically verify PDF signatures using pyHanko when available (offline mode)."""
        results: List[Dict[str, Any]] = []
        try:
            from pyhanko.pdf_utils.reader import PdfFileReader  # type: ignore
            from pyhanko.sign.validation import validate_pdf_signature  # type: ignore
        except Exception:
            return results
        try:
            reader = PdfFileReader(io.BytesIO(data), strict=False)
            for sig in getattr(reader, "embedded_signatures", []):
                try:
                    status = validate_pdf_signature(sig)
                    results.append(
                        {
                            "field_name": getattr(sig, "field_name", None),
                            "intact": bool(getattr(status, "intact", False)),
                            "valid": bool(getattr(status, "valid", False)),
                            "coverage": str(getattr(status, "coverage", "unknown")),
                            "md_algorithm": str(getattr(status, "md_algorithm", "")),
                        }
                    )
                except Exception as exc:
                    results.append({"field_name": getattr(sig, "field_name", None), "error": str(exc)})
        except Exception:
            pass
        return results
