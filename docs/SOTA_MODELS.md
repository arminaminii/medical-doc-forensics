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

## ۵. تحلیل لایه‌بندی صفحه و جداسازی جدول، عکس پزشکی و مهر (v5 — Layout Segmentation)
- **مدل پیشنهادی**: `PP-DocLayoutV4-ONNX` (لایسنس Apache-2.0، حجم `136 MB` در FP32، تشخیص ۲۵ کلاس از جمله `image`، `table`، `seal`، `text` به همراه زاویه چرخش و پرسپکتیو صفحه) یا `DocLayout-YOLO` (مبتنی بر YOLOv10).
- **منابع**:
  - Hugging Face (`PP-DocLayoutV4-ONNX`): `https://huggingface.co/stefanj0/PP-DocLayoutV4-ONNX`
  - GitHub (`DocLayout-YOLO`): `https://github.com/opendatalab/DocLayout-YOLO`
- **نحوه فعال‌سازی**: فایل ONNX را در مسیر زیر قرار دهید تا قلاب `detect_layout_pp_doclayout_v4` در `l2_preprocess_v5.py` به‌صورت خودکار فعال شود و نواحی تصاویر پزشکی جاسازی‌شده (مانند عکس‌های اندوسکوپی/کاریوتایپ) و خطوط جداول را از ناحیه متن تفکیک کند:
  ```text
  $DOCFORENSICS_AI_WEIGHTS_DIR/PP-DocLayoutV4.onnx
  ```

## ۶. تشخیص مستقل مهر، امضا و چک‌باکس (v5 — Stamp / Seal / Signature / Checkbox)
- **مدل پیشنهادی**: `RF-DETR Stamp/Signature/Checkbox Detector` (لایسنس Apache-2.0، حجم `55 MB` در FP16 ONNX، آموزش‌دیده روی ۹٬۴۰۰ تصویر واقعی).
- **منابع**:
  - Hugging Face (مدل اصلی): `https://huggingface.co/bluecopa/rf-detr-stamp-signature-detector`
  - Hugging Face (نسخه ONNX): `https://huggingface.co/Nurtugang/rf-detr-stamp-signature-detector-onnx`
- **نحوه فعال‌سازی**: فایل ONNX را در مسیر زیر قرار دهید تا قلاب `detect_stamps_rf_detr` در `l2_preprocess_v5.py` در کنار تحلیلگر کروماتیک داخلی مهر خیس (`analyze_stamps_and_seals`) فعال شود:
  ```text
  $DOCFORENSICS_AI_WEIGHTS_DIR/rf_detr_stamp_signature.onnx
  ```

## ۷. خواندن فوق‌سریع بارکد ۱بعدی و QR کد (v5 — Barcode & QR Verification)
- **موتور پیشنهادی**: `ZXing-C++` (`zxing-cpp`، پیاده‌سازی C++20 با میانگین زمان اجرا حدود `8.6 ms` برای هر تصویر، پشتیبانی از Code128، EAN، QR، DataMatrix).
- **منبع**:
  - GitHub: `https://github.com/zxing-cpp/zxing-cpp` (`pip install zxing-cpp`)
- **نحوه فعال‌سازی**: به محض نصب `zxing-cpp`، تابع `read_barcodes_and_qr` در `l2_preprocess_v5.py` به‌صورت خودکار از آن استفاده می‌کند و در صورت عدم نصب، از `cv2.QRCodeDetector` داخلی OpenCV بهره می‌برد.
