# سامانه تحلیل اصالت و تشخیص دستکاری اسناد و تصاویر پزشکی (`medical-doc-forensics` — نسخه ۵)

پیاده‌سازی کامل، ماژولار و آماده استقرار (Production-Ready) بر اساس مشخصات فنی **Guide.html** و کاتالوگ **۳۹۷ قانون** (`Rules.json`) در مراحل **L0 تا L7**.

## ویژگی‌های کلیدی معماری
- **اصل ۱ فایل = ۱ Job**: تحلیل کاملاً ایزوله روی فایل ورودی؛ بدون هیچ‌گونه استعلام بیرونی، بدون باز کردن لینک‌های QR، بدون مقایسه بین پرونده‌ها/کاربران و بدون صدور حکم حقوقی، تقلب یا بیمه‌ای.
- **سه محور خروجی مستقل**:
  - **محور منشأ (`origin`)**: `verified_capture | consistent_with_capture | processed | unknown` به همراه مسیر ثبت (`capture_path`) و تاریخچه رویدادها (`recorded | verified | inferred | unknown`) بدون فرض خودکار UTC برای زمان‌های فاقد منطقه زمانی.
  - **محور محتوا (`content`)**: `localized_change | suspicious | no_evidence | inconclusive` به همراه **درصد احتمال مشکوک بودن (`suspicion_percent` با برچسب شفاف `تخمینی شواهد` یا `کالیبره‌شده`)**، حفظ `probability: null` تا کالیبراسیون رسمی پایلوت، و ثبت شفاف قوانین سرکوب‌شده مکانیکی در `shadow_results`.
  - **محور کفایت ارزیابی (`assessability`)**: `sufficient | partial | insufficient` برای تفکیک نبودِ شواهد دستکاری از کمبود کیفیت/رزولوشن یا بریدگی سند.
- **پوشش کامل ۳۹۷ قانون (`Rules.json`)**:
  - **۳۹۰ قانون فعال** در مراحل `L0` (7)، `L1` (34)، `L2` (36)، `L3` (66)، `L4` (202)، `L5` (30) و `L7` (15).
  - **۷ قانون مرحله `L6` غیرفعال دائم** (`NOI-04`, `SIG-15`, `CRS-13`, `CRS-14`, `CRS-15`, `CRS-18`, `CRS-20`) با محافظت در سطح رجیستری و اعتبارسنج DAG.
- **سخت‌کاری دنیای واقعی نسخه ۵ (`l2_preprocess_v4/v5`)**: پوست‌کنی مستقیم تصاویر خام PDF (`['/FlateDecode', '/DCTDecode']`) بدون بزرگ‌نمایی مصنوعی، تشخیص خطوط درام پرینتر/فتوکپی با خط‌پایه میانه، جداسازی برگه‌های متعدد از میز چوبی با گارد دوقطبی، تحلیل مهر خیس آبی/قرمز، خواندن بارکد/QR و قلاب‌های آماده ONNX (`docs/SOTA_MODELS.md`).
- **معماری پلاگین DAG**: قرارداد `PluginSpec` با بررسی چرخه، وابستگی‌های داده، زمان‌بندی معکوس و آزادسازی بافرهای میانی پس از آخرین مصرف‌کننده.
- **سیاست ضدخطای مثبت مرحله `L7` (`QLT-01..15`)**: نبود EXIF و نام اپ اسکنر خنثی است؛ کیفیت پایین دلیل جعل نیست؛ خطای مدل/پلاگین هرگز به معنی «سالم» نیست؛ ادغام درون‌خانواده‌ای برای جلوگیری از شمارش مضاعف.
- **داشبورد کارشناس فارسی (RTL)**: رابط وب داخلی در مسیر `/` با کارت‌های KPI (سه محور مستقل + **درصد احتمال مشکوک بودن** با رنگ‌بندی وضعیت)، **هیتمپ شفاف اختصاصی فقط روی نواحی مشکوک (`suspicious_heatmap` بدون پوشش صفحات سالم)**، کادر یافته‌ها، پیش‌نمایش چندصفحه‌ای، کاوشگر قوانین و گزارش چاپی.
- **قرارداد HTTP و صف تولید**: FastAPI با پشتیبانی از `Idempotency-Key` (`202`، `409` در تعارض محتوا، `413` حجم مازاد، `415` فرمت غیرمجاز، `429` + `Retry-After` هنگام فشار صف)، Celery + RabbitMQ با صف‌های ایزوله (`decode`, `pdf`, `cpu`, `gpu`, `dlq`) و متریک‌های Prometheus بدون برچسب PII.

## ساختار مخزن
```text
medical-doc-forensics/
├── config/
│   ├── rules_catalog.json          # کاتالوگ کامل ۳۹۷ قانون (Rules.json)
│   ├── policy_pilot.yaml           # پروفایل سیاست تصمیم‌گیری پایلوت
│   └── prometheus.yml              # تنظیمات جمع‌آوری متریک Prometheus
├── docs/
│   ├── ARCHITECTURE.md             # مستند معماری فنی
│   ├── Guide.html                  # سند مرجع طراحی سامانه
│   └── SOTA_MODELS.md              # راهنمای مدل‌های متن‌باز ONNX (PP-LCNet, RapidOCR, PP-DocLayoutV4, RF-DETR, ZXing)
├── scripts/
│   ├── batch_eval.py               # ارزیابی موازی دسته‌ای پوشه اسناد + خروجی CSV و FPR/TPR
│   ├── benchmark.py                # بنچمارک سرعت مراحل
│   ├── capacity_calc.py            # ماشین‌حساب ظرفیت و منابع (بخش ۱۰ راهنما)
│   └── train_calibration.py        # آموزش مدل کالیبراسیون احتمال از داده‌های پایلوت
├── src/docforensics/
│   ├── api/                        # FastAPI (REST + داشبورد RTL کارشناس)
│   ├── core/                       # Enums، Schemas، مختصات، امنیت، متریک، Registry و DAG
│   ├── pipeline/                   # JobContext، Aggregator، Calibration، Policy L7 و Orchestrator
│   ├── plugins/                    # پلاگین‌های تحلیلی مراحل L0 تا L5 (شامل l2_preprocess_v4/v5)
│   ├── storage/                    # Object Store تغییرناپذیر (Local/S3) و پایگاه‌داده (PostgreSQL/SQLite)
│   └── worker/                     # صف‌های ایزوله Celery، OutboxRelay و RetentionCleaner
├── tests/                          # ۴۸ تست واحد و یکپارچه (T01-T14، API، DAG، v2، v3، v4، v5)
├── Dockerfile
├── docker-compose.yml
├── Makefile
├── pyproject.toml
└── requirements.txt
```

## راهنمای کامل نصب و اجرا

### ۱. دریافت پروژه و نصب وابستگی‌ها
```bash
git clone https://github.com/arminaminii/medical-doc-forensics.git
cd medical-doc-forensics

# ساخت و فعال‌سازی محیط مجازی (لینوکس / مک)
python3 -m venv .venv
source .venv/bin/activate

# روی ویندوز (PowerShell) به‌جای دو خط بالا:
# python -m venv .venv
# .\.venv\Scripts\Activate.ps1

pip install --upgrade pip
pip install -r requirements.txt
```

**شتاب‌دهنده‌های اختیاری نسخه ۵ (توصیه‌شده برای سرعت ۳ تا ۵ برابری OCR و خواندن بارکد ۱بعدی):**
```bash
pip install rapidocr onnxruntime zxing-cpp
```

**نصب Tesseract فارسی/انگلیسی (موتور OCR پشتیبان در صورت عدم نصب RapidOCR):**
- **Ubuntu / Debian**:
  ```bash
  sudo apt-get update && sudo apt-get install -y tesseract-ocr tesseract-ocr-fas tesseract-ocr-eng
  ```
- **macOS**:
  ```bash
  brew install tesseract tesseract-lang
  ```
- **Windows**: نصب از [UB-Mannheim Tesseract](https://github.com/UB-Mannheim/tesseract/wiki) با انتخاب بسته زبان `Persian (fas)`.

### ۲. اجرای سرور API و داشبورد فارسی کارشناس (محلی)
- **لینوکس / مک**:
  ```bash
  PYTHONPATH=src uvicorn docforensics.api.app:app --host 0.0.0.0 --port 8000
  ```
- **ویندوز (PowerShell)**:
  ```powershell
  $env:PYTHONPATH="src"
  uvicorn docforensics.api.app:app --host 0.0.0.0 --port 8000
  ```

پس از اجرا، آدرس‌های زیر در دسترس هستند:
- **داشبورد فارسی کارشناس (RTL)**: `http://127.0.0.1:8000/`
- **مستندات تعاملی OpenAPI (Swagger)**: `http://127.0.0.1:8000/docs`
- **سلامت سرویس و متریک‌ها**: `http://127.0.0.1:8000/health` و `http://127.0.0.1:8000/metrics`

### ۳. ارسال یک فایل نمونه به API از خط فرمان
```bash
curl -X POST "http://127.0.0.1:8000/v1/jobs" \
  -H "Idempotency-Key: test-001" \
  -F "file=@sample.pdf"
```

### ۴. اجرای ارزیابی دسته‌ای روی پوشه پرونده‌ها (`batch_eval.py`)
از پوشه ساده یا پوشه برچسب‌دار با زیرپوشه‌های `clean/` و `tampered/` پشتیبانی می‌کند:
```bash
PYTHONPATH=src python3 scripts/batch_eval.py /path/to/docs_folder --workers 4 --out-csv report.csv
```
*(برای فعال‌سازی `Fast-Path` روی پرونده‌های سالم، فلگ `--fast-path` را اضافه کنید.)*

### ۵. اجرای مجموعه کامل تست‌های خودکار (۴۸ تست)
- **لینوکس / مک**:
  ```bash
  PYTHONPATH=src python3 -m unittest discover -s tests -v
  ```
- **ویندوز (PowerShell)**:
  ```powershell
  $env:PYTHONPATH="src"
  python -m unittest discover -s tests -v
  ```

### ۶. راه‌اندازی کامل تجاری با Docker Compose
شامل API (`8000`)، ورکرهای ایزوله Celery (`decode`, `pdf`, `cpu`)، RabbitMQ (`5672`/`15672`)، PostgreSQL (`5432`)، Redis (`6379`) و Prometheus (`9090`):
```bash
cp .env.example .env
docker compose up --build -d

# مشاهده لاگ‌های سرویس API
docker compose logs -f api

# توقف و پاک‌سازی کانتینرها
docker compose down
```

## نقاط پایانی کلیدی API
- `POST /v1/jobs` — ارسال فایل (`multipart/form-data`) با هدر `Idempotency-Key`
- `GET /v1/jobs` — فهرست پرونده‌های پردازش‌شده
- `GET /v1/jobs/{job_id}` — وضعیت کار و پوشش صفحات
- `GET /v1/jobs/{job_id}/report` — گزارش کامل JSON شامل سه محور مستقل، `suspicion_percent`، یافته‌ها، `shadow_results`، نتایج قوانین و نسخه‌ها
- `GET /v1/jobs/{job_id}/artifacts/{name}` — دریافت مشتقات گرافیکی (هیتمپ شفاف نواحی مشکوک `suspicious_heatmap`، diff بازنگری‌ها و…)
- `GET /v1/rules` — فهرست ۳۹۷ قانون کاتالوگ و وضعیت فعال/غیرفعال
- `GET /health` و `GET /metrics` — سلامت سرویس و متریک‌های Prometheus (بدون PII)

## محاسبه ظرفیت (بخش ۱۰ راهنما)
```bash
python3 scripts/capacity_calc.py --files 20000 --pages 3 --hours 2
```
