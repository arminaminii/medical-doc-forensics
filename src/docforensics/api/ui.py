"""Interactive Persian RTL Expert Dashboard with Overlay Canvas Viewer & Feedback Loop."""

DASHBOARD_HTML = """<!doctype html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>سامانه تحلیل اصالت اسناد و تصاویر پزشکی — داشبورد کارشناس</title>
  <style>
    :root {
      --bg: #f4f6f9; --card: #ffffff; --text: #1c2434; --muted: #64748b;
      --primary: #1d4ed8; --ok: #15803d; --warn: #b45309; --danger: #b91c1c; --border: #e2e8f0;
    }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: Vazirmatn, Tahoma, system-ui, sans-serif; background: var(--bg); color: var(--text); }
    header { background: #0f172a; color: #fff; padding: 16px 24px; display: flex; justify-content: space-between; align-items: center; }
    header h1 { margin: 0; font-size: 18px; }
    .badge { padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; background: #1e293b; color: #93c5fd; }
    main { max-width: 1240px; margin: 20px auto; padding: 0 16px; display: grid; gap: 16px; }
    .card { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 18px; box-shadow: 0 1px 3px rgba(15,23,42,.04); }
    .row { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; }
    .kpi { border: 1px solid var(--border); border-radius: 10px; padding: 12px; background: #f8fafc; }
    .kpi .lbl { font-size: 12px; color: var(--muted); }
    .kpi .val { font-size: 18px; font-weight: 700; margin-top: 6px; }
    button { background: var(--primary); color: #fff; border: none; border-radius: 8px; padding: 9px 16px; cursor: pointer; font-family: inherit; font-weight: 600; }
    button.secondary { background: #334155; }
    button.ok { background: var(--ok); }
    button.danger { background: var(--danger); }
    button.warn { background: var(--warn); }
    .controls { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 12px; }
    .viewer-wrap { position: relative; overflow: auto; max-height: 540px; border: 1px solid var(--border); border-radius: 8px; background: #0f172a; text-align: center; }
    canvas { display: inline-block; max-width: 100%; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { border-bottom: 1px solid var(--border); padding: 8px 10px; text-align: right; }
    th { background: #f8fafc; color: var(--muted); }
    .pill { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; }
    .pill.high { background: #fee2e2; color: var(--danger); }
    .pill.moderate { background: #fef3c7; color: var(--warn); }
    .pill.low { background: #dcfce7; color: var(--ok); }
    #statusMsg { font-size: 13px; color: var(--muted); margin-top: 8px; }
    .hidden { display: none; }
  </style>
</head>
<body>
<header>
  <h1>سامانه تحلیل اصالت و تشخیص دستکاری اسناد پزشکی (L0–L7)</h1>
  <span class="badge">۱ فایل = ۱ Job | دو محور مستقل | بدون حکم حقوقی</span>
</header>
<main>
  <section class="card">
    <div class="controls">
      <input type="file" id="fileInput" accept=".jpg,.jpeg,.png,.tif,.tiff,.pdf" />
      <button id="analyzeBtn">تحلیل سند</button>
      <span id="statusMsg">فایل JPEG، PNG، TIFF یا PDF را انتخاب کنید.</span>
    </div>
  </section>

  <section id="resultSection" class="hidden">
    <div class="card">
      <div class="row">
        <div class="kpi"><div class="lbl">محور منشأ (Origin)</div><div class="val" id="kOrigin">—</div></div>
        <div class="kpi"><div class="lbl">مسیر ثبت (Capture Path)</div><div class="val" id="kCapture">—</div></div>
        <div class="kpi"><div class="lbl">محور محتوا (Content)</div><div class="val" id="kContent">—</div></div>
        <div class="kpi"><div class="lbl">احتمال کالیبره‌شده</div><div class="val" id="kProb">null (پایلوت)</div></div>
        <div class="kpi"><div class="lbl">قوانین اجراشده / مشاهده‌شده</div><div class="val" id="kRules">—</div></div>
      </div>
    </div>

    <div class="card" style="margin-top:16px">
      <h3 style="margin-top:0">بازبین تعاملی سند و لایه‌های شواهد</h3>
      <div class="controls">
        <label><input type="checkbox" id="chkBbox" checked /> نمایش کادر یافته‌ها (bbox)</label>
        <label><input type="checkbox" id="chkEla" /> نمایش لایه ELA</label>
        <label>شفافیت ELA: <input type="range" id="elaAlpha" min="0" max="100" value="45" /></label>
        <button class="secondary" id="zoomInBtn">بزرگ‌نمایی +</button>
        <button class="secondary" id="zoomOutBtn">کوچک‌نمایی −</button>
      </div>
      <div class="viewer-wrap"><canvas id="docCanvas"></canvas></div>
    </div>

    <div class="card" style="margin-top:16px">
      <h3 style="margin-top:0">ثبت بازخورد کارشناس (خوراک کالیبراسیون پایلوت — QLT-14)</h3>
      <div class="controls">
        <input type="text" id="fbNote" placeholder="یادداشت کوتاه کارشناس (اختیاری)..." style="flex:1;padding:8px;border:1px solid var(--border);border-radius:8px;font-family:inherit" />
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
  </section>
</main>
<script>
let currentJobId = null, currentReport = null, baseImg = null, elaImg = null, zoom = 1.0;

async function drawCanvas() {
  if (!baseImg) return;
  const c = document.getElementById('docCanvas');
  const ctx = c.getContext('2d');
  c.width = Math.round(baseImg.width * zoom);
  c.height = Math.round(baseImg.height * zoom);
  ctx.clearRect(0, 0, c.width, c.height);
  ctx.drawImage(baseImg, 0, 0, c.width, c.height);

  if (document.getElementById('chkEla').checked && elaImg) {
    ctx.save();
    ctx.globalAlpha = Number(document.getElementById('elaAlpha').value) / 100.0;
    ctx.drawImage(elaImg, 0, 0, c.width, c.height);
    ctx.restore();
  }
  if (document.getElementById('chkBbox').checked && currentReport) {
    for (const f of (currentReport.findings || [])) {
      if (f.page !== 1 || !f.bbox || f.bbox.length !== 4) continue;
      const [x0, y0, x1, y1] = f.bbox;
      ctx.strokeStyle = f.severity === 'high' ? '#ef4444' : '#f59e0b';
      ctx.lineWidth = 3;
      ctx.strokeRect(x0 * zoom, y0 * zoom, (x1 - x0) * zoom, (y1 - y0) * zoom);
    }
  }
}

document.getElementById('chkBbox').onchange = drawCanvas;
document.getElementById('chkEla').onchange = drawCanvas;
document.getElementById('elaAlpha').oninput = drawCanvas;
document.getElementById('zoomInBtn').onclick = () => { zoom = Math.min(2.5, zoom + 0.2); drawCanvas(); };
document.getElementById('zoomOutBtn').onclick = () => { zoom = Math.max(0.4, zoom - 0.2); drawCanvas(); };

document.getElementById('analyzeBtn').onclick = async () => {
  const f = document.getElementById('fileInput').files[0];
  if (!f) return;
  document.getElementById('statusMsg').textContent = 'در حال تحلیل سند...';
  const fd = new FormData();
  fd.append('file', f);
  const res = await fetch('/v1/jobs', { method: 'POST', body: fd });
  if (!res.ok) {
    document.getElementById('statusMsg').textContent = 'خطا در ارسال فایل: ' + res.status;
    return;
  }
  const job = await res.json();
  currentJobId = job.job_id;
  const repRes = await fetch('/v1/jobs/' + currentJobId + '/report');
  currentReport = await repRes.json();

  document.getElementById('resultSection').classList.remove('hidden');
  document.getElementById('statusMsg').textContent = 'شناسه کار: ' + currentJobId + ' — وضعیت: ' + currentReport.status;
  document.getElementById('kOrigin').textContent = currentReport.origin;
  document.getElementById('kCapture').textContent = currentReport.capture_path;
  document.getElementById('kContent').textContent = currentReport.content;
  document.getElementById('kProb').textContent = currentReport.probability === null ? 'null (پایلوت)' : (currentReport.probability * 100).toFixed(1) + '%';
  document.getElementById('kRules').textContent = currentReport.coverage.executed_rules + ' / ' + currentReport.coverage.observed_rules;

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

  baseImg = new Image();
  baseImg.onload = drawCanvas;
  baseImg.src = '/v1/jobs/' + currentJobId + '/preview';

  elaImg = null;
  const p1 = (currentReport.pages || [])[0];
  if (p1 && p1.artifacts && p1.artifacts.ela_map) {
    elaImg = new Image();
    elaImg.onload = drawCanvas;
    elaImg.src = '/v1/jobs/' + currentJobId + '/artifacts/' + p1.artifacts.ela_map;
  }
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
</script>
</body>
</html>
"""
