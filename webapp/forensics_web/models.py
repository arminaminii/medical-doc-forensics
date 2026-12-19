"""Django ORM models for Forensic Cases & Expert Calibration Reviews."""

from __future__ import annotations

from django.db import models


class ForensicCase(models.Model):
    """Persisted forensic analysis case (1 file = 1 job)."""

    job_id = models.CharField("شناسه پرونده", max_length=64, unique=True, db_index=True)
    original_filename = models.CharField("نام فایل اصلی", max_length=255, blank=True, default="")
    sha256 = models.CharField("هش SHA-256", max_length=64, db_index=True)
    mime_type = models.CharField("نوع فایل (MIME)", max_length=128, blank=True, default="")
    byte_length = models.BigIntegerField("حجم (بایت)", default=0)
    pages_count = models.PositiveIntegerField("تعداد صفحات", default=1)
    object_key = models.CharField("کلید ذخیره‌سازی امن", max_length=512, blank=True, default="")

    status = models.CharField("وضعیت پردازش", max_length=32, default="complete")
    origin_verdict = models.CharField("محور منشأ", max_length=64, default="unknown")
    capture_path = models.CharField("مسیر ثبت", max_length=64, default="unknown")
    content_verdict = models.CharField("محور دستکاری محتوا", max_length=64, default="no_evidence", db_index=True)
    assessability_verdict = models.CharField("محور قابلیت ارزیابی", max_length=64, default="sufficient")
    suspicion_percent = models.FloatField("شاخص مشکوک بودن (٪)", default=0.0, db_index=True)
    findings_count = models.PositiveIntegerField("تعداد نواحی مشکوک", default=0)

    report_json = models.JSONField("گزارش کامل جرم‌شناسی (JSON)", default=dict)
    created_at = models.DateTimeField("زمان ثبت", auto_now_add=True)
    updated_at = models.DateTimeField("آخرین بروزرسانی", auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "پرونده جرم‌شناسی"
        verbose_name_plural = "پرونده‌های جرم‌شناسی"

    def __str__(self) -> str:
        return f"{self.job_id} — {self.content_verdict} ({self.suspicion_percent:.0f}%)"


class ExpertReview(models.Model):
    """Human expert verdict recorded for pilot calibration (QLT-14)."""

    VERDICT_CHOICES = [
        ("confirmed_tampering", "تایید دستکاری"),
        ("false_positive", "خطای مثبت (سالم)"),
        ("needs_review", "نیازمند بررسی بیشتر"),
    ]

    case = models.ForeignKey(
        ForensicCase,
        on_delete=models.CASCADE,
        related_name="reviews",
        verbose_name="پرونده",
    )
    verdict = models.CharField("رای کارشناس", max_length=32, choices=VERDICT_CHOICES)
    reviewer_note = models.TextField("یادداشت کارشناس", blank=True, default="")
    created_at = models.DateTimeField("زمان ثبت نظر", auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "نظر کارشناس"
        verbose_name_plural = "نظرات کارشناسان"

    def __str__(self) -> str:
        return f"{self.case.job_id} — {self.get_verdict_display()}"
