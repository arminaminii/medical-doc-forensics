"""Full Persian RTL Expert Workbench Dashboard (History, Multi-Page Overlay Viewer, Timeline, Rule Explorer, Print Report & Feedback)."""

DASHBOARD_HTML = """<!doctype html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>میز کار کارشناس — سامانه تحلیل اصالت اسناد و تصاویر پزشکی</title>
  <style>
    :root {
      --bg: #f4f6f9; --card: #ffffff; --text: #1c2434; --muted: #64748b;
      --primary: #1d4ed8; --ok: #15803d; --warn: #b45309; --danger: #b91c1c; --border: #e2e8f0;
    }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: Vazirmatn, Tahoma, system-ui, sans-serif; background: var(--bg); color: var(--text); }
    header { background: #0f172a; color: #fff; padding: 14px 24px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; }
    header h1 { margin: 0; font-size: 18px; }
    .badge { padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; background: #1e293b; color: #93c5fd; }
    main { max-width: 1320px; margin: 18px auto; padding: 0 16px 32px; display: grid; gap: 16px; }
    .card { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 18px; box-shadow: 0 1px 3px rgba(15,23,42,.04); }
    .row { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; }
    .two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
    @media (max-width: 900px) { .two-col { grid-template-columns: 1fr; } }
    .kpi { border: 1px solid var(--border); border-radius: 10px; padding: 12px; background: #f8fafc; }
    .kpi .lbl { font-size: 12px; color: var(--muted); }
    .kpi .val { font-size: 17px; font-weight: 700; margin-top: 6px; }
    button { background: var(--primary); color: #fff; border: none; border-radius: 8px; padding: 8px 14px; cursor: pointer; font-family: inherit; font-weight: 600; font-size: 13px; }
    button.secondary { background: #334155; }
    button.ok { background: var(--ok); }
    button.danger { background: var(--danger); }
    button.warn { background: var(--warn); }
    select, input[type=text] { padding: 7px 10px; border: 1px solid var(--border); border-radius: 8px; font-family: inherit; font-size: 13px; background: #fff; }
    .controls { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 12px; }
    .viewer-wrap { position: relative; overflow: auto; max-height: 540px; border: 1px solid var(--border); border-radius: 8px; background: #0f172a; text-align: center; }
    canvas { display: inline-block; max-width: 100%; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { border-bottom: 1px solid var(--border); padding: 8px 10px; text-align: right; }
    th { background: #f8fafc; color: var(--muted); }
    tr.clickable:hover { background: #eff6ff; cursor: pointer; }
    .pill { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; font-weight: 600; }
    .pill.high, .pill.localized_change, .pill.observed { background: #fee2e2; color: var(--danger); }
    .pill.moderate, .pill.suspicious, .pill.insufficient { background: #fef3c7; color: var(--warn); }
    .pill.low, .pill.no_evidence, .pill.clear { background: #dcfce7; color: var(--ok); }
    .pill.neutral, .pill.not_applicable, .pill.skipped { background: #e2e8f0; color: #475569; }
    .timeline { list-style: none; padding: 0; margin: 0; display: grid; gap: 8px; }
    .timeline li { padding: 8px 12px; border-right: 3px solid var(--primary); background: #f8fafc; border-radius: 6px; font-size: 13px; }
    .notes-list { margin: 0; padding-right: 18px; font-size: 13px; color: #334155; display: grid; gap: 6px; }
    .scroll-table { max-height: 320px; overflow: auto; border: 1px solid var(--border); border-radius: 8px; }
    #statusMsg { font-size: 13px; color: var(--muted); }
    .hidden { display: none; }
    .print-footer { display: none; font-size: 12px; color: #475569; border-top: 1px solid #cbd5e1; padding-top: 8px; margin-top: 16px; }
    @media print {
      .no-print { display: none !important; }
      body { background: #fff; }
      .card { box-shadow: none; break-inside: avoid; }
      .print-footer { display: block; }
    }
  </style>
</head>
<body>
<header>
  <h1>میز کار کارشناس — سامانه تحلیل اصالت اسناد و تصاویر پزشکی (L0–L7)</h1>
  <span class="badge">۱ فایل = ۱ Job | ۳۹۷ قانون | دو محور مستقل | بدون حکم حقوقی</span>
</header>
<main>
  <section class="card no-print">
    <div class="controls">
      <input type="file" id="fileInput" accept=".jpg,.jpeg,.png,.tif,.tiff,.pdf" />
      <button id="analyzeBtn">تحلیل سند جدید</button>
      <button class="secondary" onclick="loadHistory()">به‌روزرسانی تاریخچه</button>
      <button class="secondary" id="printBtn" onclick="window.print()" disabled>چاپ / خروجی PDF گزارش</button>
      <span id="statusMsg">فایل JPEG، PNG، TIFF یا PDF را انتخاب کنید یا از تاریخچه زیر باز کنید.</span>
    </div>
  </section>

  <section class="card no-print">
    <div class="controls" style="justify-content:space-between">
      <h3 style="margin:0">پرونده‌های بررسی‌شده اخیر</h3>
      <select id="historyFilter" onchange="renderHistory()">
        <option value="">همه نتایج</option>
        <option value="localized_change">تغییر موضعی (localized_change)</option>
        <option value="suspicious">مشکوک (suspicious)</option>
        <option value="no_evidence">بدون شواهد دستکاری (no_evidence)</option>
        <option value="inconclusive">نامشخص (inconclusive)</option>
      </select>
    </div>
    <div class="scroll-table" style="max-height:200px">
      <table>
        <thead><tr><th>شناسه کار</th><th>وضعیت</th><th>منشأ</th><th>محتوا</th><th>صفحات</th><th>زمان دریافت</th></tr></thead>
        <tbody id="historyBody"><tr><td colspan="6" style="text-align:center;color:#64748b">در حال بارگذاری...</td></tr></tbody>
      </table>
    </div>
  </section>

  <section id="resultSection" class="hidden">
    <div class="card">
      <div class="row">
        <div class="kpi"><div class="lbl">محور منشأ (Origin)</div><div class="val" id="kOrigin">—</div></div>
        <div class="kpi"><div class="lbl">مسیر ثبت (Capture Path)</div><div class="val" id="kCapture">—</div></div>
        <div class="kpi"><div class="lbl">محور محتوا (Content)</div><div class="val" id="kContent">—</div></div>
        <div class="kpi"><div class="lbl">درصد احتمال مشکوک بودن</div><div class="val" id="kProb">0.0%</div></div>
        <div class="kpi"><div class="lbl">کفایت ارزیابی (Assessability)</div><div class="val" id="kAssess">—</div></div>
        <div class="kpi"><div class="lbl">قوانین اجراشده / مشاهده‌شده</div><div class="val" id="kRules">—</div></div>
      </div>
    </div>

    <div class="card" style="margin-top:16px">
      <h3 style="margin-top:0">بازبین تعاملی سند و لایه‌های شواهد</h3>
      <div class="controls no-print">
        <label>صفحه: <select id="pageSelect"></select></label>
        <label><input type="checkbox" id="chkBbox" checked /> کادر یافته‌ها (bbox)</label>
        <label><input type="checkbox" id="chkEla" checked /> هیتمپ نواحی مشکوک</label>
        <label><input type="checkbox" id="chkDiff" /> لایه Diff بازنگری PDF</label>
        <label>شفافیت لایه: <input type="range" id="overlayAlpha" min="0" max="100" value="45" /></label>
        <button class="secondary" id="zoomInBtn">بزرگ‌نمایی +</button>
        <button class="secondary" id="zoomOutBtn">کوچک‌نمایی −</button>
      </div>
      <div class="viewer-wrap"><canvas id="docCanvas"></canvas></div>
    </div>

    <div class="two-col" style="margin-top:16px">
      <div class="card">
        <h3 style="margin-top:0">خط زمانی تاریخچه سند (Origin Timeline)</h3>
        <ul class="timeline" id="timelineList"></ul>
      </div>
      <div class="card">
        <h3 style="margin-top:0">یادداشت‌های سیاست ضدخطای مثبت (Stage L7)</h3>
        <ul class="notes-list" id="policyNotesList"></ul>
      </div>
    </div>

    <div class="card no-print" style="margin-top:16px">
      <h3 style="margin-top:0">ثبت بازخورد کارشناس (خوراک کالیبراسیون پایلوت — QLT-14)</h3>
      <div class="controls">
        <input type="text" id="fbNote" placeholder="یادداشت کوتاه کارشناس (اختیاری)..." style="flex:1" />
        <button class="danger" onclick="sendFeedback('confirmed_tampering')">تایید دستکاری</button>
        <button class="ok" onclick="sendFeedback('false_positive')">خطای مثبت (سالم)</button>
        <button class="warn" onclick="sendFeedback('needs_review')">نیاز به بررسی بیشتر</button>
      </div>
      <div id="fbStatus" style="font-size:13px;color:var(--muted)"></div>
    </div>

    <div class="card" style="margin-top:16px">
      <h3 style="margin-top:0">یافته‌های موضعی (Findings)</h3>
      <table>
        <thead><tr><th>صفحه</th><th>فیلد</th><th>قوانین</th><th>شدت</th><th>مختصات (px)</th><th>توضیح جایگزین</th></tr></thead>
        <tbody id="findingsBody"></tbody>
      </table>
    </div>

    <div class="card" style="margin-top:16px">
      <div class="controls no-print" style="justify-content:space-between">
        <h3 style="margin:0">کاوشگر قوانین اجراشده (Rule Explorer)</h3>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <select id="ruleStatusFilter" onchange="renderRules()">
            <option value="observed">فقط مشاهده‌شده (observed)</option>
            <option value="">همه وضعیت‌ها</option>
            <option value="clear">پاک (clear)</option>
            <option value="not_applicable">نامرتبط (not_applicable)</option>
            <option value="insufficient">ناکافی (insufficient)</option>
            <option value="skipped">ردشده (skipped)</option>
          </select>
          <input type="text" id="ruleSearch" placeholder="جستجو (مثلاً PDF-12 یا FAR)..." oninput="renderRules()" />
        </div>
      </div>
      <div class="scroll-table">
        <table>
          <thead><tr><th>قانون</th><th>مرحله</th><th>صفحه</th><th>وضعیت</th><th>دلیل / مقدار</th><th>توضیح جایگزین</th></tr></thead>
          <tbody id="rulesBody"></tbody>
        </table>
      </div>
    </div>

    <div class="print-footer">
      تذکر الزامی (QLT-14): این گزارش صرفاً تحلیل فنی شواهد درون‌فایلی است و به هیچ عنوان حکم حقوقی، قضایی یا تصمیم تقلب/بیمه‌ای محسوب نمی‌شود. تصمیم نهایی نیازمند بررسی کارشناس انسانی است.
    </div>
  </section>
</main>
<script>
let currentJobId = null, currentReport = null, currentPage = 1;
let baseImg = null, elaImg = null, diffImg = null, zoom = 1.0;
let historyItems = [];

async function loadHistory() {
  try {
    const r = await fetch('/v1/jobs?limit=30');
    const data = await r.json();
    historyItems = data.jobs || [];
    renderHistory();
  } catch (e) {}
}

function renderHistory() {
  const filter = document.getElementById('historyFilter').value;
  const tb = document.getElementById('historyBody');
  tb.innerHTML = '';
  const list = historyItems.filter(j => !filter || j.content === filter);
  if (!list.length) {
    tb.innerHTML = '<tr><td colspan="6" style="text-align:center;color:#64748b">موردی یافت نشد.</td></tr>';
    return;
  }
  for (const j of list) {
    const tr = document.createElement('tr');
    tr.className = 'clickable';
    tr.onclick = () => openJob(j.job_id);
    tr.innerHTML = `<td><code>${j.job_id}</code></td><td>${j.status}</td><td>${j.origin || '—'}</td><td><span class="pill ${j.content || 'neutral'}">${j.content || '—'}</span></td><td>${j.pages}</td><td>${(j.received_at || '').slice(0,19).replace('T',' ')}</td>`;
    tb.appendChild(tr);
  }
}

async function openJob(jobId) {
  currentJobId = jobId;
  const repRes = await fetch('/v1/jobs/' + jobId + '/report');
  if (!repRes.ok) {
    document.getElementById('statusMsg').textContent = 'گزارش برای ' + jobId + ' آماده نیست.';
    return;
  }
  currentReport = await repRes.json();
  document.getElementById('resultSection').classList.remove('hidden');
  document.getElementById('printBtn').disabled = false;
  document.getElementById('statusMsg').textContent = 'شناسه کار: ' + jobId + ' — وضعیت: ' + currentReport.status;
  document.getElementById('kOrigin').textContent = currentReport.origin;
  document.getElementById('kCapture').textContent = currentReport.capture_path;
  document.getElementById('kContent').textContent = currentReport.content;
  const sp = typeof currentReport.suspicion_percent === 'number' ? currentReport.suspicion_percent : (currentReport.probability !== null ? currentReport.probability * 100 : 0);
  const basisLbl = currentReport.probability !== null ? 'کالیبره‌شده' : 'تخمینی شواهد';
  const kProbEl = document.getElementById('kProb');
  kProbEl.textContent = sp.toFixed(1) + '% (' + basisLbl + ')';
  kProbEl.style.color = sp >= 65 ? 'var(--danger)' : (sp >= 25 ? 'var(--warn)' : 'var(--ok)');
  const kAssEl = document.getElementById('kAssess');
  if (kAssEl && currentReport.assessability) { kAssEl.textContent = currentReport.assessability.verdict; }
  document.getElementById('kRules').textContent = currentReport.coverage.executed_rules + ' / ' + currentReport.coverage.observed_rules;

  // Populate page selector
  const ps = document.getElementById('pageSelect');
  ps.innerHTML = '';
  const totalPages = Math.max(1, (currentReport.pages || []).length);
  for (let i = 1; i <= totalPages; i++) {
    const opt = document.createElement('option');
    opt.value = i; opt.textContent = 'صفحه ' + i;
    ps.appendChild(opt);
  }
  currentPage = 1;
  ps.onchange = () => { currentPage = Number(ps.value); loadPageVisuals(); };

  // Timeline
  const tl = document.getElementById('timelineList');
  tl.innerHTML = '';
  const evs = (currentReport.origin_details && currentReport.origin_details.history) || [];
  if (!evs.length) {
    tl.innerHTML = '<li>رویداد تاریخچه‌ای ثبت نشده است.</li>';
  } else {
    for (const ev of evs) {
      const li = document.createElement('li');
      li.textContent = `[${ev.trust}] ${ev.action} — منبع: ${ev.source}` + (ev.timestamp ? ` (${ev.timestamp})` : '');
      tl.appendChild(li);
    }
  }

  // Policy notes
  const pn = document.getElementById('policyNotesList');
  pn.innerHTML = '';
  for (const n of (currentReport.policy_notes || [])) {
    const li = document.createElement('li'); li.textContent = n; pn.appendChild(li);
  }
  if (!(currentReport.policy_notes || []).length) {
    pn.innerHTML = '<li>یادداشت سیاستی ویژه‌ای ثبت نشد.</li>';
  }

  // Findings
  const tb = document.getElementById('findingsBody');
  tb.innerHTML = '';
  for (const x of (currentReport.findings || [])) {
    const tr = document.createElement('tr');
    tr.innerHTML = `<td>${x.page}</td><td>${x.field}</td><td>${x.rules.join(', ')}</td><td><span class="pill ${x.severity}">${x.severity}</span></td><td>[${x.bbox.join(', ')}]</td><td>${x.alternative}</td>`;
    tb.appendChild(tr);
  }
  if (!(currentReport.findings || []).length) {
    tb.innerHTML = '<tr><td colspan="6" style="text-align:center;color:#64748b">یافته موضعی ثبت نشد.</td></tr>';
  }

  renderRules();
  loadPageVisuals();
}

function renderRules() {
  const tb = document.getElementById('rulesBody');
  tb.innerHTML = '';
  if (!currentReport) return;
  const st = document.getElementById('ruleStatusFilter').value;
  const q = (document.getElementById('ruleSearch').value || '').trim().toUpperCase();
  const rows = (currentReport.rule_results || []).filter(r => (!st || r.status === st) && (!q || r.rule_id.includes(q) || (r.family || '').includes(q)));
  if (!rows.length) {
    tb.innerHTML = '<tr><td colspan="6" style="text-align:center;color:#64748b">قانونی با این فیلتر یافت نشد.</td></tr>';
    return;
  }
  for (const r of rows.slice(0, 150)) {
    const tr = document.createElement('tr');
    const detail = r.raw_value ? JSON.stringify(r.raw_value).slice(0, 80) : (r.reason || '—');
    tr.innerHTML = `<td><code>${r.rule_id}</code></td><td>L${r.stage}</td><td>${r.page || '—'}</td><td><span class="pill ${r.status}">${r.status}</span></td><td dir="ltr">${detail}</td><td>${r.alternative || '—'}</td>`;
    tb.appendChild(tr);
  }
}

function loadPageVisuals() {
  if (!currentJobId || !currentReport) return;
  baseImg = new Image();
  baseImg.onload = drawCanvas;
  baseImg.src = `/v1/jobs/${currentJobId}/preview?page=${currentPage}`;

  elaImg = null; diffImg = null;
  const pInfo = (currentReport.pages || []).find(p => p.page === currentPage);
  if (pInfo && pInfo.artifacts) {
    const hmArtifact = pInfo.artifacts.suspicious_heatmap || pInfo.artifacts.ela_map;
    if (hmArtifact) {
      elaImg = new Image(); elaImg.onload = drawCanvas;
      elaImg.src = `/v1/jobs/${currentJobId}/artifacts/${hmArtifact}`;
      elaImg._isSuspiciousOnly = Boolean(pInfo.artifacts.suspicious_heatmap);
    }
    const diffKey = Object.keys(pInfo.artifacts).find(k => k.includes('diff'));
    if (diffKey) {
      diffImg = new Image(); diffImg.onload = drawCanvas;
      diffImg.src = `/v1/jobs/${currentJobId}/artifacts/${pInfo.artifacts[diffKey]}`;
    }
  }
}

function drawCanvas() {
  if (!baseImg) return;
  const c = document.getElementById('docCanvas');
  const ctx = c.getContext('2d');
  c.width = Math.round(baseImg.width * zoom);
  c.height = Math.round(baseImg.height * zoom);
  ctx.clearRect(0, 0, c.width, c.height);
  ctx.drawImage(baseImg, 0, 0, c.width, c.height);
  const alpha = Number(document.getElementById('overlayAlpha').value) / 100.0;

  const pageFindings = (currentReport && currentReport.findings || []).filter(
    f => f.page === currentPage && f.bbox && f.bbox.length === 4
  );
  if (document.getElementById('chkEla').checked && elaImg && pageFindings.length > 0) {
    ctx.save();
    ctx.globalAlpha = alpha;
    if (!elaImg._isSuspiciousOnly) {
      ctx.beginPath();
      for (const f of pageFindings) {
        const [x0, y0, x1, y1] = f.bbox;
        ctx.rect(x0 * zoom, y0 * zoom, (x1 - x0) * zoom, (y1 - y0) * zoom);
      }
      ctx.clip();
    }
    ctx.drawImage(elaImg, 0, 0, c.width, c.height);
    ctx.restore();
  }
  if (document.getElementById('chkDiff').checked && diffImg) {
    ctx.save(); ctx.globalAlpha = alpha; ctx.drawImage(diffImg, 0, 0, c.width, c.height); ctx.restore();
  }
  if (document.getElementById('chkBbox').checked && currentReport) {
    for (const f of (currentReport.findings || [])) {
      if (f.page !== currentPage || !f.bbox || f.bbox.length !== 4) continue;
      const [x0, y0, x1, y1] = f.bbox;
      ctx.strokeStyle = f.severity === 'high' ? '#ef4444' : '#f59e0b';
      ctx.lineWidth = 3;
      ctx.strokeRect(x0 * zoom, y0 * zoom, (x1 - x0) * zoom, (y1 - y0) * zoom);
    }
  }
}

document.getElementById('chkBbox').onchange = drawCanvas;
document.getElementById('chkEla').onchange = drawCanvas;
document.getElementById('chkDiff').onchange = drawCanvas;
document.getElementById('overlayAlpha').oninput = drawCanvas;
document.getElementById('zoomInBtn').onclick = () => { zoom = Math.min(2.5, zoom + 0.2); drawCanvas(); };
document.getElementById('zoomOutBtn').onclick = () => { zoom = Math.max(0.4, zoom - 0.2); drawCanvas(); };

document.getElementById('analyzeBtn').onclick = async () => {
  const f = document.getElementById('fileInput').files[0];
  if (!f) return;
  document.getElementById('statusMsg').textContent = 'در حال تحلیل سند...';
  const fd = new FormData(); fd.append('file', f);
  const res = await fetch('/v1/jobs', { method: 'POST', body: fd });
  if (!res.ok) {
    document.getElementById('statusMsg').textContent = 'خطا در ارسال فایل: ' + res.status;
    return;
  }
  const job = await res.json();
  await loadHistory();
  await openJob(job.job_id);
};

async function sendFeedback(verdict) {
  if (!currentJobId) return;
  const note = document.getElementById('fbNote').value || '';
  const r = await fetch('/v1/jobs/' + currentJobId + '/feedback', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ verdict, reviewer_note: note })
  });
  document.getElementById('fbStatus').textContent = r.ok ? 'بازخورد کارشناس با موفقیت ذخیره شد.' : 'خطا در ثبت بازخورد.';
}

loadHistory();
</script>
</body>
</html>
"""
