# راهنمای مدل‌های متن‌باز SOTA و ONNX (GitHub / Hugging Face / Kaggle)

این سامانه به‌صورت پیش‌فرض کاملاً آفلاین و بدون نیاز به GPU کار می‌کند، اما برای دستیابی به بالاترین دقت و سرعت روی اسناد واقعی بیمه تکمیلی (عکس‌های چرخیده، چندسندی، فارسی/دست‌نویس و تشخیص دستکاری پیکسل‌به‌پیکسل)، قلاب‌های آماده (Plug-and-Play Hooks) برای بهترین مدل‌های متن‌باز زیر پیاده‌سازی شده است:

## ۱. تشخیص چرخش کل صفحه (`0° / 90° / 180° / 270°`)
- **مدل پیشنهادی**: `PaddlePaddle/PP-LCNet_x1_0_doc_ori` (دقت **۹۹.۰۶٪**، حجم **۶.۵ تا ۷ مگابایت** در فرمت ONNX)
- **منابع**:
  - Hugging Face: `https://huggingface.co/PaddlePaddle/PP-LCNet_x1_0_doc_ori`
  - نسخه آماده ONNX: `https://huggingface.co/monkt/paddleocr-onnx`
- **نحوه فعال‌سازی**: فایل ONNX را در مسیر زیر قرار دهید تا `l2_preprocess_v4.py` به‌صورت خودکار آن را جایگزین روش سریع تحلیلی (`word_component_axis`) کند:
  ```text
  $DOCFORENSICS_AI_WEIGHTS_DIR/PP-LCNet_x1_0_doc_ori.onnx
  ```

## ۲. OCR فوق‌سریع ONNX (پشتیبانی از فارسی/انگلیسی و اسناد چندتکه)
- **موتور پیشنهادی**: `RapidAI/RapidOCR` (مدل‌های PaddleOCR تبدیل‌شده به ONNXRuntime، تا چند برابر سریع‌تر از Tesseract روی CPU) و معماری بهینه `TurboOCR` (محدودسازی رزولوشن Detection به 1280px + استخراج Crop تمام‌کیفیت برای Recognition).
- **منابع**:
  - GitHub: `https://github.com/rapidai/rapidocr` (`pip install rapidocr onnxruntime`)
  - معماری مرجع: `https://github.com/aiptimizer/TurboOCR`
- **نحوه فعال‌سازی**: به محض نصب `rapidocr` یا `rapidocr-onnxruntime` در محیط Python، پلاگین `l3_ocr.py` به‌صورت خودکار ابتدا از RapidOCR استفاده می‌کند و در صورت عدم نصب، به Tesseract (`--psm 6` با fallback خودکار به `--psm 11` برای اسناد پراکنده/چندسندی) برمی‌گردد.

## ۳. جداسازی و اصلاح پرسپکتیو سند (Document Corner / Dewarping)
- **مدل‌های مرجع**:
  - `DocsaidLab/DocAligner` (`https://github.com/DocsaidLab/DocAligner` — لایسنس Apache-2.0، پیش‌بینی ۴ گوشه سند)
  - `UVDoc` (`https://github.com/tanguymagne/UVDoc-Dataset` — بازکردن خمیدگی کاغذ)
- **پیاده‌سازی فعلی در `l2_preprocess_v4.py`**: بخش‌بندی کروماتیک LAB برای تفکیک کاغذهای سفید/سرد از میزهای چوبی گرم یا فرش، استخراج `paper_mask` و شمارش اسناد متعدد در یک قاب (`sub_docs`, `is_multi_document`).

## ۴. تشخیص و مکان‌یابی دستکاری تصویر در مرحله L5 (GPU / ONNX)
برای فعال‌سازی L5 روی پرونده‌های مشکوک (فقط با Trigger از L1–L4، با Dynamic Batching در `l5_onnx_runner.py`):
- **TruFor** (CVPR 2023 — ترکیب RGB + `Noiseprint++` برای کشف کپی-پیست، اسپلایس و دستکاری روی اسناد فشرده‌شده):
  - Hugging Face: `https://huggingface.co/benjaik/trufor-ph2`
- **DocTamper** (CVPR 2023 — آموزش‌دیده اختصاصی روی دستکاری متون و اعداد اسناد):
  - GitHub: `https://github.com/qcf-568/DocTamper`
- **DiffNet** (۲۰۲۶ — ترکیب RGB + کوانتیزاسیون DCT + فیلترهای اختلاف صفر-مجموع، سرعت حدود `40.1 it/s`، تا ۷ برابر سریع‌تر از ADCD-Net):
  - Paper: `https://arxiv.org/html/2606.22285v1`
- **نحوه فعال‌سازی در L5**: فایل ONNX مدل (مانند `trufor.onnx` یا `doctamper.onnx`) را در پوشه `DOCFORENSICS_AI_WEIGHTS_DIR` قرار داده و متغیر `DOCFORENSICS_ENABLE_L5_AI=true` را تنظیم کنید.
