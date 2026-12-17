# Architecture Overview — Medical Document & Image Forensics Platform

## 1. Core Architectural Guarantees
- **1 File = 1 Job**: Every analysis is strictly isolated to the uploaded file. Zero external network lookups, zero QR URL fetching, zero cross-case or cross-user comparisons, and zero legal/fraud/insurance decisions.
- **Two Independent Verdict Axes**:
  - `origin`: `verified_capture | consistent_with_capture | processed | unknown` + `capture_path` (`camera_photo | scan | screenshot | screen_recapture | print_recapture | digital_native | unknown`) + history events (`recorded | verified | inferred | unknown`). Naive timestamps are never forced to UTC.
  - `content`: `localized_change | suspicious | no_evidence | inconclusive`, with `probability: null` unless a calibrated pilot model is explicitly enabled.
- **Strict L6 Exclusion**: All 7 out-of-scope L6 rules (`NOI-04`, `SIG-15`, `CRS-13`, `CRS-14`, `CRS-15`, `CRS-18`, `CRS-20`) are disabled at catalog load time and rejected by the DAG validator if any plugin attempts to declare them.

## 2. Pipeline Stages (L0 → L7, 397 Catalog Rules)
| Stage | Rules | Active | Role |
|---|---:|---:|---|
| L0 | 7 | 7 | Safe ingestion, magic-byte sniffing, SHA-256, decompression-bomb guard, EXIF orientation normalization (`ING-01..07`) |
| L1 | 34 | 34 | Metadata (`MET-01..14`), Provenance/C2PA/Signatures (`PRV-01..04`), PDF structure & hidden/incremental layers (`PDF-01..16`) |
| L2 | 36 | 36 | Shared raster maps, tile sharpness, pixel/histogram/noise base, native JPEG stream (`RES-01..06`, `PIX-01..15`, `JPG-01..02`, `HST-01..10`, `NOI-01..03`) |
| L3 | 66 | 66 | Dual-engine/offline OCR & ROI (`OCR-01..09`), Typography & exact `FNT-04` skeleton/MAD stroke width (`FNT-01..20`), Glyphs (`GLY-01..14`), Persian/Arabic numerals (`FAR-01..15`), Geometry (`GEO-01..08`) |
| L4 | 202 | 202 | Deep binary/PDF revision reconstruction & render diff (`BIN`, `REV`, `RND`), Deep image forensics (`RES`, `JPG`, `CLR`, `BND`, `ERP`, `CPM`, `SIG`), Physical/Frequency/Statistics/Recapture (`PRT`, `THR`, `LGT`, `OPT`, `FRQ`, `STA`, `REC`), Cross-evidence (`CRS`) |
| L5 | 30 | 30 | Specialized noise/CFA (`NOI-05..12`), Advanced statistics (`STA-17..20`), AI/inpainting cues (`AIM-01..08`), Device consistency (`DEV-01..10`) |
| L6 | 7 | **0** | Permanently disabled (`NOI-04`, `SIG-15`, `CRS-13`, `CRS-14`, `CRS-15`, `CRS-18`, `CRS-20`) |
| L7 | 15 | 15 | Mandatory anti-false-positive decision policy & version stamping (`QLT-01..15`) |

## 3. Data & Storage Isolation
- **Object Store**: `originals/` (immutable, read-only after write), `derivatives/` (rendered pages, ELA/heatmap overlays, diff maps), `quarantine/` (corrupted or oversized files).
- **Relational Schema**: `jobs`, `outbox`, `artifacts`, `pages`, `features`, `rule_runs`, `findings`, `reports`, `versions`.
- **Queue Isolation**: Celery queues `decode`, `pdf`, `cpu`, `gpu`, `dlq` with `acks_late=True` and payloads carrying only `job_id` (no PII or raw file bytes).
