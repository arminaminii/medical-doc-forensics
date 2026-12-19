"""Complete Persian (Farsi) Forensic Catalog & Report Enricher for all 397 Rules.

Translates every rule prefix, specific localized tampering rule, verdict axis,
assessability reason, and measured numeric evidence into clear, executive-grade
Persian explanations for insurance reviewers.
"""

from __future__ import annotations

from typing import Any, Dict, List

VERDICT_CONTENT_FA: Dict[str, str] = {
    "localized_change": "تغییر و دستکاری موضعی تاییدشده",
    "suspicious": "مشکوک به دستکاری محتوا (نیازمند بررسی دقیق)",
    "no_evidence": "بدون شواهد دستکاری محتوا",
    "inconclusive": "نامشخص (کیفیت یا شواهد ناکافی برای قضاوت قطعی)",
}

VERDICT_ORIGIN_FA: Dict[str, str] = {
    "verified_capture": "ثبت اصیل و تاییدشده (امضا/اثبات معتبر)",
    "consistent_with_capture": "سازگار با ثبت مستقیم دوربین یا اسکنر",
    "processed": "فایل پردازش یا بازذخیره‌شده (PDFساز / ویرایشگر / پیام‌رسان)",
    "unknown": "منشأ ثبت نامشخص (نبود متادیتا دلیل جعل نیست)",
}

CAPTURE_PATH_FA: Dict[str, str] = {
    "camera_photo": "عکس موبایل / دوربین",
    "scan": "اسکنر / کپی دیجیتال",
    "screenshot": "اسکرین‌شات مستقیم صفحه",
    "screen_recapture": "عکس‌برداری از روی صفحه نمایش (مانیتور/موبایل)",
    "born_digital_pdf": "PDF دیجیتال تولیدشده توسط سیستم",
    "unknown": "مسیر ثبت نامشخص",
}

ASSESSABILITY_FA: Dict[str, str] = {
    "sufficient": "کافی برای ارزیابی دقیق",
    "partial": "ارزیابی نسبی (بخشی از صفحه محدودیت کیفی دارد)",
    "insufficient": "ناکافی برای قضاوت قطعی (درخواست تصویر باکیفیت‌تر)",
}

SEVERITY_FA: Dict[str, str] = {
    "high": "شدید (بحرانی)",
    "moderate": "متوسط (مشکوک)",
    "low": "ضعیف (هشدار)",
}

ASSESSABILITY_REASON_FA: Dict[str, str] = {
    "multi_document_collage": "وجود چند برگه در یک قاب عکس (کاهش رزولوشن مؤثر هر مدرک)",
    "low_effective_resolution_per_document": "رزولوشن مؤثر پایین سند (عرض یا تعداد پیکسل کم)",
    "moderate_resolution_per_document": "رزولوشن متوسط سند",
    "mechanical_printer_or_photocopy_banding": "وجود خطوط مکانیکی ناشی از درام پرینتر یا فتوکپی",
    "document_edge_clipped": "بریدگی بخشی از لبه یا حاشیه سند",
    "faded_or_low_contrast_print": "چاپ کم‌رنگ یا کنتراست پایین سند",
    "possible_document_overlap": "احتمال هم‌پوشانی برگه‌ها در یک تصویر",
}

ALTERNATIVE_FA: Dict[str, str] = {
    "pure_grayscale_patch_or_heavy_desaturation": "چاپ کاملاً سیاه‌وسفید موضعی یا بی‌رنگ‌سازی شدید در همان ناحیه",
    "local_print_or_scan_contrast_jump": "تغییر ناگهانی کنتراست چاپ یا اسکنر در همان ناحیه",
    "scanner_background_whitening": "سفیدسازی خودکار پس‌زمینه توسط نرم‌افزار اسکنر",
    "font_substitution_or_scan_blur": "تغییر فونت فرم اصلی یا تاری موضعی اسکن",
    "benign_pdf_resave_or_annotation": "ذخیره‌سازی مجدد معمولی PDF یا افزودن یادداشت مجاز",
    "ocr_digit_misread_or_foreign_id": "خطای خوانش یک رقم توسط OCR یا شناسه اتباع غیرملی",
    "discount_tax_or_ocr_digit_misread": "وجود تخفیف/مالیات خارج از جدول یا خطای خوانش رقم در OCR",
    "compound_scan_and_ocr_artifact": "تلفیق همزمان نویز اسکن و خطای خوانش متن",
    "low_quality_thermal_or_handwriting": "کیفیت پایین چاپ حرارتی یا متن دست‌نویس",
}

# Detailed Persian explanations for key high-impact forensic rules
SPECIFIC_RULES_FA: Dict[str, Dict[str, str]] = {
    "BND-07": {
        "title": "ناهنجاری کروماتیک جوهر و چسباندن متن دیجیتال",
        "desc": "رنگ‌مایگی (کروماتیک) جوهر در این کادر به صفر یا نزدیک صفر افت کرده در حالی که تمام خطوط واقعی اطراف در اسکن رنگی دارای نویز کروماتیک طبیعی هستند؛ این الگو نشانه قوی پاک‌کردن و تایپ یا چسباندن متن دیجیتال خالص (R=G=B) روی سند است.",
    },
    "BND-10": {
        "title": "گسستگی مرز نویز پس‌زمینه (وصله یا پاک‌شدگی موضعی)",
        "desc": "تفاوت آماری بسیار شدید بین بافت نویز داخل این کادر و حلقه پیرامونی آن مشاهده شد که معمولاً بر اثر کپی-پیست، پوشاندن متن قبلی یا ویرایش پیکسلی رخ می‌دهد.",
    },
    "ERP-08": {
        "title": "افت ناگهانی کف نویز (پاک‌شدگی دیجیتال / لاک سفید)",
        "desc": "بافت طبیعی کاغذ در این ناحیه کاملاً مسطح و بی‌نویز شده است که می‌تواند ناشی از پاک‌کردن متن یا رقم قبلی با رنگ سفید یکدست باشد.",
    },
    "FNT-04": {
        "title": "اختلاف غیرعادی ضخامت قلم (Stroke Width)",
        "desc": "ضخامت خطوط حروف یا ارقام در این کادر نسبت به سایر متون هم‌تراز همان صفحه اختلاف معنادار دارد و احتمال جایگزینی رقم یا کلمه با فونت دیگر را مطرح می‌کند.",
    },
    "FNT-14": {
        "title": "اختلاف هندسه و شکل حروف (ممان‌های Hu)",
        "desc": "شکل هندسی حروف/ارقام این فیلد با الگوی همتایان همان صفحه ناهمخوان است.",
    },
    "FAR-03": {
        "title": "اختلاط غیرعادی ارقام فارسی و لاتین در یک سند",
        "desc": "در کنار هم قرار گرفتن ارقام فارسی/عربی و لاتین به‌صورت ناهماهنگ در فیلدهای عددی که اغلب هنگام ویرایش دستی مبلغ یا کد ملی رخ می‌دهد.",
    },
    "FAR-09": {
        "title": "نامعتبر بودن رقم کنترلی کد ملی (الگوریتم رسمی Mod-11)",
        "desc": "کد ملی ۱۰ رقمی ثبت‌شده در سند با الگوریتم رسمی رقم کنترلی کد ملی ایران همخوانی ندارد؛ این ناهنجاری معمولاً هنگام تایپ دستی یا جعل کد ملی بیمار رخ می‌دهد.",
    },
    "CRS-05": {
        "title": "اختلاف بین لایه متنی داخلی PDF و تصویر قابل مشاهده (OCR)",
        "desc": "متن استخراج‌شده از لایه داخلی PDF با آنچه عملاً روی صفحه دیده می‌شود متفاوت است؛ این حالت می‌تواند نشانه وجود متن پنهان قدیمی یا پوشاندن بخشی از سند باشد.",
    },
    "CRS-08": {
        "title": "برش هدفمند سربرگ، حذف هویت یا خالی بودن نام بیمار",
        "desc": "سربرگ رسید از لبه بالا بریده شده یا فاقد نام بیمار و کد ملی معتبر ۱۰ رقمی است؛ این الگو یکی از نشانه‌های رایج ارائه رسید شخص دیگر یا حذف عمدی مشخصات هویتی است.",
    },
    "CRS-09": {
        "title": "تکرار مضاعف دارو یا تداخل/تکرار درمانی هم‌خانواده (SIU)",
        "desc": "یک داروی فعال دو بار در ردیف‌های جداگانه یک رسید ثبت شده یا دو داروی هم‌خانواده پرریسک (مانند دو SSRI هم‌زمان) در یک نسخه تجویز شده‌اند.",
    },
    "CRS-12": {
        "title": "تضاد تاریخ بین صفحات یا ناهماهنگی تقویم شمسی و میلادی",
        "desc": "تاریخ‌های درج‌شده در صفحات مختلف پرونده با یکدیگر فاصله غیرعادی دارند یا تاریخ تقویم میلادی/کوتاه با سال شمسی پرونده همخوانی ندارد.",
    },
    "CRS-10": {
        "title": "عدم همخوانی محاسباتی جمع مبالغ فاکتور / رسید",
        "desc": "مبلغ درج‌شده در سطر جمع کل با مجموع ردیف‌های مبلغ ستون متناظر همخوانی ندارد؛ احتمال دستکاری دستی یکی از اقلام یا مبلغ نهایی وجود دارد.",
    },
    "CRS-11": {
        "title": "تایید همزمان دستکاری بصری و تناقض محتوایی در سند",
        "desc": "دو سیگنال مستقل (ناهنجاری پیکسلی/کروماتیک و عدم همخوانی محتوایی/محاسباتی) همزمان روی این پرونده فعال شده‌اند که شواهد دستکاری را تقویت می‌کند.",
    },
    "FAR-11": {
        "title": "تضاد یا نامعتبر بودن تاریخ شمسی / میلادی",
        "desc": "تاریخ ثبت‌شده از نظر تقویم شمسی نامعتبر است یا با تاریخ میلادی دستگاه پزشکی در همان فایل همخوانی ندارد.",
    },
    "REV-05": {
        "title": "تغییر محتوا بین بازنگری‌های داخلی PDF (Incremental Update)",
        "desc": "در تاریخچه داخلی فایل PDF بیش از یک بازنگری وجود دارد و مقایسه تصویری نشان می‌دهد متن یا عددی در نسخه جدید تغییر کرده است.",
    },
    "PDF-12": {
        "title": "متن پنهان یا لایه پوشاننده در ساختار PDF",
        "desc": "متن قدیمی زیر یک کادر رنگی/سفید پنهان شده یا به‌صورت نامرئی در لایه متنی PDF باقی مانده است.",
    },
    "PDF-13": {
        "title": "حاشیه/Annotation با اثر بصری روی محتوای سند",
        "desc": "یک شیء Annotation روی محتوای سند قرار گرفته که می‌تواند بخشی از متن یا عدد اصلی را بپوشاند یا تغییر دهد.",
    },
    "CPM-12": {
        "title": "تشخیص کپی-موو (تکرار عین‌به‌عین بخش تصویر)",
        "desc": "تطابق کلیدواژه‌های تصویری (ORB) نشان‌دهنده کپی شدن یک بخش از سند در نقطه‌ای دیگر از همان صفحه است.",
    },
    "OCR-08": {
        "title": "افت شدید اطمینان خوانش OCR در نواحی حساس",
        "desc": "برخی فیلدهای کلیدی (مبلغ، تاریخ یا شناسه) به دلیل تاری، چاپ حرارتی ضعیف یا دستکاری با اطمینان پایین خوانده شده‌اند.",
    },
    "ERP-03": {
        "title": "کادر پاک‌کن دیجیتال و هاله سفیدکاری (V8-IMI-02)",
        "desc": "یک مستطیل سفید غیرطبیعی و یکنواخت روی بافت کاغذ شناسایی شده که معمولاً برای پوشاندن مبلغ یا نام اصلی پیش از درج متن جعلی به کار می‌رود.",
    },
    "BND-09": {
        "title": "واگرایی موضعی باقی‌مانده نویز فرکانس‌بالا / اثر هوش مصنوعی (V8-NOI-01 / V8-NOI-04)",
        "desc": "فیلتر SRM نشان می‌دهد الگوی نویز میکروسکوپی این ناحیه با بافت کل سند ناهمخوان است (نشانه وصله‌کاری یا ترمیم هوش مصنوعی).",
    },
    "CPM-02": {
        "title": "کلون‌سازی و کپی-پیست تاییدشده با همبستگی پیکسلی (V8-CPI-01)",
        "desc": "یک بخش از صفحه عیناً در نقطه‌ای دیگر از همان سند کپی و چسبانده شده است (تاییدشده با نقاط کلیدی ORB و همبستگی NCC).",
    },
    "CPM-08": {
        "title": "ارسال تکراری صفحه یا رسید یکسان در یک پرونده چندصفحه‌ای (V8-CPI-02)",
        "desc": "اثرانگشت ادراکی (dHash) نشان می‌دهد دو صفحه در این فایل PDF عملاً یکسان هستند (ریسک ثبت تکراری خسارت).",
    },
    "SIG-01": {
        "title": "مهر دیجیتال چسبانده‌شده با یکنواختی غیرطبیعی جوهر (V8-STP-01)",
        "desc": "رنگ و اشباع مهر فاقد تغییرات طبیعی جوهر خیس و بافت کاغذ است که نشانه چسباندن تصویر دیجیتال مهر است.",
    },
    "CRS-06": {
        "title": "عدم تطابق محتوای بارکد/QR با کد رهگیری چاپی سند (V8-BAR-01 / V8-BAR-02)",
        "desc": "شناسه خوانده‌شده از بارکد یا QR (به‌صورت کاملاً آفلاین) با سریال یا کد پیگیری چاپ‌شده روی برگه مغایرت دارد.",
    },
    "CRS-09": {
        "title": "ثبت تکراری قلم دارو/خدمت یا هم‌مکانی خطای فونت و مرز نویز (V8-MED-06)",
        "desc": "تکرار عین‌به‌عین یک ردیف دارو و مبلغ در یک نسخه یا هم‌زمانی ناهنجاری فونت و مرز پیکسلی شناسایی شد.",
    },
    "REC-02": {
        "title": "الگوی تداخل شبکه‌ای (Moiré) عکس‌برداری از نمایشگر",
        "desc": "وجود قله فرکانسی باریک ناشی از عکس‌برداری موبایل از روی صفحه مانیتور یا گوشی دیگر.",
    },
}

# Family-level Persian fallback covering ALL 397 rules cleanly
FAMILY_FA: Dict[str, Dict[str, str]] = {
    "ING": {"name": "ورودی و امنیت فایل (L0)", "desc": "بررسی فرمت واقعی، سلامت باینری، اندازه و امنیت فایل ورودی"},
    "MET": {"name": "متادیتا و EXIF (L1)", "desc": "تحلیل برچسب‌های دوربین، نرم‌افزار سازنده و تاریخ‌های فایل"},
    "PRV": {"name": "اصالت و امضای دیجیتال (L1)", "desc": "بررسی امضای رمزنگاری PDF و گواهی‌های اصالت"},
    "PDF": {"name": "ساختار داخلی PDF (L1)", "desc": "تحلیل اشیاء داخلی، فونت‌ها، لایه‌ها و ضمائم PDF"},
    "REV": {"name": "بازنگری‌های تاریخچه PDF (L1/L4)", "desc": "بررسی نسخه‌های قبلی و تغییرات تدریجی درون فایل PDF"},
    "BIN": {"name": "ساختار باینری عمیق (L4)", "desc": "تحلیل داده‌های اضافه‌شده در انتهای فایل و استریم‌های باینری"},
    "JPG": {"name": "فشرده‌سازی و ELA در JPEG (L2/L4)", "desc": "تحلیل جداول کوانتیزاسیون، فشرده‌سازی مجدد و نقشه خطای ELA"},
    "PNG": {"name": "ساختار و تکه‌های PNG (L2)", "desc": "بررسی ساختار داخلی چانک‌های PNG و کانال آلفا"},
    "RST": {"name": "پایه پیکسلی و کیفیت تصویر (L2)", "desc": "بررسی وضوح، روشنایی، کنتراست و یکنواختی سطح کاغذ"},
    "RES": {"name": "رزولوشن و بازنمونه‌برداری (L2/L4)", "desc": "تشخیص تغییر اندازه موضعی یا بزرگ‌نمایی مصنوعی بخش‌هایی از سند"},
    "CAP": {"name": "مسیر ثبت و دستگاه (L2)", "desc": "تشخیص تفاوت عکس موبایل، اسکنر، رسید حرارتی و سند دیجیتال"},
    "REC": {"name": "تشخیص بازثبت و اسکرین‌شات (L2)", "desc": "تفکیک اسکرین‌شات مستقیم از عکس‌برداری روی مانیتور"},
    "OCR": {"name": "استخراج متن و خوانایی (L3)", "desc": "استخراج جعبه‌های متنی، تشخیص فیلدهای حساس و سنجش خوانایی"},
    "FNT": {"name": "تایپوگرافی و هندسه حروف (L3)", "desc": "مقایسه ضخامت قلم، ارتفاع، فاصله و شکل حروف هم‌گروه در صفحه"},
    "GEO": {"name": "تراز هندسی و ستون‌بندی (L3)", "desc": "بررسی خط پایه سطرها، زاویه چرخش و هم‌ترازی جدول"},
    "FAR": {"name": "قوانین اختصاصی فارسی و تقویم (L3)", "desc": "بررسی ارقام فارسی/لاتین، تاریخ شمسی/میلادی و کاراکترهای مخفی"},
    "NOI": {"name": "تحلیل نویز حسگر و پس‌زمینه (L4)", "desc": "سنجش یکنواختی الگوی نویز دوربین یا اسکنر در سراسر صفحه"},
    "ELA": {"name": "تحلیل سطح خطای فشرده‌سازی (L4)", "desc": "مقایسه نرخ خطای بازفشرده‌سازی بین نواحی مختلف تصویر"},
    "BND": {"name": "تحلیل مرز و گسستگی موضعی (L4)", "desc": "کشف مرزهای غیرطبیعی نویز یا رنگ اطراف نواحی ویرایش‌شده"},
    "ERP": {"name": "کشف پاک‌شدگی و جایگزینی (L4)", "desc": "شناسایی پاک‌کردن متن قبلی و پوشاندن پس‌زمینه"},
    "CPM": {"name": "کشف کپی-موو و تکرار (L4)", "desc": "یافتن نواحی کپی‌شده از یک بخش سند به بخش دیگر"},
    "COL": {"name": "تحلیل رنگ و کانال‌های کروماتیک (L4)", "desc": "سنجش همخوانی رنگ جوهر، کاغذ و کانال‌های رنگی"},
    "FRQ": {"name": "تحلیل حوزه فرکانس و FFT (L4)", "desc": "بررسی طیف فرکانسی تصویر برای تشخیص ویرایش یا بازثبت"},
    "STA": {"name": "تحلیل آماری پیکسل‌ها (L4)", "desc": "سنجش توزیع آماری هیستوگرام و گرادیان‌های غیرطبیعی"},
    "SIG": {"name": "تحلیل مهر و امضا (L4/L5)", "desc": "بررسی ویژگی‌های فیزیکی مهر خیس و امضا"},
    "CRS": {"name": "تطبیق شواهد متقاطع (L4)", "desc": "بررسی همخوانی بین لایه متنی PDF، OCR و تصویر رندرشده"},
    "RND": {"name": "تطبیق رندر و نمایش (L4)", "desc": "کشف اختلاف بین آنچه نمایش داده می‌شود و آنچه در داده خام است"},
    "AI": {"name": "مدل‌های تخصصی عصبی (L5)", "desc": "مکان‌یابی دستکاری با مدل‌های عمیق ONNX (TruFor/DocTamper)"},
    "QLT": {"name": "سیاست ضدخطای کاذب و کیفیت (L7)", "desc": "جلوگیری از خطای مثبت روی فایل‌های سالم کم‌کیفیت یا بی‌متادیتا"},
}


def describe_rule_fa(rule_id: str, fallback_title: str = "") -> Dict[str, str]:
    """Return Persian title, family label, and clear forensic explanation for any of the 397 rules."""
    prefix = rule_id.split("-")[0] if "-" in rule_id else rule_id
    fam = FAMILY_FA.get(prefix, {"name": f"خانواده {prefix}", "desc": "بررسی تخصصی اصالت سند"})
    if rule_id in SPECIFIC_RULES_FA:
        sp = SPECIFIC_RULES_FA[rule_id]
        return {"rule_id": rule_id, "family_fa": fam["name"], "title_fa": sp["title"], "desc_fa": sp["desc"]}
    return {
        "rule_id": rule_id,
        "family_fa": fam["name"],
        "title_fa": fallback_title or f"قانون {rule_id} — {fam['name']}",
        "desc_fa": fam["desc"],
    }


def _format_evidence_fa(raw_val: Any) -> str:
    if not isinstance(raw_val, dict):
        return ""
    parts: List[str] = []
    if "national_id" in raw_val:
        parts.append(
            f"کد ملی «{raw_val['national_id']}» دارای رقم کنترلی {raw_val.get('actual_check_digit')} است در حالی که رقم کنترلی معتبر باید {raw_val.get('expected_check_digit')} باشد"
        )
    if "printed_total" in raw_val and "computed_sum" in raw_val:
        parts.append(
            f"مبلغ جمع کل درج‌شده ({raw_val['printed_total']:,}) با مجموع محاسبه‌شده ردیف‌ها ({raw_val['computed_sum']:,}) به میزان {raw_val.get('difference', 0):,} واحد اختلاف دارد"
        )
    if raw_val.get("chronology_issues"):
        msgs = [c.get("message_fa", "") for c in raw_val["chronology_issues"] if c.get("message_fa")]
        if msgs:
            parts.append("؛ ".join(msgs))
    if "ink_chroma" in raw_val and "neighbor_ink_chroma" in raw_val:
        parts.append(
            f"کروماتیک جوهر در این کادر برابر {raw_val['ink_chroma']} در مقایسه با {raw_val['neighbor_ink_chroma']} در خطوط همسایه است (نسبت {raw_val.get('chroma_ratio')})"
        )
    if "noise_boundary_z" in raw_val:
        parts.append(f"امتیاز گسستگی نویز مرز برابر z={raw_val['noise_boundary_z']} است")
    if "noise_drop_z" in raw_val:
        parts.append(f"افت ناگهانی نویز زمینه با شدت z={raw_val['noise_drop_z']} ثبت شده است")
    if "max_robust_mad_z" in raw_val:
        parts.append(f"انحراف ضخامت قلم برابر z={raw_val['max_robust_mad_z']} است")
    if "max_hu_mad_z" in raw_val:
        parts.append(f"انحراف هندسه حروف برابر z={raw_val['max_hu_mad_z']} است")
    return "؛ ".join(parts)


def enrich_report_persian(report_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Attach a comprehensive `persian_summary` block to a ForensicReport dict for modern UI & API."""
    content = str(report_dict.get("content", "no_evidence"))
    origin = str(report_dict.get("origin", "unknown"))
    capture = str(report_dict.get("capture_path", "unknown"))
    assess_obj = report_dict.get("assessability") or {}
    assess_v = str(assess_obj.get("verdict", "sufficient"))
    assess_reasons_fa = [ASSESSABILITY_REASON_FA.get(r, r) for r in (assess_obj.get("reasons") or [])]

    sp = float(report_dict.get("suspicion_percent", 0.0) or 0.0)
    is_cal = report_dict.get("probability") is not None
    basis_fa = "احتمال کالیبره‌شده پایلوت" if is_cal else "شاخص تخمینی مبتنی بر شواهد"

    # Build lookup of observed rule raw_values by (page, rule_id)
    obs_lookup: Dict[tuple, Any] = {}
    violated_rules_fa: List[Dict[str, Any]] = []
    for rr in report_dict.get("rule_results") or []:
        if rr.get("status") == "observed":
            rid = str(rr.get("rule_id", ""))
            pg = rr.get("page")
            obs_lookup[(pg, rid)] = rr.get("raw_value")
            info = describe_rule_fa(rid)
            violated_rules_fa.append(
                {
                    "rule_id": rid,
                    "page": pg or 1,
                    "bbox": rr.get("bbox"),
                    "family_fa": info["family_fa"],
                    "title_fa": info["title_fa"],
                    "desc_fa": info["desc_fa"],
                    "evidence_fa": _format_evidence_fa(rr.get("raw_value")),
                    "raw_value": rr.get("raw_value"),
                }
            )

    findings_fa: List[Dict[str, Any]] = []
    for idx, f in enumerate(report_dict.get("findings") or [], start=1):
        rules = f.get("rules") or []
        pg = f.get("page", 1)
        sev = str(f.get("severity", "moderate"))
        primary_rid = rules[0] if rules else "UNKNOWN"
        rinfo = describe_rule_fa(primary_rid)
        ev_texts = [
            _format_evidence_fa(obs_lookup.get((pg, rid)))
            for rid in rules
            if obs_lookup.get((pg, rid)) is not None
        ]
        ev_joined = " | ".join(e for e in ev_texts if e)
        alt_raw = str(f.get("alternative", ""))
        alt_fa = ALTERNATIVE_FA.get(alt_raw, alt_raw or "بررسی چشمی کارشناس توصیه می‌شود")
        explanation = rinfo["desc_fa"]
        if ev_joined:
            explanation = f"{explanation} ({ev_joined})."

        findings_fa.append(
            {
                "index": idx,
                "page": pg,
                "rules": rules,
                "title_fa": rinfo["title_fa"],
                "family_fa": rinfo["family_fa"],
                "severity": sev,
                "severity_fa": SEVERITY_FA.get(sev, sev),
                "bbox": f.get("bbox"),
                "explanation_fa": explanation,
                "alternative_fa": alt_fa,
            }
        )

    if findings_fa:
        headline_fa = (
            f"هشدار مشکوک به دستکاری — {len(findings_fa)} ناحیه مشکوک با شاخص {sp:.0f}٪ شناسایی شد"
        )
        rule_titles = "، ".join({x["title_fa"] for x in findings_fa})
        exec_summary_fa = (
            f"در بررسی چندلایه فایل، {len(findings_fa)} ناحیه با ناهنجاری موضعی شناسایی شد ({rule_titles}). "
            f"نواحی مشکوک با کادر مشخص و هیتمپ شفاف روی سند علامت‌گذاری شده‌اند. "
            f"توصیه می‌شود کارشناس بیمه دقیقاً کادرهای مشخص‌شده را با اصل مدرک تطبیق دهد."
        )
    elif content == "inconclusive":
        headline_fa = f"وضعیت نامشخص — کیفیت سند برای قضاوت قطعی کافی نیست (شاخص {sp:.0f}٪)"
        exec_summary_fa = (
            "شواهد قطعی از دستکاری موضعی مشاهده نشد، اما به دلیل افت کیفیت، خطوط مکانیکی یا محدودیت تصویر، "
            "ارزیابی قطعی ممکن نیست و بررسی دستی یا درخواست نسخه واضح‌تر پیشنهاد می‌شود."
        )
    else:
        headline_fa = f"بدون شواهد دستکاری موضعی — شاخص مشکوک بودن {sp:.0f}٪"
        exec_summary_fa = (
            "تمام مراحل بررسی ساختار فایل، متادیتا، تایپوگرافی، نویز زمینه و کروماتیک جوهر انجام شد و "
            "هیچ ناهنجاری موضعی دال بر ویرایش یا چسباندن متن در این فایل مشاهده نگردید."
        )

    shadow_fa: List[str] = []
    for sh in report_dict.get("shadow_results") or []:
        sr = "، ".join(sh.get("suppressed_rules") or [])
        shadow_fa.append(
            f"صفحه {sh.get('page', 1)}: هشدارهای {sr} به دلیل وجود خطوط مکانیکی پرینتر/فتوکپی ({sh.get('banding_lines', 0)} خط) از خطای کاذب تفکیک شدند."
        )

    report_dict["persian_summary"] = {
        "headline_fa": headline_fa,
        "executive_summary_fa": exec_summary_fa,
        "content_fa": VERDICT_CONTENT_FA.get(content, content),
        "origin_fa": VERDICT_ORIGIN_FA.get(origin, origin),
        "capture_fa": CAPTURE_PATH_FA.get(capture, capture),
        "assessability_fa": ASSESSABILITY_FA.get(assess_v, assess_v),
        "assessability_reasons_fa": assess_reasons_fa,
        "suspicion_percent": sp,
        "suspicion_basis_fa": basis_fa,
        "findings_fa": findings_fa,
        "violated_rules_fa": violated_rules_fa,
        "shadow_notes_fa": shadow_fa,
    }
    return report_dict
