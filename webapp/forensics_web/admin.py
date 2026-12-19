"""Persian Django Admin registration for ForensicCase and ExpertReview."""

from __future__ import annotations

from django.contrib import admin

from .models import ExpertReview, ForensicCase


class ExpertReviewInline(admin.TabularInline):
    model = ExpertReview
    extra = 0
    readonly_fields = ("created_at",)


@admin.register(ForensicCase)
class ForensicCaseAdmin(admin.ModelAdmin):
    list_display = (
        "job_id",
        "original_filename",
        "content_verdict",
        "suspicion_percent",
        "findings_count",
        "assessability_verdict",
        "origin_verdict",
        "pages_count",
        "created_at",
    )
    list_filter = ("content_verdict", "assessability_verdict", "origin_verdict", "capture_path")
    search_fields = ("job_id", "original_filename", "sha256")
    readonly_fields = ("job_id", "sha256", "created_at", "updated_at")
    inlines = [ExpertReviewInline]


@admin.register(ExpertReview)
class ExpertReviewAdmin(admin.ModelAdmin):
    list_display = ("case", "verdict", "reviewer_note", "created_at")
    list_filter = ("verdict", "created_at")
    search_fields = ("case__job_id", "reviewer_note")
    readonly_fields = ("created_at",)
