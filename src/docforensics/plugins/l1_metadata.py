"""Stage L1: Metadata Extraction via persistent ExifTool (-stay_open) pool + native fallback (MET-01..MET-14)."""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import pypdf
from PIL import ExifTags, Image

from ..core.enums import HistoryTrust, RuleStatus
from ..core.schemas import HistoryEvent, PluginSpec
from ..pipeline.context import JobContext
from .base import BasePlugin


_AI_GENERATOR_HINTS = (
    "midjourney", "stable diffusion", "dall-e", "comfyui",
    "automatic1111", "firefly", "imagen", "flux",
)
_EDIT_SOFTWARE_HINTS = (
    "photoshop", "gimp", "canva", "illustrator", "corel", "affinity",
    "acrobat", "foxit", "nitro", "ilovepdf", "sejda", "pdfelement",
    "snapseed", "lightroom", "picsart",
)
_SCAN_APP_HINTS = (
    "camscanner", "adobe scan", "microsoft lens", "office lens",
    "vflat", "tapscanner", "genius scan", "scanner",
)


class ExifToolStayOpenPool:
    """Thread-safe persistent ExifTool process using -stay_open True protocol (Section 3)."""

    def __init__(self) -> None:
        self._bin = shutil.which("exiftool")
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[bytes]] = None
        self._counter = 0

    @property
    def available(self) -> bool:
        return self._bin is not None

    def _ensure_started(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        if not self._bin:
            return
        self._proc = subprocess.Popen(
            [self._bin, "-stay_open", "True", "-@", "-"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    def extract(self, file_path: Path, timeout: float = 10.0) -> Optional[Dict[str, Any]]:
        if not self.available:
            return None
        with self._lock:
            try:
                self._ensure_started()
                assert self._proc and self._proc.stdin and self._proc.stdout
                self._counter += 1
                sentinel = f"{{ready{self._counter}}}"
                cmd = "\n".join(
                    ["-G1:4", "-a", "-u", "-s", "-j", str(file_path), f"-execute{self._counter}", ""]
                ).encode("utf-8")
                self._proc.stdin.write(cmd)
                self._proc.stdin.flush()

                buf = bytearray()
                sentinel_b = sentinel.encode("utf-8")
                t_start = time.monotonic()
                while True:
                    if time.monotonic() - t_start > timeout:
                        self._proc.kill()
                        self._proc = None
                        return None
                    line = self._proc.stdout.readline()
                    if not line or sentinel_b in line:
                        break
                    buf.extend(line)
                parsed = json.loads(buf.decode("utf-8", errors="replace"))
                return parsed[0] if isinstance(parsed, list) and parsed else {}
            except Exception:
                if self._proc:
                    try:
                        self._proc.kill()
                    except Exception:
                        pass
                    self._proc = None
                return None


_EXIFTOOL_POOL = ExifToolStayOpenPool()


def _extract_xmp_raw(data: bytes) -> Dict[str, Any]:
    start = data.find(b"<x:xmpmeta")
    end = data.find(b"</x:xmpmeta>")
    if start == -1 or end == -1 or end <= start:
        return {}
    xml_str = data[start : end + 12].decode("utf-8", errors="ignore")
    out: Dict[str, Any] = {"present": True}
    for key in (
        "CreatorTool", "CreateDate", "ModifyDate", "MetadataDate",
        "DocumentID", "OriginalDocumentID", "InstanceID", "Producer",
    ):
        m = re.search(rf"<[^:>]+:{key}[^>]*>([^<]+)</", xml_str)
        if not m:
            m = re.search(rf':{key}="([^"]+)"', xml_str)
        if m:
            out[key] = m.group(1).strip()

    actions = re.findall(r'stEvt:action="([^"]+)"', xml_str)
    whens = re.findall(r'stEvt:when="([^"]+)"', xml_str)
    agents = re.findall(r'stEvt:softwareAgent="([^"]+)"', xml_str)
    if actions:
        out["History"] = [
            {
                "action": act,
                "when": whens[idx] if idx < len(whens) else None,
                "softwareAgent": agents[idx] if idx < len(agents) else None,
            }
            for idx, act in enumerate(actions)
        ]
    if "DerivedFrom" in xml_str:
        out["DerivedFrom"] = True
    return out


class MetadataPlugin(BasePlugin):
    """Implements MET-01 through MET-14 with ExifTool stay_open pool & native fallback."""

    spec = PluginSpec(
        id="l1_metadata",
        version="1.0.0",
        stage=1,
        rules_covered=[f"MET-{i:02d}" for i in range(1, 15)],
        requires=["validated_file"],
        provides=["metadata_summary", "history_events"],
        applicable_if="supported_file",
        trigger="always",
        cost_class="low",
    )

    def run(self, ctx: JobContext) -> None:
        t0 = time.perf_counter()
        raw_tags: Dict[str, Any] = {}
        tool_used = "native_python"

        et_data = _EXIFTOOL_POOL.extract(ctx.original_path, timeout=ctx.settings.subprocess_timeout_sec)
        if et_data is not None:
            raw_tags = et_data
            tool_used = "exiftool_stay_open"
            ctx.tools_versions["exiftool"] = str(et_data.get("ExifTool:ExifToolVersion", "installed"))
        else:
            raw_tags = self._native_extract(ctx)
            ctx.tools_versions["metadata_parser"] = "pillow+pypdf+xmp_native"

        xmp_data = _extract_xmp_raw(ctx.raw_bytes)
        if xmp_data:
            raw_tags["_xmp"] = xmp_data

        ctx.metadata = raw_tags
        has_exif = bool(raw_tags.get("_exif_present") or any("EXIF" in k or "IFD" in k for k in raw_tags))
        ctx.shared_features["metadata_summary"] = {
            "tool": tool_used,
            "tag_count": len(raw_tags),
            "has_exif": has_exif,
            "has_xmp": bool(xmp_data),
        }

        self.emit(ctx, "MET-01", RuleStatus.CLEAR if has_exif else RuleStatus.INSUFFICIENT, reason="exif_extracted" if has_exif else "exif_absent_neutral", raw_value={"has_exif": has_exif, "tool": tool_used})
        unknown_tags = [k for k in raw_tags if "Unknown" in k or "Warning" in k]
        self.emit(ctx, "MET-02", RuleStatus.OBSERVED if unknown_tags else RuleStatus.CLEAR, raw_value=unknown_tags[:20])
        self.emit(ctx, "MET-03", RuleStatus.CLEAR if xmp_data else RuleStatus.INSUFFICIENT, raw_value=list(xmp_data.keys()))

        make = self._find_tag(raw_tags, ("Make", "IFD0:Make"))
        model = self._find_tag(raw_tags, ("Model", "IFD0:Model"))
        lens = self._find_tag(raw_tags, ("LensModel", "ExifIFD:LensModel"))
        has_camera = bool(make or model)
        ctx.shared_features["claimed_device"] = f"{make or ''} {model or ''}".strip() or None
        if has_camera:
            ctx.triggers.add("camera_claim")
        self.emit(ctx, "MET-04", RuleStatus.CLEAR if has_camera else RuleStatus.INSUFFICIENT, raw_value={"make": make, "model": model, "lens": lens})

        software = self._find_tag(raw_tags, ("Software", "CreatorTool", "Creator", "Producer", "XMP:CreatorTool")) or xmp_data.get("CreatorTool") or xmp_data.get("Producer")
        ctx.shared_features["claimed_software"] = software
        sw_lower = str(software or "").lower()
        is_editor = any(h in sw_lower for h in _EDIT_SOFTWARE_HINTS)
        is_scanner = any(h in sw_lower for h in _SCAN_APP_HINTS)
        if is_editor:
            ctx.triggers.add("editing_software_claimed")
        if is_scanner:
            ctx.triggers.add("scanner_app_claimed")
        if software:
            ctx.history_events.append(HistoryEvent(action="software_claim", software=str(software), source="metadata", trust=HistoryTrust.RECORDED))
        self.emit(ctx, "MET-05", RuleStatus.OBSERVED if is_editor else (RuleStatus.CLEAR if software else RuleStatus.INSUFFICIENT), raw_value={"software": software, "is_editor": is_editor, "is_scanner_app": is_scanner}, alternative="legitimate_export_or_scan_app" if is_editor else None)

        dates = {
            "CreateDate": self._find_tag(raw_tags, ("CreateDate", "DateTimeDigitized", "CreationDate")) or xmp_data.get("CreateDate"),
            "DateTimeOriginal": self._find_tag(raw_tags, ("DateTimeOriginal",)),
            "ModifyDate": self._find_tag(raw_tags, ("ModifyDate", "DateTime", "ModDate")) or xmp_data.get("ModifyDate"),
            "MetadataDate": xmp_data.get("MetadataDate"),
        }
        non_empty_dates = {k: v for k, v in dates.items() if v}
        tz_offset = self._find_tag(raw_tags, ("OffsetTime", "OffsetTimeOriginal", "TimeZone"))
        for k, v in non_empty_dates.items():
            ctx.history_events.append(HistoryEvent(action=k, raw_timestamp=str(v), timezone=str(tz_offset) if tz_offset else None, source="metadata", trust=HistoryTrust.RECORDED))
        self.emit(ctx, "MET-06", RuleStatus.CLEAR if non_empty_dates else RuleStatus.INSUFFICIENT, raw_value=non_empty_dates)
        self.emit(ctx, "MET-07", RuleStatus.CLEAR if tz_offset else RuleStatus.INSUFFICIENT, raw_value={"timezone": tz_offset})

        has_gps = any("GPS" in k for k in raw_tags)
        if not ctx.settings.allow_gps_extraction:
            self.emit(ctx, "MET-08", RuleStatus.NOT_APPLICABLE, reason="gps_extraction_disabled_by_policy")
        else:
            self.emit(ctx, "MET-08", RuleStatus.CLEAR if has_gps else RuleStatus.INSUFFICIENT, raw_value={"present": has_gps})

        icc_present = bool(raw_tags.get("_icc_present") or any("ICC" in k for k in raw_tags))
        color_space = raw_tags.get("_color_mode") or self._find_tag(raw_tags, ("ColorSpace",))
        self.emit(ctx, "MET-09", RuleStatus.CLEAR, raw_value={"icc_present": icc_present, "color_space": color_space})

        orientation = self._find_tag(raw_tags, ("Orientation",))
        exif_w = self._find_tag(raw_tags, ("ExifImageWidth", "ImageWidth"))
        exif_h = self._find_tag(raw_tags, ("ExifImageHeight", "ImageHeight"))
        ctx.shared_features["exif_dimensions"] = (exif_w, exif_h)
        ctx.shared_features["exif_orientation"] = orientation
        self.emit(ctx, "MET-10", RuleStatus.CLEAR if (orientation or exif_w) else RuleStatus.INSUFFICIENT, raw_value={"orientation": orientation, "exif_w": exif_w, "exif_h": exif_h})

        has_thumb = bool(raw_tags.get("_has_thumbnail") or "ThumbnailImage" in raw_tags)
        ctx.shared_features["has_thumbnail"] = has_thumb
        self.emit(ctx, "MET-11", RuleStatus.CLEAR if has_thumb else RuleStatus.INSUFFICIENT, raw_value={"has_thumbnail": has_thumb})

        xmp_hist = xmp_data.get("History", [])
        for ev in xmp_hist:
            ctx.history_events.append(HistoryEvent(action=str(ev.get("action", "edited")), software=ev.get("softwareAgent"), raw_timestamp=ev.get("when"), source="xmp_history", trust=HistoryTrust.RECORDED))
        self.emit(ctx, "MET-12", RuleStatus.OBSERVED if len(xmp_hist) > 1 else (RuleStatus.CLEAR if xmp_hist else RuleStatus.INSUFFICIENT), raw_value={"events_count": len(xmp_hist)})

        doc_ids = {k: xmp_data.get(k) for k in ("DocumentID", "OriginalDocumentID", "InstanceID", "DerivedFrom") if xmp_data.get(k)}
        id_mismatch = bool(doc_ids.get("DocumentID") and doc_ids.get("OriginalDocumentID") and doc_ids["DocumentID"] != doc_ids["OriginalDocumentID"])
        self.emit(ctx, "MET-13", RuleStatus.OBSERVED if id_mismatch else (RuleStatus.CLEAR if doc_ids else RuleStatus.INSUFFICIENT), raw_value=doc_ids)

        all_text_vals = " ".join(str(v).lower() for v in raw_tags.values())
        ai_hits = [h for h in _AI_GENERATOR_HINTS if h in all_text_vals]
        if ai_hits:
            ctx.triggers.add("ai_generator_hint")
        self.emit(ctx, "MET-14", RuleStatus.OBSERVED if ai_hits else RuleStatus.CLEAR, raw_value={"hits": ai_hits}, duration_ms=(time.perf_counter() - t0) * 1000.0)
        ctx.shared_features["history_events"] = ctx.history_events

    def _native_extract(self, ctx: JobContext) -> Dict[str, Any]:
        tags: Dict[str, Any] = {}
        if ctx.mime_type == "application/pdf":
            try:
                reader = pypdf.PdfReader(io.BytesIO(ctx.raw_bytes), strict=False)
                meta = reader.metadata or {}
                for k, v in meta.items():
                    if v:
                        clean_k = str(k).lstrip("/")
                        tags[f"PDF:{clean_k}"] = str(v)
                        tags[clean_k] = str(v)
            except Exception as exc:
                tags["Warning"] = f"pdf_meta_err:{type(exc).__name__}"
        else:
            try:
                with Image.open(io.BytesIO(ctx.raw_bytes)) as img:
                    tags["_color_mode"] = img.mode
                    tags["_icc_present"] = "icc_profile" in img.info
                    for k, v in img.info.items():
                        if isinstance(v, (str, int, float)):
                            tags[f"Info:{k}"] = v
                    exif = img.getexif()
                    if exif and len(exif) > 0:
                        tags["_exif_present"] = True
                        for tag_id, val in exif.items():
                            name = ExifTags.TAGS.get(tag_id, f"Unknown_{tag_id}")
                            tags[str(name)] = str(val)[:256]
                    if ctx.mime_type == "image/jpeg" and ctx.raw_bytes.count(b"\xff\xd8\xff") > 1:
                        tags["_has_thumbnail"] = True
            except Exception as exc:
                tags["Warning"] = f"img_meta_err:{type(exc).__name__}"
        return tags

    @staticmethod
    def _find_tag(tags: Dict[str, Any], names: tuple[str, ...]) -> Optional[Any]:
        for name in names:
            if name in tags and tags[name]:
                return tags[name]
            for k, v in tags.items():
                if k.endswith(f":{name}") and v:
                    return v
        return None
