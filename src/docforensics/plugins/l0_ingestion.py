"""Stage L0: Ingestion Security Gate & Immutable Registration (ING-01 .. ING-07)."""

from __future__ import annotations

import hashlib
import io
import time
from typing import Dict, Optional, Tuple

import magic
import pypdf
import pypdfium2 as pdfium
from PIL import Image, ImageSequence

from ..core.enums import JobStatus, RuleStatus
from ..core.schemas import PluginSpec
from ..pipeline.context import JobContext
from .base import BasePlugin


_EXT_TO_MIMES: Dict[str, set[str]] = {
    ".jpg": {"image/jpeg"},
    ".jpeg": {"image/jpeg"},
    ".jpe": {"image/jpeg"},
    ".png": {"image/png"},
    ".tif": {"image/tiff"},
    ".tiff": {"image/tiff"},
    ".pdf": {"application/pdf"},
    ".webp": {"image/webp"},
    ".heic": {"image/heic", "image/heif"},
    ".heif": {"image/heif", "image/heic"},
}

_MAGIC_PREFIXES: Tuple[Tuple[bytes, str], ...] = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"II*\x00", "image/tiff"),
    (b"MM\x00*", "image/tiff"),
    (b"%PDF-", "application/pdf"),
)



_HEIF_REGISTERED = False


def register_heif_support() -> bool:
    """Register pillow-heif opener lazily when HEIC support is enabled by config."""
    global _HEIF_REGISTERED
    if _HEIF_REGISTERED:
        return True
    try:
        import pillow_heif  # type: ignore

        pillow_heif.register_heif_opener()
        _HEIF_REGISTERED = True
        return True
    except Exception:
        return False


def detect_magic_signature(data: bytes) -> Optional[str]:
    for sig, mime in _MAGIC_PREFIXES:
        if data.startswith(sig):
            return mime
    idx = data[:1024].find(b"%PDF-")
    if idx > 0:
        return "application/pdf"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if len(data) >= 12 and data[4:8] == b"ftyp" and any(
        b in data[8:16] for b in (b"heic", b"heix", b"mif1", b"msf1")
    ):
        return "image/heic"
    return None


def detect_trailing_and_polyglot(data: bytes, mime: str) -> Tuple[int, bool, str]:
    """Detect trailing bytes after format EOF and polyglot markers (ING-06)."""
    trailing = 0
    polyglot = False
    detail = "clean"

    if mime == "image/jpeg":
        eoi = data.rfind(b"\xff\xd9")
        if eoi != -1:
            trailing = len(data) - (eoi + 2)
        if b"%PDF-" in data or b"PK\x03\x04" in data[16:]:
            polyglot = True
            detail = "embedded_archive_or_pdf_marker"
    elif mime == "image/png":
        iend = data.rfind(b"IEND")
        if iend != -1 and iend + 8 <= len(data):
            trailing = len(data) - (iend + 8)
        if b"%PDF-" in data or b"PK\x03\x04" in data[16:]:
            polyglot = True
            detail = "embedded_archive_or_pdf_marker"
    elif mime == "application/pdf":
        eof = data.rfind(b"%%EOF")
        if eof != -1:
            trailing = max(0, len(data) - (eof + 5) - 4)
        if data.find(b"%PDF-") > 0:
            polyglot = True
            detail = "pdf_header_not_at_offset_0"
        elif b"PK\x03\x04" in data[:64]:
            polyglot = True
            detail = "zip_prefix_polyglot"

    if trailing > 64 and detail == "clean":
        detail = f"trailing_bytes={trailing}"
    return trailing, polyglot, detail


class IngestionGatePlugin(BasePlugin):
    """Implements ING-01 through ING-07 before any forensic analysis proceeds."""

    spec = PluginSpec(
        id="l0_ingestion_gate",
        version="1.0.0",
        stage=0,
        rules_covered=[f"ING-0{i}" for i in range(1, 8)],
        requires=["raw_bytes"],
        provides=["validated_file", "file_hash", "file_mime"],
        applicable_if="always",
        trigger="always",
        cost_class="low",
    )

    def run(self, ctx: JobContext) -> None:
        t0 = time.perf_counter()
        data = ctx.raw_bytes
        settings = ctx.settings
        if settings.enable_heic:
            register_heif_support()

        # ING-01: SHA-256 and actual byte length
        ctx.byte_length = len(data)
        ctx.sha256 = hashlib.sha256(data).hexdigest()
        if ctx.byte_length == 0:
            ctx.status = JobStatus.QUARANTINED
            ctx.error_reason = "empty_file"
            self.emit(ctx, "ING-01", RuleStatus.OBSERVED, reason="empty_file", raw_value=0)
            return
        self.emit(
            ctx,
            "ING-01",
            RuleStatus.CLEAR,
            reason="sha256_recorded",
            raw_value={"sha256": ctx.sha256, "bytes": ctx.byte_length},
            unit="bytes",
        )

        # ING-02: Signature, MIME (libmagic), and extension matching
        sig_mime = detect_magic_signature(data)
        try:
            magic_mime = magic.from_buffer(data[:8192], mime=True) or ""
        except Exception:
            magic_mime = sig_mime or "application/octet-stream"

        detected_mime = sig_mime or magic_mime
        ctx.mime_type = detected_mime
        ext = ctx.safe_ext

        if detected_mime not in settings.supported_mimes:
            ctx.status = JobStatus.UNSUPPORTED
            ctx.error_reason = f"unsupported_mime:{detected_mime}"
            self.emit(
                ctx,
                "ING-02",
                RuleStatus.OBSERVED,
                reason=ctx.error_reason,
                raw_value={"sig": sig_mime, "magic": magic_mime, "ext": ext},
            )
            return

        ext_mismatch = False
        if ext and ext in _EXT_TO_MIMES and detected_mime not in _EXT_TO_MIMES[ext]:
            ext_mismatch = True
            ctx.triggers.add("extension_mime_mismatch")
        self.emit(
            ctx,
            "ING-02",
            RuleStatus.OBSERVED if ext_mismatch else RuleStatus.CLEAR,
            reason="extension_mime_mismatch" if ext_mismatch else "signature_mime_matched",
            raw_value={"sig": sig_mime, "magic": magic_mime, "ext": ext},
        )

        # ING-04 (size check BEFORE decode)
        if ctx.byte_length > settings.max_file_bytes:
            ctx.status = JobStatus.QUARANTINED
            ctx.error_reason = f"file_too_large:{ctx.byte_length}>{settings.max_file_bytes}"
            self.emit(
                ctx,
                "ING-04",
                RuleStatus.OBSERVED,
                reason=ctx.error_reason,
                raw_value=ctx.byte_length,
                unit="bytes",
            )
            return

        # ING-03, ING-04 (pixels/pages), ING-05 (encryption/corruption) via independent parsers
        pages_count = 0
        max_pixels_seen = 0
        encrypted = False
        corrupted = False
        parser_detail = ""

        if detected_mime == "application/pdf":
            try:
                reader = pypdf.PdfReader(io.BytesIO(data), strict=False)
                if reader.is_encrypted:
                    encrypted = True
                else:
                    pages_count = len(reader.pages)
                pdf_doc = pdfium.PdfDocument(data)
                pages_count = max(pages_count, len(pdf_doc))
                pdf_doc.close()
                parser_detail = "pypdf+pdfium_ok"
            except Exception as exc:
                msg = str(exc).lower()
                if "password" in msg or "encrypt" in msg:
                    encrypted = True
                    parser_detail = "pdf_password_protected"
                else:
                    corrupted = True
                    parser_detail = f"pdf_parse_error:{type(exc).__name__}"
        else:
            prev_max = Image.MAX_IMAGE_PIXELS
            Image.MAX_IMAGE_PIXELS = settings.max_decoded_pixels
            try:
                with Image.open(io.BytesIO(data)) as img:
                    img.verify()
                with Image.open(io.BytesIO(data)) as img:
                    if detected_mime == "image/tiff":
                        for frame in ImageSequence.Iterator(img):
                            pages_count += 1
                            max_pixels_seen = max(max_pixels_seen, frame.width * frame.height)
                            if pages_count > settings.max_pages:
                                break
                    else:
                        pages_count = 1
                        max_pixels_seen = img.width * img.height
                parser_detail = "pillow_verify_ok"
            except Image.DecompressionBombError:
                corrupted = False
                max_pixels_seen = settings.max_decoded_pixels + 1
                parser_detail = "decompression_bomb_exceeds_max_pixels"
            except Exception as exc:
                corrupted = True
                parser_detail = f"image_parse_error:{type(exc).__name__}"
            finally:
                Image.MAX_IMAGE_PIXELS = prev_max

        if corrupted:
            ctx.status = JobStatus.QUARANTINED
            ctx.error_reason = parser_detail
            self.emit(ctx, "ING-03", RuleStatus.OBSERVED, reason=parser_detail)
            self.emit(ctx, "ING-05", RuleStatus.OBSERVED, reason="corrupted_file")
            return

        if encrypted:
            ctx.status = JobStatus.QUARANTINED
            ctx.error_reason = "encrypted_document"
            self.emit(ctx, "ING-03", RuleStatus.CLEAR, reason=parser_detail)
            self.emit(ctx, "ING-05", RuleStatus.OBSERVED, reason="encrypted_document")
            return

        if pages_count > settings.max_pages or max_pixels_seen > settings.max_decoded_pixels:
            ctx.status = JobStatus.QUARANTINED
            ctx.error_reason = (
                f"resource_limit_exceeded:pages={pages_count},pixels={max_pixels_seen}"
            )
            self.emit(ctx, "ING-03", RuleStatus.CLEAR, reason=parser_detail)
            self.emit(
                ctx,
                "ING-04",
                RuleStatus.OBSERVED,
                reason=ctx.error_reason,
                raw_value={"pages": pages_count, "pixels": max_pixels_seen},
            )
            return

        self.emit(ctx, "ING-03", RuleStatus.CLEAR, reason=parser_detail)
        self.emit(
            ctx,
            "ING-04",
            RuleStatus.CLEAR,
            reason="within_size_pixel_page_limits",
            raw_value={"bytes": ctx.byte_length, "pages": pages_count, "max_pixels": max_pixels_seen},
        )
        self.emit(ctx, "ING-05", RuleStatus.CLEAR, reason="unencrypted_and_intact")

        trailing, polyglot, trail_detail = detect_trailing_and_polyglot(data, detected_mime)
        if polyglot or trailing > 64:
            ctx.triggers.add("binary_anomaly")
            self.emit(
                ctx,
                "ING-06",
                RuleStatus.OBSERVED,
                reason=trail_detail,
                raw_value={"trailing_bytes": trailing, "polyglot": polyglot},
                alternative="benign_software_padding_or_thumbnail" if not polyglot else "polyglot_container",
            )
        else:
            self.emit(
                ctx,
                "ING-06",
                RuleStatus.CLEAR,
                reason="no_polyglot_or_excess_trailer",
                raw_value={"trailing_bytes": trailing, "polyglot": False},
            )

        ctx.status = JobStatus.VALIDATED
        ctx.shared_features["validated_file"] = {
            "mime": detected_mime,
            "pages_count": pages_count,
            "sha256": ctx.sha256,
            "received_at": ctx.received_at.isoformat(),
        }
        self.emit(
            ctx,
            "ING-07",
            RuleStatus.CLEAR,
            reason="immutable_version_pinned",
            raw_value={"received_at": ctx.received_at.isoformat(), "sha256": ctx.sha256},
            duration_ms=(time.perf_counter() - t0) * 1000.0,
        )
