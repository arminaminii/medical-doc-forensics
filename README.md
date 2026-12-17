# سامانه تحلیل اصالت و تشخیص دستکاری اسناد و تصاویر پزشکی (`medical-doc-forensics`)

پیاده‌سازی کامل، ماژولار و آماده استقرار (Production-Ready) بر اساس مشخصات فنی **Guide.html** و کاتالوگ **۳۹۷ قانون** (`Rules.json`) در مراحل **L0 تا L7**.

## ویژگی‌های کلیدی معماری
- **اصل ۱ فایل = ۱ Job**: تحلیل کاملاً ایزوله روی فایل ورودی؛ بدون هیچ‌گونه استعلام بیرونی، بدون باز کردن لینک‌های QR، بدون مقایسه بین پرونده‌ها/کاربران و بدون صدور حکم حقوقی، تقلب یا بیمه‌ای.
- **دو محور خروجی مستقل**:
  - **محور منشأ (`origin`)**: `verified_capture | consistent_with_capture | processed | unknown` به همراه مسیر ثبت (`capture_path`) و تاریخچه رویدادها (`recorded | verified | inferred | unknown`) بدون فرض خودکار UTC برای زمان‌های فاقد منطقه زمانی.
  - **محور محتوا (`content`)**: `localized_change | suspicious | no_evidence | inconclusive` با `probability: null` تا زمان کالیبراسیون رسمی پایلوت.
- **پوشش کامل ۳۹۷ قانون (`Rules.json`)**:
  - **۳۹۰ قانون فعال** در مراحل `L0` (7)، `L1` (34)، `L2` (36)، `L3` (66)، `L4` (202)، `L5` (30) و `L7` (15).
  - **۷ قانون مرحله `L6` غیرفعال دائم** (`NOI-04`, `SIG-15`, `CRS-13`, `CRS-14`, `CRS-15`, `CRS-18`, `CRS-20`) با محافظت در سطح رجیستری و اعتبارسنج DAG.
- **معماری پلاگین DAG**: قرارداد `PluginSpec` با بررسی چرخه، وابستگی‌های داده، زمان‌بندی معکوس و آزادسازی بافرهای میانی پس از آخرین مصرف‌کننده.
- **سیاست ضدخطای مثبت مرحله `L7` (`QLT-01..15`)**: نبود EXIF و نام اپ اسکنر خنثی است؛ کیفیت پایین دلیل جعل نیست؛ خطای مدل/پلاگین هرگز به معنی «سالم» نیست؛ ادغام درون‌خانواده‌ای برای جلوگیری از شمارش مضاعف.
- **داشبورد کارشناس فارسی (RTL)**: رابط وب داخلی در مسیر `/` برای بارگذاری سند، مشاهده تفکیک دو محور، یافته‌ها، قوانین اجراشده و خروجی‌های گرافیکی.
- **قرارداد HTTP و صف تولید**: FastAPI با پشتیبانی از `Idempotency-Key` (`202`، `409` در تعارض محتوا، `413` حجم مازاد، `415` فرمت غیرمجاز، `429` + `Retry-After` هنگام فشار صف)، Celery + RabbitMQ با صف‌های ایزوله (`decode`, `pdf`, `cpu`, `gpu`, `dlq`) و متریک‌های Prometheus بدون برچسب PII.

## ساختار مخزن
```text
medical-doc-forensics/
├── config/
│   ├── rules_catalog.json       # کاتالوگ کامل ۳۹۷ قانون (Rules.json)
│   ├── policy_pilot.yaml        # پروفایل سیاست تصمیم‌گیری پایلوت
│   └── prometheus.yml           # تنظیمات جمع‌آوری متریک Prometheus
├── docs/
│   ├── ARCHITECTURE.md          # مستند معماری فنی
│   └── Guide.html               # سند مرجع طراحی سامانه
├── scripts/
│   └── capacity_calc.py         # ماشین‌حساب ظرفیت و منابع (بخش ۱۰ راهنما)
├── src/docforensics/
│   ├── api/                     # FastAPI (REST + داشبورد RTL کارشناس)
│   ├── core/                    # Enums، Schemas، مختصات، امنیت، متریک، Registry و DAG
│   ├── pipeline/                # JobContext، Aggregator، Policy L7 و Orchestrator
│   ├── plugins/                 # پلاگین‌های تحلیلی مراحل L0 تا L5
│   ├── storage/                 # Object Store تغییرناپذیر و پایگاه‌داده (PostgreSQL/SQLite)
│   └── worker/                  # صف‌های ایزوله Celery با الگوی idempotent
├── tests/
│   ├── fixtures.py              # تولیدکننده خودکار اسناد تست T01-T14
│   ├── test_acceptance_t01_t14.py  # هر ۱۴ سناریوی پذیرش بخش ۹ راهنما
│   ├── test_api_contract.py     # تست قرارداد HTTP (202/409/413/415/429/metrics)
│   └── test_registry_and_dag.py # تست پوشش ۳۹۷ قانون و ممنوعیت L6
├── Dockerfile
├── docker-compose.yml
├── Makefile
├── pyproject.toml
└── requirements.txt
```

## راه‌اندازی سریع (محلی)
```bash
pip install -r requirements.txt
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src uvicorn docforensics.api.app:app --host 0.0.0.0 --port 8000
```
سپس مرورگر را روی `http://127.0.0.1:8000/` (داشبورد فارسی کارشناس) یا `http://127.0.0.1:8000/docs` (مستندات OpenAPI) باز کنید.

## راه‌اندازی کامل با Docker Compose
```bash
docker compose up --build -d
```
سرویس‌ها: API (`8000`)، ورکرهای ایزوله (`decode`, `pdf`, `cpu`)، RabbitMQ (`5672`/`15672`)، PostgreSQL (`5432`)، Redis (`6379`) و Prometheus (`9090`).

## نقاط پایانی کلیدی API
- `POST /v1/jobs` — ارسال فایل (`multipart/form-data`) با هدر `Idempotency-Key`
- `GET /v1/jobs/{job_id}` — وضعیت کار و پوشش صفحات
- `GET /v1/jobs/{job_id}/report` — گزارش کامل JSON شامل دو محور، یافته‌ها، نتایج قوانین و نسخه‌ها
- `GET /v1/jobs/{job_id}/artifacts/{name}` — دریافت مشتقات گرافیکی (نقشه ELA، diff بازنگری‌ها و…)
- `GET /v1/rules` — فهرست ۳۹۷ قانون کاتالوگ و وضعیت فعال/غیرفعال
- `GET /health` و `GET /metrics` — سلامت سرویس و متریک‌های Prometheus (بدون PII)

## محاسبه ظرفیت (بخش ۱۰ راهنما)
```bash
python3 scripts/capacity_calc.py --files 20000 --pages 3 --hours 2
```
