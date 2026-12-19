"""Modern Executive Persian RTL Forensic Dashboard (v6).

Shared single-page web application served by both Django 5 (`webapp.forensics_web`)
and FastAPI (`docforensics.api.app`). Features:
- Zero emojis (custom crisp inline SVG icons only)
- Full Persian RTL typography (Vazirmatn + offline fallback) & Persian numerals (۰–۹)
- Dark / Light theme switch
- Animated SVG radial suspicion gauge (۰٪–۱۰۰٪) with explicit basis
- Interactive multi-page canvas with transparent suspicious-only RGBA heatmap
  AND high-contrast outline boxes + numbered Persian callouts strictly around suspicious areas
- Persian 397-rule explorer, violated-rules cards, case history, expert review & print layout
"""

from __future__ import annotations

_DASHBOARD_TEMPLATE = r"""<!DOCTYPE html>
<html lang="fa" dir="rtl" data-theme="dark">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>سامانه تحلیل اصالت و جرم‌شناسی اسناد درمانی | MedForensics v8.3</title>
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Vazirmatn:wght@300;400;500;600;700;800;900&display=swap" rel="stylesheet" />
<style>
  :root {
    --font-fa: "Vazirmatn", "IRANSans", "Segoe UI", Tahoma, sans-serif;
    --bg: #0b1120;
    --bg-elev: #111827;
    --bg-card: #151f32;
    --bg-soft: #1c2840;
    --border: rgba(148, 163, 184, 0.16);
    --border-strong: rgba(148, 163, 184, 0.28);
    --text: #f1f5f9;
    --text-muted: #94a3b8;
    --text-subtle: #64748b;
    --primary: #38bdf8;
    --primary-bg: rgba(56, 189, 248, 0.12);
    --success: #10b981;
    --success-bg: rgba(16, 185, 129, 0.14);
    --warning: #f59e0b;
    --warning-bg: rgba(245, 158, 11, 0.14);
    --danger: #f43f5e;
    --danger-bg: rgba(244, 63, 94, 0.16);
    --purple: #a78bfa;
    --shadow: 0 12px 32px rgba(2, 6, 23, 0.45);
    --radius: 16px;
    --radius-sm: 10px;
  }
  [data-theme="light"] {
    --bg: #f1f5f9;
    --bg-elev: #ffffff;
    --bg-card: #ffffff;
    --bg-soft: #f8fafc;
    --border: rgba(15, 23, 42, 0.10);
    --border-strong: rgba(15, 23, 42, 0.20);
    --text: #0f172a;
    --text-muted: #475569;
    --text-subtle: #64748b;
    --primary: #0284c7;
    --primary-bg: rgba(2, 132, 199, 0.10);
    --success: #059669;
    --success-bg: rgba(5, 150, 105, 0.12);
    --warning: #d97706;
    --warning-bg: rgba(217, 119, 6, 0.12);
    --danger: #e11d48;
    --danger-bg: rgba(225, 29, 72, 0.12);
    --purple: #7c3aed;
    --shadow: 0 8px 24px rgba(15, 23, 42, 0.08);
  }

  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body {
    font-family: var(--font-fa);
    background: var(--bg);
    color: var(--text);
    min-height: 100vh;
    line-height: 1.65;
    -webkit-font-smoothing: antialiased;
  }
  button, input, select, textarea { font-family: inherit; color: inherit; }

  /* Top Navigation */
  .topbar {
    position: sticky; top: 0; z-index: 40;
    background: color-mix(in srgb, var(--bg-elev) 88%, transparent);
    backdrop-filter: blur(14px);
    border-bottom: 1px solid var(--border);
    padding: 12px 24px;
    display: flex; align-items: center; justify-content: space-between; gap: 16px;
  }
  .brand { display: flex; align-items: center; gap: 12px; }
  .brand-logo {
    width: 40px; height: 40px; border-radius: 12px;
    background: linear-gradient(135deg, #0284c7, #6366f1);
    display: grid; place-items: center; color: #fff;
    box-shadow: 0 6px 18px rgba(56, 189, 248, 0.25);
    flex-shrink: 0;
  }
  .brand-title { font-size: 1.05rem; font-weight: 800; letter-spacing: -0.01em; }
  .brand-sub { font-size: 0.76rem; color: var(--text-muted); }
  .topbar-actions { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .pill-badge {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 6px 12px; border-radius: 999px;
    background: var(--bg-soft); border: 1px solid var(--border);
    font-size: 0.78rem; font-weight: 600; color: var(--text-muted);
  }
  .dot-live {
    width: 8px; height: 8px; border-radius: 50%;
    background: var(--success); box-shadow: 0 0 8px var(--success);
  }
  .btn {
    display: inline-flex; align-items: center; justify-content: center; gap: 7px;
    padding: 8px 14px; border-radius: var(--radius-sm);
    border: 1px solid var(--border); background: var(--bg-card);
    color: var(--text); font-size: 0.84rem; font-weight: 600;
    cursor: pointer; transition: all .18s ease;
  }
  .btn:hover { border-color: var(--primary); background: var(--bg-soft); }
  .btn-primary {
    background: linear-gradient(135deg, #0284c7, #4f46e5);
    border-color: transparent; color: #fff;
  }
  .btn-primary:hover { filter: brightness(1.08); background: linear-gradient(135deg, #0284c7, #4f46e5); }
  .btn-sm { padding: 5px 10px; font-size: 0.78rem; }
  .btn-active { background: var(--primary-bg); border-color: var(--primary); color: var(--primary); }

  /* Main Shell */
  .shell {
    max-width: 1520px; margin: 0 auto;
    padding: 20px 24px 48px;
    display: grid; grid-template-columns: 320px minmax(0, 1fr); gap: 20px;
    align-items: start;
  }
  @media (max-width: 1120px) {
    .shell { grid-template-columns: 1fr; }
  }

  .card {
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    box-shadow: var(--shadow);
  }
  .card-pad { padding: 18px; }
  .card-head {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 14px 18px; border-bottom: 1px solid var(--border);
  }
  .card-title {
    display: flex; align-items: center; gap: 8px;
    font-size: 0.94rem; font-weight: 700;
  }

  /* Sidebar: Upload & History */
  .sidebar { display: flex; flex-direction: column; gap: 18px; }
  .dropzone {
    border: 2px dashed var(--border-strong);
    border-radius: 14px;
    padding: 24px 16px;
    text-align: center;
    background: var(--bg-soft);
    cursor: pointer;
    transition: all .2s ease;
  }
  .dropzone:hover, .dropzone.dragover {
    border-color: var(--primary);
    background: var(--primary-bg);
  }
  .dropzone-icon {
    width: 48px; height: 48px; margin: 0 auto 10px;
    border-radius: 14px; background: var(--primary-bg); color: var(--primary);
    display: grid; place-items: center;
  }
  .dropzone h3 { font-size: 0.92rem; font-weight: 700; margin-bottom: 4px; }
  .dropzone p { font-size: 0.78rem; color: var(--text-muted); }
  .progress-wrap {
    margin-top: 12px; display: none;
  }
  .progress-wrap.show { display: block; }
  .progress-bar {
    height: 7px; border-radius: 999px; background: var(--bg);
    overflow: hidden; border: 1px solid var(--border);
  }
  .progress-fill {
    height: 100%; width: 35%; border-radius: 999px;
    background: linear-gradient(90deg, #38bdf8, #6366f1);
    animation: slideProgress 1.2s ease-in-out infinite;
  }
  @keyframes slideProgress {
    0% { transform: translateX(120%); }
    100% { transform: translateX(-220%); }
  }
  .progress-label { font-size: 0.76rem; color: var(--primary); margin-top: 6px; text-align: center; font-weight: 600; }

  .history-list {
    max-height: 460px; overflow-y: auto;
    display: flex; flex-direction: column; gap: 8px; padding: 12px;
  }
  .history-item {
    padding: 10px 12px; border-radius: 12px;
    background: var(--bg-soft); border: 1px solid var(--border);
    cursor: pointer; transition: all .15s ease;
    display: flex; flex-direction: column; gap: 6px;
  }
  .history-item:hover, .history-item.active {
    border-color: var(--primary);
    background: var(--primary-bg);
  }
  .history-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .history-id { font-size: 0.8rem; font-weight: 700; direction: ltr; font-family: ui-monospace, monospace; }
  .history-meta { font-size: 0.73rem; color: var(--text-muted); }

  /* Status Pills */
  .tag {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 3px 9px; border-radius: 999px;
    font-size: 0.73rem; font-weight: 700; white-space: nowrap;
  }
  .tag-danger { background: var(--danger-bg); color: var(--danger); border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); }
  .tag-warning { background: var(--warning-bg); color: var(--warning); border: 1px solid color-mix(in srgb, var(--warning) 35%, transparent); }
  .tag-success { background: var(--success-bg); color: var(--success); border: 1px solid color-mix(in srgb, var(--success) 35%, transparent); }
  .tag-neutral { background: var(--bg-soft); color: var(--text-muted); border: 1px solid var(--border); }
  .tag-primary { background: var(--primary-bg); color: var(--primary); border: 1px solid color-mix(in srgb, var(--primary) 35%, transparent); }

  /* Main Workspace */
  .main { display: flex; flex-direction: column; gap: 18px; }

  /* Empty Hero */
  .empty-state {
    padding: 56px 28px; text-align: center;
    display: flex; flex-direction: column; align-items: center; gap: 14px;
  }
  .empty-icon {
    width: 68px; height: 68px; border-radius: 20px;
    background: var(--primary-bg); color: var(--primary);
    display: grid; place-items: center;
  }
  .empty-state h2 { font-size: 1.25rem; font-weight: 800; }
  .empty-state p { max-width: 560px; font-size: 0.9rem; color: var(--text-muted); }
  .feature-grid {
    margin-top: 10px; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; width: 100%; max-width: 780px;
  }
  @media (max-width: 720px) { .feature-grid { grid-template-columns: 1fr; } }
  .feature-box {
    padding: 14px; border-radius: 12px; background: var(--bg-soft); border: 1px solid var(--border); text-align: right;
  }
  .feature-box h4 { font-size: 0.85rem; font-weight: 700; margin-bottom: 4px; color: var(--text); }
  .feature-box p { font-size: 0.76rem; color: var(--text-muted); }

  /* Report Executive Banner + Radial Gauge */
  .exec-grid {
    display: grid; grid-template-columns: 230px minmax(0, 1fr); gap: 20px; align-items: center;
  }
  @media (max-width: 780px) { .exec-grid { grid-template-columns: 1fr; } }
  .gauge-box {
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    padding: 14px; border-radius: 14px; background: var(--bg-soft); border: 1px solid var(--border);
  }
  .gauge-svg { width: 158px; height: 158px; }
  .gauge-track { fill: none; stroke: var(--border-strong); stroke-width: 11; }
  .gauge-fill {
    fill: none; stroke-width: 11; stroke-linecap: round;
    transform: rotate(-90deg); transform-origin: 50% 50%;
    transition: stroke-dashoffset .75s cubic-bezier(.22, 1, .36, 1), stroke .3s ease;
  }
  .gauge-val { font-size: 1.85rem; font-weight: 900; fill: var(--text); }
  .gauge-sub { font-size: 0.7rem; font-weight: 600; fill: var(--text-muted); }
  .gauge-basis { font-size: 0.72rem; color: var(--text-muted); margin-top: 6px; text-align: center; }

  .exec-text h2 { font-size: 1.15rem; font-weight: 800; margin-bottom: 8px; }
  .exec-text p { font-size: 0.9rem; color: var(--text-muted); margin-bottom: 12px; }
  .exec-meta-row { display: flex; flex-wrap: wrap; gap: 8px; }

  /* 4 Independent Axis KPI Cards */
  .axes-grid {
    display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px;
  }
  @media (max-width: 980px) { .axes-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  @media (max-width: 560px) { .axes-grid { grid-template-columns: 1fr; } }
  .axis-card {
    padding: 14px 16px; border-radius: 14px;
    background: var(--bg-card); border: 1px solid var(--border);
    display: flex; flex-direction: column; gap: 6px;
  }
  .axis-label {
    font-size: 0.74rem; color: var(--text-muted); font-weight: 600;
    display: flex; align-items: center; gap: 6px;
  }
  .axis-value { font-size: 0.9rem; font-weight: 800; color: var(--text); }
  .axis-note { font-size: 0.74rem; color: var(--text-subtle); }

  /* Interactive Document Viewer + Findings Split */
  .viewer-split {
    display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(320px, 0.95fr); gap: 18px; align-items: start;
  }
  @media (max-width: 1240px) { .viewer-split { grid-template-columns: 1fr; } }

  .viewer-toolbar {
    padding: 10px 14px; border-bottom: 1px solid var(--border);
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px;
    background: var(--bg-soft); border-radius: var(--radius) var(--radius) 0 0;
  }
  .toolbar-group { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .range-wrap { display: inline-flex; align-items: center; gap: 6px; font-size: 0.76rem; color: var(--text-muted); }
  .range-wrap input[type="range"] { width: 88px; accent-color: var(--danger); }

  .canvas-viewport {
    position: relative;
    background: repeating-conic-gradient(rgba(148,163,184,0.06) 0% 25%, transparent 0% 50%) 50% / 20px 20px;
    min-height: 440px; max-height: 760px;
    overflow: auto;
    display: flex; align-items: flex-start; justify-content: center;
    padding: 20px;
    border-radius: 0 0 var(--radius) var(--radius);
  }
  .doc-stage {
    position: relative;
    display: inline-block;
    transform-origin: top center;
    transition: transform .18s ease;
    box-shadow: 0 18px 44px rgba(0, 0, 0, 0.42);
    border-radius: 6px;
    overflow: visible;
    background: #fff;
  }
  .doc-img {
    display: block; max-width: 100%; height: auto; border-radius: 6px; user-select: none;
  }
  .heatmap-img {
    position: absolute; inset: 0; width: 100%; height: 100%;
    pointer-events: none; border-radius: 6px;
    mix-blend-mode: multiply;
    transition: opacity .15s ease;
  }
  [data-theme="dark"] .heatmap-img { mix-blend-mode: normal; }
  .bbox-layer {
    position: absolute; inset: 0; width: 100%; height: 100%;
    pointer-events: none;
  }
  .suspect-box {
    position: absolute;
    border: 2.5px solid #f43f5e;
    border-radius: 6px;
    box-shadow: 0 0 0 2px rgba(255, 255, 255, 0.85), 0 0 18px rgba(244, 63, 94, 0.72);
    background: rgba(244, 63, 94, 0.08);
    pointer-events: auto;
    cursor: pointer;
    transition: all .2s ease;
  }
  .suspect-box:hover, .suspect-box.focused {
    border-color: #fbbf24;
    border-width: 3px;
    box-shadow: 0 0 0 3px rgba(251, 191, 36, 0.9), 0 0 28px rgba(244, 63, 94, 0.95);
    background: rgba(244, 63, 94, 0.16);
    z-index: 10;
  }
  .suspect-label {
    position: absolute; top: -26px; right: -2px;
    background: #e11d48; color: #fff;
    padding: 2px 8px; border-radius: 6px;
    font-size: 0.71rem; font-weight: 800; white-space: nowrap;
    box-shadow: 0 4px 12px rgba(225, 29, 72, 0.45);
  }
  .page-pills {
    padding: 10px 14px; border-top: 1px solid var(--border);
    display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
  }

  /* Right Panel Tabs */
  .tabs {
    display: flex; gap: 4px; padding: 10px 14px;
    border-bottom: 1px solid var(--border);
    overflow-x: auto;
  }
  .tab-btn {
    padding: 7px 12px; border-radius: 9px; border: 1px solid transparent;
    background: transparent; color: var(--text-muted);
    font-size: 0.81rem; font-weight: 700; cursor: pointer; white-space: nowrap;
    display: inline-flex; align-items: center; gap: 6px;
  }
  .tab-btn.active {
    background: var(--primary-bg); color: var(--primary); border-color: color-mix(in srgb, var(--primary) 30%, transparent);
  }
  .tab-panel { display: none; padding: 16px; max-height: 700px; overflow-y: auto; }
  .tab-panel.active { display: block; }

  /* Finding Cards */
  .finding-card {
    padding: 14px; border-radius: 13px;
    background: var(--bg-soft); border: 1px solid var(--border);
    border-right: 4px solid var(--danger);
    margin-bottom: 12px; cursor: pointer; transition: all .18s ease;
  }
  .finding-card:hover, .finding-card.focused {
    border-color: var(--danger);
    background: color-mix(in srgb, var(--danger-bg) 45%, var(--bg-soft));
    transform: translateY(-1px);
  }
  .finding-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; margin-bottom: 8px; }
  .finding-title { font-size: 0.9rem; font-weight: 800; color: var(--text); }
  .finding-desc { font-size: 0.82rem; color: var(--text-muted); margin-bottom: 10px; line-height: 1.75; }
  .finding-alt {
    font-size: 0.76rem; color: var(--text-subtle);
    padding: 8px 10px; border-radius: 8px; background: var(--bg-card); border: 1px solid var(--border);
  }
  .code-pill {
    font-family: ui-monospace, monospace; direction: ltr;
    padding: 2px 7px; border-radius: 6px; font-size: 0.74rem; font-weight: 700;
    background: var(--bg-card); border: 1px solid var(--border); color: var(--primary);
  }

  /* Rules Explorer */
  .filter-bar { display: flex; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }
  .input {
    flex: 1; min-width: 140px;
    padding: 8px 12px; border-radius: 9px;
    background: var(--bg-soft); border: 1px solid var(--border);
    font-size: 0.82rem; outline: none;
  }
  .input:focus { border-color: var(--primary); }
  .rule-row {
    padding: 10px 12px; border-radius: 10px;
    background: var(--bg-soft); border: 1px solid var(--border);
    margin-bottom: 8px;
  }
  .rule-row-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 4px; }
  .rule-row-title { font-size: 0.83rem; font-weight: 700; }
  .rule-row-desc { font-size: 0.76rem; color: var(--text-muted); }

  /* Review Form */
  .review-form { display: flex; flex-direction: column; gap: 12px; }
  .review-options { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
  @media (max-width: 600px) { .review-options { grid-template-columns: 1fr; } }
  .review-opt {
    padding: 10px; border-radius: 10px; border: 1px solid var(--border);
    background: var(--bg-soft); text-align: center; cursor: pointer;
    font-size: 0.8rem; font-weight: 700;
  }
  .review-opt.selected { border-color: var(--primary); background: var(--primary-bg); color: var(--primary); }
  textarea.input { min-height: 92px; resize: vertical; }

  .toast {
    position: fixed; bottom: 22px; left: 22px; z-index: 60;
    padding: 12px 18px; border-radius: 12px;
    background: var(--bg-elev); border: 1px solid var(--primary);
    box-shadow: var(--shadow); font-size: 0.84rem; font-weight: 600;
    display: none;
  }
  .toast.show { display: block; }

  @media print {
    .topbar-actions, .sidebar, .viewer-toolbar, .tabs, #tab-review, .toast { display: none !important; }
    .shell, .viewer-split { grid-template-columns: 1fr !important; }
    body { background: #fff; color: #000; }
    .card { box-shadow: none; border: 1px solid #cbd5e1; }
  }

  .pillars-strip {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 10px;
  }
  .pillar-chip {
    display: flex; align-items: center; gap: 8px;
    padding: 10px 12px; border-radius: 12px;
    background: var(--bg-card); border: 1px solid var(--border);
    font-size: 0.78rem; font-weight: 600; color: var(--text-muted);
    transition: transform .18s ease, border-color .18s ease;
  }
  .pillar-chip:hover { transform: translateY(-1px); border-color: var(--primary); }
  .pillar-dot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
  .pillar-dot.ok { background: var(--success); box-shadow: 0 0 8px rgba(16,185,129,.45); }
  .pillar-dot.muted { background: var(--text-subtle); }
  .card { transition: border-color .2s ease, box-shadow .2s ease; }
  .card:hover { border-color: var(--border-strong); }

</style>
</head>
<body>

<header class="topbar">
  <div class="brand">
    <div class="brand-logo" aria-hidden="true">
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
        <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>
        <circle cx="12" cy="11" r="3"/>
      </svg>
    </div>
    <div>
      <div class="brand-title">سامانه تحلیل اصالت و جرم‌شناسی اسناد درمانی | MedForensics v8.3</div>
      <div class="brand-sub">تحلیل چندلایه اصالت مدارک پزشکی (۴۴۵ قانون و زیرقانون مستقل + مکان‌یابی بصری بدون وابستگی به OCR)</div>
    </div>
  </div>
  <div class="topbar-actions">
    <span class="pill-badge"><span class="dot-live"></span>__BACKEND_LABEL__</span>
    <span class="pill-badge" id="rulesCountBadge">۴۴۵ قانون و زیرقانون فعال</span>
    <button class="btn btn-sm" id="btnPrint" type="button">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="6 9 6 2 18 2 18 9"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/></svg>
      چاپ گزارش
    </button>
    <button class="btn btn-sm" id="btnTheme" type="button">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/></svg>
      تغییر پوسته
    </button>
  </div>
</header>

<div class="shell">
  <!-- Sidebar -->
  <aside class="sidebar">
    <section class="card card-pad">
      <div class="card-title" style="margin-bottom:12px;">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>
        بارگذاری سند برای بررسی
      </div>
      <div class="dropzone" id="dropzone">
        <div class="dropzone-icon">
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="12" y1="18" x2="12" y2="12"/><line x1="9" y1="15" x2="15" y2="15"/></svg>
        </div>
        <h3>فایل سند را اینجا بکشید یا کلیک کنید</h3>
        <p>پشتیبانی از PDF، JPG، PNG، TIFF و WEBP — اجرای کاملاً آفلاین</p>
        <input type="file" id="fileInput" accept=".pdf,.jpg,.jpeg,.png,.tif,.tiff,.webp" hidden />
      </div>
      <div class="progress-wrap" id="progressWrap">
        <div class="progress-bar"><div class="progress-fill"></div></div>
        <div class="progress-label" id="progressLabel">در حال اجرای تحلیل چندلایه جرم‌شناسی...</div>
      </div>
    </section>

    <section class="card">
      <div class="card-head">
        <div class="card-title">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
          پرونده‌های بررسی‌شده اخیر
        </div>
        <button class="btn btn-sm" id="btnRefreshJobs" type="button">بروزرسانی</button>
      </div>
      <div class="history-list" id="historyList">
        <div style="text-align:center;color:var(--text-subtle);font-size:0.8rem;padding:24px 8px;">هنوز پرونده‌ای ثبت نشده است.</div>
      </div>
    </section>
  </aside>

  <!-- Main Content -->
  <main class="main">
    <!-- Empty State -->
    <section class="card empty-state" id="emptyState">
      <div class="empty-icon">
        <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/></svg>
      </div>
      <h2>آماده بررسی تخصصی اسناد و مدارک پزشکی</h2>
      <p>یک رسید داروخانه، نسخه پزشکی، فاکتور بیمارستان یا فایل PDF بارگذاری کنید تا هسته جرم‌شناسی نسخه ۸.۳ نواحی مشکوک را با کادر دقیق، هیتمپ شفاف و گزارش کامل فارسی ۴۴۵ قانون و زیرقانون تحلیل کند.</p>
      <div class="feature-grid">
        <div class="feature-box">
          <h4>پوشانندگی پس‌زمینه، کروماتیک و تایپوگرافی</h4>
          <p>کشف مستطیل‌های پوشاننده هم‌رنگ کاغذ (ERP-03)، وصله خاکستری دیجیتال (BND-07) و اختلاف ضخامت قلم درون‌سطری (FNT-04).</p>
        </div>
        <div class="feature-box">
          <h4>برش هدفمند، هویت و تقویم بین‌صفحه‌ای</h4>
          <p>شناسایی بریدگی سربرگ و رسید بی‌نام (CRS-08)، اعتبارسنجی Mod-11 کد ملی (FAR-09) و تطبیق تقویم میلادی/شمسی بین صفحات (CRS-12).</p>
        </div>
        <div class="feature-box">
          <h4>ممیزی دارویی SIU + هیتمپ دقیق مشکوک</h4>
          <p>کشف تکرار فازی دارو و تداخل هم‌خانواده مانند دو SSRI (CRS-09) با هیتمپ شفاف و کادر شماره‌دار صرفاً روی نواحی مشکوک.</p>
        </div>
      </div>
    </section>

    <!-- Active Report View -->
    <div id="reportView" style="display:none;flex-direction:column;gap:18px;">
      <!-- Executive Summary + Radial Suspicion Gauge -->
      <section class="card card-pad">
        <div class="exec-grid">
          <div class="gauge-box">
            <svg class="gauge-svg" viewBox="0 0 140 140" aria-label="درصد مشکوک بودن">
              <circle class="gauge-track" cx="70" cy="70" r="56" />
              <circle class="gauge-fill" id="gaugeCircle" cx="70" cy="70" r="56" stroke="#10b981" stroke-dasharray="351.86" stroke-dashoffset="351.86" />
              <text class="gauge-val" id="gaugeText" x="70" y="72" text-anchor="middle">۰٪</text>
              <text class="gauge-sub" x="70" y="92" text-anchor="middle">شاخص مشکوک بودن</text>
            </svg>
            <div class="gauge-basis" id="gaugeBasis">شاخص تخمینی مبتنی بر شواهد</div>
          </div>
          <div class="exec-text">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
              <span class="tag tag-neutral" id="execJobTag">—</span>
              <span class="tag tag-primary" id="execPagesTag">—</span>
              <span class="tag tag-neutral" id="execRulesTag">—</span>
            </div>
            <h2 id="execHeadline">—</h2>
            <p id="execSummary">—</p>
            <div class="exec-meta-row" id="shadowNotesRow"></div>
          </div>
        </div>
      </section>

      <!-- 4 Independent Axes Cards -->
      <section class="axes-grid">
        <div class="axis-card">
          <div class="axis-label">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
            محور ۱: دستکاری محتوا
          </div>
          <div class="axis-value" id="axisContent">—</div>
          <div class="axis-note" id="axisContentCode">—</div>
        </div>
        <div class="axis-card">
          <div class="axis-label">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
            محور ۲: منشأ و اصالت فایل
          </div>
          <div class="axis-value" id="axisOrigin">—</div>
          <div class="axis-note" id="axisOriginCode">—</div>
        </div>
        <div class="axis-card">
          <div class="axis-label">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/></svg>
            مسیر ثبت سند
          </div>
          <div class="axis-value" id="axisCapture">—</div>
          <div class="axis-note" id="axisCaptureCode">—</div>
        </div>
        <div class="axis-card">
          <div class="axis-label">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
            محور ۳: قابلیت ارزیابی
          </div>
          <div class="axis-value" id="axisAssess">—</div>
          <div class="axis-note" id="axisAssessReasons">—</div>
        </div>
      </section>

      <!-- Active Forensic Modules Strip (v8.3) -->
      <section class="pillars-strip" aria-label="ماژول‌های فعال جرم‌شناسی">
        <div class="pillar-chip"><span class="pillar-dot ok"></span>پوشانندگی و کروماتیک (ERP-03 / BND-07)</div>
        <div class="pillar-chip"><span class="pillar-dot ok"></span>تایپوگرافی و ضخامت قلم (FNT-04)</div>
        <div class="pillar-chip"><span class="pillar-dot ok"></span>کد ملی Mod-11 و تقویم (FAR-09 / CRS-12)</div>
        <div class="pillar-chip"><span class="pillar-dot ok"></span>برش سربرگ و حذف هویت (CRS-08)</div>
        <div class="pillar-chip"><span class="pillar-dot ok"></span>ممیزی دارویی و SIU (CRS-09)</div>
        <div class="pillar-chip"><span class="pillar-dot muted"></span>بررسی قیمت (CRS-10): غیرفعال سیاستی</div>
      </section>

      <!-- Document Interactive Viewer + Persian Findings & 397 Rules Panel -->
      <section class="viewer-split">
        <!-- Left: Document Canvas with Suspicious-Only Heatmap & Outline Boxes -->
        <div class="card">
          <div class="viewer-toolbar">
            <div class="toolbar-group">
              <button class="btn btn-sm btn-active" id="btnToggleBoxes" type="button">کادر نواحی مشکوک</button>
              <button class="btn btn-sm btn-active" id="btnToggleHeatmap" type="button">هیتمپ مشکوک</button>
              <label class="range-wrap">
                شفافیت
                <input type="range" id="heatmapOpacity" min="0" max="100" value="78" />
              </label>
            </div>
            <div class="toolbar-group">
              <button class="btn btn-sm" id="btnZoomOut" type="button">کوچک‌نمایی</button>
              <span class="pill-badge" id="zoomLabel">۱۰۰٪</span>
              <button class="btn btn-sm" id="btnZoomIn" type="button">بزرگ‌نمایی</button>
              <button class="btn btn-sm" id="btnZoomReset" type="button">بازنشانی</button>
            </div>
          </div>

          <div class="canvas-viewport">
            <div class="doc-stage" id="docStage">
              <img class="doc-img" id="docImage" alt="پیش‌نمایش سند" />
              <img class="heatmap-img" id="heatmapImage" alt="هیتمپ نواحی مشکوک" style="display:none;opacity:0.78;" />
              <div class="bbox-layer" id="bboxLayer"></div>
            </div>
          </div>

          <div class="page-pills" id="pagePills"></div>
        </div>

        <!-- Right: Findings, Observed Rules, 397-Rule Explorer, Expert Review -->
        <div class="card">
          <div class="tabs">
            <button class="tab-btn active" data-tab="findings" type="button">یافته‌های مشکوک <span class="tag tag-danger" id="countFindings">۰</span></button>
            <button class="tab-btn" data-tab="observed" type="button">قوانین فعال‌شده <span class="tag tag-primary" id="countObserved">۰</span></button>
            <button class="tab-btn" data-tab="explorer" type="button">کاوشگر قوانین اجراشده (۴۴۵ قانون و زیرقانون)</button>
            <button class="tab-btn" data-tab="review" type="button">نظر کارشناس</button>
          </div>

          <div class="tab-panel active" id="tab-findings"></div>
          <div class="tab-panel" id="tab-observed"></div>

          <div class="tab-panel" id="tab-explorer">
            <div class="filter-bar">
              <input class="input" id="ruleSearch" placeholder="جستجوی کد یا عنوان قانون (مثلاً BND-07 یا فونت)..." />
              <select class="input" id="ruleStatusFilter" style="max-width:165px;">
                <option value="all">همه وضعیت‌ها</option>
                <option value="observed">فعال‌شده (مشاهده‌شده)</option>
                <option value="clear">سالم (پاک)</option>
                <option value="not_applicable">غیرمرتبط</option>
                <option value="disabled_by_policy">غیرفعال طبق سیاست</option>
              </select>
            </div>
            <div id="rulesExplorerList"></div>
          </div>

          <div class="tab-panel" id="tab-review">
            <form class="review-form" id="reviewForm">
              <div style="font-size:0.84rem;color:var(--text-muted);">نتیجه ارزیابی نهایی کارشناس بیمه برای ثبت در پرونده و کالیبراسیون پایلوت:</div>
              <div class="review-options">
                <div class="review-opt selected" data-verdict="confirmed_tampering">تایید دستکاری</div>
                <div class="review-opt" data-verdict="false_positive">خطای مثبت (سالم)</div>
                <div class="review-opt" data-verdict="needs_review">نیازمند بررسی بیشتر</div>
              </div>
              <textarea class="input" id="reviewNote" placeholder="توضیحات تکمیلی کارشناس (اختیاری)..."></textarea>
              <button class="btn btn-primary" type="submit">ثبت نظر کارشناس</button>
            </form>
            <div id="reviewHistory" style="margin-top:16px;"></div>
          </div>
        </div>
      </section>
    </div>
  </main>
</div>

<div class="toast" id="toast"></div>

<script>
(function() {
  const FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹";
  function toFa(val) {
    return String(val ?? "").replace(/\d/g, d => FA_DIGITS[Number(d)]);
  }
  function esc(str) {
    return String(str ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  }
  function showToast(msg) {
    const el = document.getElementById("toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(window.__toastTimer);
    window.__toastTimer = setTimeout(() => el.classList.remove("show"), 3600);
  }

  let currentJobId = null;
  let currentReport = null;
  let currentPage = 1;
  let zoom = 1.0;
  let showBoxes = true;
  let showHeatmap = true;
  let rulesCatalogMap = {};
  let selectedReviewVerdict = "confirmed_tampering";

  // Theme init
  const savedTheme = localStorage.getItem("medforensics_theme") || "dark";
  document.documentElement.setAttribute("data-theme", savedTheme);
  document.getElementById("btnTheme").addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("medforensics_theme", next);
  });
  document.getElementById("btnPrint").addEventListener("click", () => window.print());

  // Tabs
  document.querySelectorAll(".tab-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById("tab-" + btn.dataset.tab).classList.add("active");
    });
  });

  // Upload Drag & Drop
  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("fileInput");
  dropzone.addEventListener("click", () => fileInput.click());
  dropzone.addEventListener("dragover", e => { e.preventDefault(); dropzone.classList.add("dragover"); });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
  dropzone.addEventListener("drop", e => {
    e.preventDefault(); dropzone.classList.remove("dragover");
    if (e.dataTransfer.files.length) uploadFile(e.dataTransfer.files[0]);
  });
  fileInput.addEventListener("change", () => {
    if (fileInput.files.length) uploadFile(fileInput.files[0]);
    fileInput.value = "";
  });

  async function uploadFile(file) {
    const prog = document.getElementById("progressWrap");
    const label = document.getElementById("progressLabel");
    prog.classList.add("show");
    label.textContent = "در حال ارسال و تحلیل سند: " + file.name;
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await fetch("/v1/jobs", { method: "POST", body: fd });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "خطا در ارسال فایل");
      await loadJobs();
      await loadReport(data.job_id);
      showToast("تحلیل سند با موفقیت تکمیل شد.");
    } catch (err) {
      showToast("خطا: " + err.message);
    } finally {
      prog.classList.remove("show");
    }
  }

  async function loadRulesCatalog() {
    try {
      const res = await fetch("/v1/rules");
      if (!res.ok) return;
      const data = await res.json();
      document.getElementById("rulesCountBadge").textContent = toFa(data.total || 397) + " قانون فعال";
      rulesCatalogMap = {};
      (data.rules || []).forEach(r => { rulesCatalogMap[r.id] = r; });
    } catch (_) {}
  }

  function contentTag(content, sp) {
    if (content === "localized_change" || content === "suspicious" || sp >= 40) {
      return '<span class="tag tag-danger">مشکوک به دستکاری (' + toFa(Math.round(sp || 0)) + '٪)</span>';
    }
    if (content === "inconclusive") {
      return '<span class="tag tag-warning">نامشخص (' + toFa(Math.round(sp || 0)) + '٪)</span>';
    }
    return '<span class="tag tag-success">سالم (' + toFa(Math.round(sp || 0)) + '٪)</span>';
  }

  async function loadJobs() {
    try {
      const res = await fetch("/v1/jobs?limit=30");
      const data = await res.json();
      const box = document.getElementById("historyList");
      const jobs = data.jobs || [];
      if (!jobs.length) {
        box.innerHTML = '<div style="text-align:center;color:var(--text-subtle);font-size:0.8rem;padding:24px 8px;">هنوز پرونده‌ای ثبت نشده است.</div>';
        return;
      }
      box.innerHTML = jobs.map(j => `
        <div class="history-item ${j.job_id === currentJobId ? "active" : ""}" data-job="${esc(j.job_id)}">
          <div class="history-row">
            <span class="history-id">${esc(j.job_id)}</span>
            ${contentTag(j.content, j.suspicion_percent)}
          </div>
          <div class="history-row history-meta">
            <span>${toFa(j.pages || 1)} صفحه</span>
            <span>${esc(j.mime_type || "")}</span>
          </div>
        </div>
      `).join("");
      box.querySelectorAll(".history-item").forEach(item => {
        item.addEventListener("click", () => loadReport(item.dataset.job));
      });
    } catch (_) {}
  }

  async function loadReport(jobId) {
    currentJobId = jobId;
    currentPage = 1;
    zoom = 1.0;
    try {
      const res = await fetch(`/v1/jobs/${encodeURIComponent(jobId)}/report`);
      if (!res.ok) throw new Error("گزارش این پرونده هنوز آماده نیست");
      currentReport = await res.json();
      renderReport(currentReport);
      loadJobs();
      loadFeedback(jobId);
    } catch (err) {
      showToast("خطا در دریافت گزارش: " + err.message);
    }
  }

  function renderGauge(percent) {
    const p = Math.max(0, Math.min(100, Number(percent || 0)));
    const circ = 2 * Math.PI * 56;
    const offset = circ * (1 - p / 100);
    const circle = document.getElementById("gaugeCircle");
    const color = p >= 45 ? "#f43f5e" : (p >= 18 ? "#f59e0b" : "#10b981");
    circle.setAttribute("stroke", color);
    circle.style.strokeDashoffset = String(offset);
    document.getElementById("gaugeText").textContent = toFa(Math.round(p)) + "٪";
  }

  function renderReport(rep) {
    document.getElementById("emptyState").style.display = "none";
    document.getElementById("reportView").style.display = "flex";

    const ps = rep.persian_summary || {};
    const sp = rep.suspicion_percent ?? ps.suspicion_percent ?? 0;
    renderGauge(sp);
    document.getElementById("gaugeBasis").textContent = ps.suspicion_basis_fa || "شاخص تخمینی مبتنی بر شواهد";

    document.getElementById("execJobTag").textContent = "شناسه: " + rep.job_id;
    document.getElementById("execPagesTag").textContent = toFa((rep.pages || []).length || 1) + " صفحه";
    const cov = rep.coverage || {};
    document.getElementById("execRulesTag").textContent = toFa(cov.executed_rules || 0) + " از " + toFa(cov.total_catalog_rules || 397) + " قانون اجرا شد";

    document.getElementById("execHeadline").textContent = ps.headline_fa || "گزارش تحلیل سند";
    document.getElementById("execSummary").textContent = ps.executive_summary_fa || "";

    const shadowRow = document.getElementById("shadowNotesRow");
    shadowRow.innerHTML = (ps.shadow_notes_fa || []).map(n => `<span class="tag tag-warning">${esc(n)}</span>`).join("");

    // 4 Independent Axes
    document.getElementById("axisContent").textContent = ps.content_fa || rep.content;
    document.getElementById("axisContentCode").textContent = "کد وضعیت: " + rep.content;
    document.getElementById("axisOrigin").textContent = ps.origin_fa || rep.origin;
    document.getElementById("axisOriginCode").textContent = "کد منشأ: " + rep.origin;
    document.getElementById("axisCapture").textContent = ps.capture_fa || rep.capture_path;
    document.getElementById("axisCaptureCode").textContent = "مسیر: " + rep.capture_path;
    document.getElementById("axisAssess").textContent = ps.assessability_fa || (rep.assessability?.verdict || "sufficient");
    const reasons = ps.assessability_reasons_fa || [];
    document.getElementById("axisAssessReasons").textContent = reasons.length ? reasons.join(" • ") : "کیفیت تصویر برای بررسی کامل مناسب است";

    // Page Pills
    const pages = rep.pages && rep.pages.length ? rep.pages : [{ page: 1, width: 0, height: 0, artifacts: {} }];
    const pills = document.getElementById("pagePills");
    pills.innerHTML = pages.map(pg => {
      const pFindings = (rep.findings || []).filter(f => (f.page || 1) === pg.page).length;
      return `<button class="btn btn-sm ${pg.page === currentPage ? "btn-active" : ""}" data-page="${pg.page}" type="button">
        صفحه ${toFa(pg.page)} ${pFindings ? `<span class="tag tag-danger">${toFa(pFindings)}</span>` : ""}
      </button>`;
    }).join("");
    pills.querySelectorAll("button").forEach(b => {
      b.addEventListener("click", () => {
        currentPage = Number(b.dataset.page);
        pills.querySelectorAll("button").forEach(x => x.classList.toggle("btn-active", Number(x.dataset.page) === currentPage));
        renderCanvasPage();
      });
    });

    renderCanvasPage();
    renderFindingsTab(rep, ps);
    renderObservedTab(ps);
    renderRulesExplorer(rep);
  }

  function renderCanvasPage() {
    if (!currentReport) return;
    const pages = currentReport.pages || [];
    const pgObj = pages.find(p => p.page === currentPage) || pages[0] || { page: 1, width: 0, height: 0, artifacts: {} };
    const docImg = document.getElementById("docImage");
    const hmImg = document.getElementById("heatmapImage");
    const stage = document.getElementById("docStage");
    stage.style.transform = `scale(${zoom})`;
    document.getElementById("zoomLabel").textContent = toFa(Math.round(zoom * 100)) + "٪";

    docImg.src = `/v1/jobs/${encodeURIComponent(currentJobId)}/preview?page=${currentPage}`;

    const hmName = pgObj.artifacts && (pgObj.artifacts.suspicious_heatmap || pgObj.artifacts.heatmap);
    if (hmName) {
      hmImg.src = `/v1/jobs/${encodeURIComponent(currentJobId)}/artifacts/${encodeURIComponent(hmName)}`;
      hmImg.style.display = showHeatmap ? "block" : "none";
    } else {
      hmImg.removeAttribute("src");
      hmImg.style.display = "none";
    }

    const drawBoxes = () => {
      const layer = document.getElementById("bboxLayer");
      layer.innerHTML = "";
      if (!showBoxes) return;
      const natW = pgObj.width || docImg.naturalWidth || 1;
      const natH = pgObj.height || docImg.naturalHeight || 1;
      const psFindings = (currentReport.persian_summary?.findings_fa || []);
      const pageFindings = psFindings.filter(f => (f.page || 1) === currentPage && Array.isArray(f.bbox) && f.bbox.length === 4);

      pageFindings.forEach(f => {
        const [x1, y1, x2, y2] = f.bbox;
        const leftPct = Math.max(0, (x1 / natW) * 100);
        const topPct = Math.max(0, (y1 / natH) * 100);
        const widthPct = Math.max(1.2, ((x2 - x1) / natW) * 100);
        const heightPct = Math.max(1.2, ((y2 - y1) / natH) * 100);

        const box = document.createElement("div");
        box.className = "suspect-box";
        box.dataset.idx = String(f.index);
        box.style.left = leftPct + "%";
        box.style.top = topPct + "%";
        box.style.width = widthPct + "%";
        box.style.height = heightPct + "%";
        box.innerHTML = `<div class="suspect-label">ناحیه ${toFa(f.index)} — ${esc((f.rules || []).join("، "))}</div>`;
        box.addEventListener("click", () => focusFinding(f.index));
        layer.appendChild(box);
      });
    };

    docImg.onload = drawBoxes;
    if (docImg.complete) drawBoxes();
  }

  function focusFinding(idx) {
    document.querySelectorAll(".suspect-box").forEach(b => b.classList.toggle("focused", Number(b.dataset.idx) === idx));
    document.querySelectorAll(".finding-card").forEach(c => {
      const match = Number(c.dataset.idx) === idx;
      c.classList.toggle("focused", match);
      if (match) c.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  }

  function renderFindingsTab(rep, ps) {
    const items = ps.findings_fa || [];
    document.getElementById("countFindings").textContent = toFa(items.length);
    const panel = document.getElementById("tab-findings");
    if (!items.length) {
      panel.innerHTML = `
        <div style="padding:28px 14px;text-align:center;color:var(--success);">
          <div style="font-size:0.95rem;font-weight:800;margin-bottom:6px;">هیچ ناحیه مشکوک یا دستکاری موضعی یافت نشد</div>
          <div style="font-size:0.8rem;color:var(--text-muted);">هیتمپ و کادر هشدار روی صفحات سالم نمایش داده نمی‌شود تا از خطای دیداری جلوگیری شود.</div>
        </div>`;
      return;
    }
    panel.innerHTML = items.map(f => `
      <article class="finding-card" data-idx="${f.index}" data-page="${f.page || 1}">
        <div class="finding-head">
          <div class="finding-title">ناحیه ${toFa(f.index)}: ${esc(f.title_fa)}</div>
          <span class="tag tag-danger">${esc(f.severity_fa)}</span>
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">
          <span class="tag tag-neutral">صفحه ${toFa(f.page || 1)}</span>
          <span class="tag tag-primary">${esc(f.family_fa)}</span>
          ${(f.rules || []).map(r => `<span class="code-pill">${esc(r)}</span>`).join("")}
        </div>
        <div class="finding-desc">${esc(toFa(f.explanation_fa))}</div>
        <div class="finding-alt"><strong>توضیح جایگزین بی‌خطر:</strong> ${esc(f.alternative_fa)}</div>
      </article>
    `).join("");

    panel.querySelectorAll(".finding-card").forEach(card => {
      card.addEventListener("click", () => {
        const pg = Number(card.dataset.page);
        const idx = Number(card.dataset.idx);
        if (pg !== currentPage) {
          currentPage = pg;
          document.querySelectorAll("#pagePills button").forEach(x => x.classList.toggle("btn-active", Number(x.dataset.page) === currentPage));
          renderCanvasPage();
        }
        setTimeout(() => focusFinding(idx), 120);
      });
    });
  }

  function renderObservedTab(ps) {
    const items = ps.violated_rules_fa || [];
    document.getElementById("countObserved").textContent = toFa(items.length);
    const panel = document.getElementById("tab-observed");
    if (!items.length) {
      panel.innerHTML = '<div style="padding:24px;text-align:center;color:var(--text-muted);font-size:0.84rem;">هیچ قانون هشداردهنده‌ای در این پرونده فعال نشده است.</div>';
      return;
    }
    panel.innerHTML = items.map(r => `
      <div class="rule-row">
        <div class="rule-row-top">
          <div class="rule-row-title">${esc(r.title_fa)}</div>
          <span class="code-pill">${esc(r.rule_id)}</span>
        </div>
        <div style="display:flex;gap:6px;margin-bottom:6px;flex-wrap:wrap;">
          <span class="tag tag-neutral">${esc(r.family_fa)}</span>
          <span class="tag tag-neutral">صفحه ${toFa(r.page || 1)}</span>
        </div>
        <div class="rule-row-desc">${esc(r.desc_fa)}</div>
        ${r.evidence_fa ? `<div style="margin-top:6px;font-size:0.76rem;color:var(--primary);">${esc(toFa(r.evidence_fa))}</div>` : ""}
      </div>
    `).join("");
  }

  function renderRulesExplorer(rep) {
    const listEl = document.getElementById("rulesExplorerList");
    const searchEl = document.getElementById("ruleSearch");
    const statusEl = document.getElementById("ruleStatusFilter");

    const statusFa = {
      observed: ["فعال‌شده", "tag-danger"],
      clear: ["سالم", "tag-success"],
      not_applicable: ["غیرمرتبط", "tag-neutral"],
      insufficient_evidence: ["شواهد ناکافی", "tag-warning"],
      disabled_by_policy: ["غیرفعال (سیاست)", "tag-neutral"],
      error: ["خطا", "tag-warning"],
    };

    const draw = () => {
      const q = (searchEl.value || "").trim().toLowerCase();
      const st = statusEl.value;
      const rows = (rep.rule_results || []).filter(rr => {
        if (st !== "all" && rr.status !== st) return false;
        if (!q) return true;
        const cat = rulesCatalogMap[rr.rule_id] || {};
        const hay = `${rr.rule_id} ${cat.title_fa || ""} ${cat.family_fa || ""} ${cat.name || ""}`.toLowerCase();
        return hay.includes(q);
      }).slice(0, 120);

      if (!rows.length) {
        listEl.innerHTML = '<div style="padding:18px;text-align:center;color:var(--text-muted);font-size:0.82rem;">قانونی با این فیلتر یافت نشد.</div>';
        return;
      }
      listEl.innerHTML = rows.map(rr => {
        const cat = rulesCatalogMap[rr.rule_id] || {};
        const [stLabel, stCls] = statusFa[rr.status] || [rr.status, "tag-neutral"];
        return `
          <div class="rule-row">
            <div class="rule-row-top">
              <div class="rule-row-title">${esc(cat.title_fa || cat.name || rr.rule_id)}</div>
              <div style="display:flex;gap:6px;align-items:center;">
                <span class="tag ${stCls}">${stLabel}</span>
                <span class="code-pill">${esc(rr.rule_id)}</span>
              </div>
            </div>
            <div class="rule-row-desc">${esc(cat.family_fa ? cat.family_fa + " — " : "")}${esc(cat.desc_fa || "")}</div>
          </div>`;
      }).join("");
    };

    searchEl.oninput = draw;
    statusEl.onchange = draw;
    draw();
  }

  // Viewer Controls
  document.getElementById("btnToggleBoxes").addEventListener("click", function() {
    showBoxes = !showBoxes;
    this.classList.toggle("btn-active", showBoxes);
    renderCanvasPage();
  });
  document.getElementById("btnToggleHeatmap").addEventListener("click", function() {
    showHeatmap = !showHeatmap;
    this.classList.toggle("btn-active", showHeatmap);
    const hm = document.getElementById("heatmapImage");
    if (hm.getAttribute("src")) hm.style.display = showHeatmap ? "block" : "none";
  });
  document.getElementById("heatmapOpacity").addEventListener("input", function() {
    document.getElementById("heatmapImage").style.opacity = String(Number(this.value) / 100);
  });
  document.getElementById("btnZoomIn").addEventListener("click", () => { zoom = Math.min(2.5, zoom + 0.25); renderCanvasPage(); });
  document.getElementById("btnZoomOut").addEventListener("click", () => { zoom = Math.max(0.5, zoom - 0.25); renderCanvasPage(); });
  document.getElementById("btnZoomReset").addEventListener("click", () => { zoom = 1.0; renderCanvasPage(); });
  document.getElementById("btnRefreshJobs").addEventListener("click", loadJobs);

  // Expert Review Form
  document.querySelectorAll(".review-opt").forEach(opt => {
    opt.addEventListener("click", () => {
      document.querySelectorAll(".review-opt").forEach(o => o.classList.remove("selected"));
      opt.classList.add("selected");
      selectedReviewVerdict = opt.dataset.verdict;
    });
  });

  document.getElementById("reviewForm").addEventListener("submit", async e => {
    e.preventDefault();
    if (!currentJobId) return;
    const note = document.getElementById("reviewNote").value || "";
    try {
      const res = await fetch(`/v1/jobs/${encodeURIComponent(currentJobId)}/feedback`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ verdict: selectedReviewVerdict, reviewer_note: note }),
      });
      if (!res.ok) throw new Error("خطا در ثبت نظر");
      document.getElementById("reviewNote").value = "";
      showToast("نظر کارشناس با موفقیت ذخیره شد.");
      loadFeedback(currentJobId);
    } catch (err) {
      showToast("خطا: " + err.message);
    }
  });

  async function loadFeedback(jobId) {
    try {
      const res = await fetch(`/v1/jobs/${encodeURIComponent(jobId)}/feedback`);
      if (!res.ok) return;
      const data = await res.json();
      const box = document.getElementById("reviewHistory");
      const labels = {
        confirmed_tampering: "تایید دستکاری",
        false_positive: "خطای مثبت (سالم)",
        needs_review: "نیازمند بررسی بیشتر",
      };
      const items = data.feedback || [];
      box.innerHTML = items.map(f => `
        <div class="rule-row">
          <div class="rule-row-top">
            <strong>${labels[f.verdict] || esc(f.verdict)}</strong>
            <span class="history-meta">${esc(toFa(f.created_at || ""))}</span>
          </div>
          <div class="rule-row-desc">${esc(f.reviewer_note || "بدون یادداشت متنی")}</div>
        </div>
      `).join("");
    } catch (_) {}
  }

  loadRulesCatalog();
  loadJobs();
})();
</script>
</body>
</html>
"""


def render_dashboard_html(backend_label: str = "FastAPI + DocForensics v8.3") -> str:
    """Return the complete executive Persian RTL dashboard HTML with the active backend badge."""
    return _DASHBOARD_TEMPLATE.replace("__BACKEND_LABEL__", backend_label)


DASHBOARD_HTML: str = render_dashboard_html("FastAPI + DocForensics v8.3")
