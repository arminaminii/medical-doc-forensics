"""Persian RTL Expert Inspection Dashboard served at GET /."""

from __future__ import annotations

DASHBOARD_HTML = """<!doctype html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>سامانه تحلیل اصالت و دستکاری اسناد درمانی | DocForensics</title>
  <style>
    :root { --bg:#f4f7f9; --card:#fff; --navy:#102f45; --teal:#006e69; --accent:#2bb3a0; --border:#d5e2e6; --warn:#c0392b; --ok:#1e8449; }
    * { box-sizing: border-box; }
    body { margin:0; font:15px/1.9 Vazirmatn,Tahoma,Arial,sans-serif; background:var(--bg); color:#193449; }
    header { background:var(--navy); color:#fff; padding:22px 6%; border-bottom:5px solid var(--accent); display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; }
    header h1 { margin:0; font-size:1.35rem; }
    header span { font-size:.88rem; opacity:.88; }
    main { max-width:1180px; margin:24px auto; padding:0 20px 60px; }
    .card { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:20px 24px; margin-bottom:20px; box-shadow:0 2px 8px rgba(16,47,69,.04); }
    .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:14px; }
    .kpi { background:#f8fbfc; border:1px solid var(--border); border-radius:10px; padding:14px; }
    .kpi small { color:#526d7a; display:block; font-size:.82rem; }
    .kpi strong { font-size:1.12rem; color:var(--navy); }
    .badge { display:inline-block; padding:3px 10px; border-radius:999px; font-size:.82rem; font-weight:bold; }
    .b-ok { background:#e6f6ec; color:var(--ok); }
    .b-warn { background:#fdecea; color:var(--warn); }
    .b-mid { background:#eef5f9; color:var(--navy); }
    button { background:var(--teal); color:#fff; border:none; border-radius:8px; padding:10px 20px; cursor:pointer; font:inherit; }
    button:hover { background:#005753; }
    input[type=file] { padding:8px; border:1px dashed var(--teal); border-radius:8px; background:#f8fbfc; width:100%; max-width:460px; }
    table { width:100%; border-collapse:collapse; font-size:.88rem; }
    th,td { border:1px solid var(--border); padding:8px 10px; text-align:right; }
    th { background:#153952; color:#fff; }
    .maps { display:flex; flex-wrap:wrap; gap:16px; }
    .maps img { max-width:340px; border:1px solid var(--border); border-radius:8px; }
    pre { direction:ltr; background:#eef5f5; padding:14px; border-radius:8px; overflow:auto; max-height:360px; font-size:.82rem; }
  </style>
</head>
<body>
<header>
  <div>
    <h1>سامانه تحلیل اصالت و دستکاری اسناد و تصاویر درمانی</h1>
    <span>قیف L0 تا L7 · دو محور مستقل (منشأ و محتوا) · ۳۹۷ قانون کنترل و سنجه</span>
  </div>
  <div><a href="/docs" style="color:#9ef0e4;text-decoration:none">مستندات OpenAPI ↗</a></div>
</header>
<main>
  <section class="card">
    <h2 style="margin-top:0;color:var(--teal)">ارسال سند برای تحلیل (۱ فایل = ۱ کار)</h2>
    <p style="margin-top:0;color:#4a6572">فرمت‌های مجاز: JPEG، PNG، TIFF چندصفحه‌ای و PDF (حداکثر ۵۰ مگابایت)</p>
    <div style="display:flex;gap:12px;align-items:center;flex-wrap:wrap">
      <input id="fileInput" type="file" accept=".jpg,.jpeg,.png,.tif,.tiff,.pdf">
      <button id="uploadBtn">شروع تحلیل</button>
      <span id="statusMsg"></span>
    </div>
  </section>

  <section id="resultSection" style="display:none">
    <div class="card">
      <h2 style="margin-top:0;color:var(--teal)">نتیجه دو محور مستقل</h2>
      <div class="grid" id="kpiGrid"></div>
    </div>
    <div class="card">
      <h3 style="margin-top:0;color:var(--teal)">یافته‌های موضعی و توضیحات جایگزین</h3>
      <div id="findingsBox"></div>
    </div>
    <div class="card">
      <h3 style="margin-top:0;color:var(--teal)">نقشه‌های تحلیلی تولیدشده</h3>
      <div class="maps" id="mapsBox"></div>
    </div>
    <div class="card">
      <h3 style="margin-top:0;color:var(--teal)">خروجی کامل JSON گزارش</h3>
      <pre id="rawJson"></pre>
    </div>
  </section>
</main>
<script>
document.getElementById('uploadBtn').onclick = async () => {
  const f = document.getElementById('fileInput').files[0];
  const msg = document.getElementById('statusMsg');
  if (!f) { msg.textContent = 'لطفاً ابتدا یک فایل انتخاب کنید.'; return; }
  msg.textContent = 'در حال ارسال و تحلیل...';
  const fd = new FormData();
  fd.append('file', f);
  const idem = 'ui-' + Date.now() + '-' + Math.random().toString(36).slice(2, 10);
  const res = await fetch('/v1/jobs', { method:'POST', headers:{ 'Idempotency-Key': idem }, body: fd });
  const data = await res.json();
  if (!res.ok) { msg.textContent = 'خطا (' + res.status + '): ' + (data.detail || JSON.stringify(data)); return; }
  msg.textContent = 'شناسه کار: ' + data.job_id + ' — دریافت گزارش...';
  const repRes = await fetch('/v1/jobs/' + data.job_id + '/report');
  const rep = await repRes.json();
  msg.textContent = 'تکمیل شد (' + rep.status + ')';
  renderReport(rep);
};

function renderReport(rep) {
  document.getElementById('resultSection').style.display = 'block';
  document.getElementById('kpiGrid').innerHTML = `
    <div class="kpi"><small>وضعیت کار</small><strong>${rep.status}</strong></div>
    <div class="kpi"><small>محور ۱: منشأ و پردازش (origin)</small><strong>${rep.origin}</strong></div>
    <div class="kpi"><small>مسیر ورود (capture_path)</small><strong>${rep.capture_path}</strong></div>
    <div class="kpi"><small>محور ۲: محتوا (content)</small><strong>${rep.content}</strong></div>
    <div class="kpi"><small>تعداد صفحات</small><strong>${rep.coverage.pages}</strong></div>
    <div class="kpi"><small>قوانین اجراشده / L6 خاموش</small><strong>${rep.coverage.executed_rules} / ${rep.coverage.disabled_l6_rules}</strong></div>
  `;
  const fb = document.getElementById('findingsBox');
  if (!rep.findings || rep.findings.length === 0) {
    fb.innerHTML = '<span class="badge b-ok">یافته موضعی مشکوک ثبت نشد</span>';
  } else {
    fb.innerHTML = '<table><thead><tr><th>صفحه</th><th>ناحیه</th><th>مختصات original_px</th><th>قوانین</th><th>توضیح جایگزین</th></tr></thead><tbody>' +
      rep.findings.map(x => `<tr><td>${x.page}</td><td>${x.field}</td><td dir="ltr">[${x.bbox.join(', ')}]</td><td dir="ltr">${x.rules.join(', ')}</td><td>${x.alternative}</td></tr>`).join('') +
      '</tbody></table>';
  }
  const mb = document.getElementById('mapsBox');
  mb.innerHTML = '';
  (rep.pages || []).forEach(p => {
    Object.entries(p.artifacts || {}).forEach(([k, v]) => {
      const fig = document.createElement('div');
      fig.innerHTML = `<div style="font-size:.82rem;margin-bottom:4px">صفحه ${p.page} — ${k}</div><img src="/v1/jobs/${rep.job_id}/artifacts/${v}" alt="${k}">`;
      mb.appendChild(fig);
    });
  });
  if (!mb.innerHTML) mb.innerHTML = '<span style="color:#526d7a">نقشه تحلیلی برای این فایل تولید نشد.</span>';
  document.getElementById('rawJson').textContent = JSON.stringify(rep, null, 2);
}
</script>
</body>
</html>
"""
