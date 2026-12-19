"""URL routes for MedForensics v6 Django app (compatible with shared SPA dashboard)."""

from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("health", views.health, name="health"),
    path("v1/rules", views.list_rules, name="list_rules"),
    path("v1/jobs", views.jobs_collection, name="jobs_collection"),
    path("v1/jobs/<str:job_id>/report", views.job_report, name="job_report"),
    path("v1/jobs/<str:job_id>/preview", views.job_preview, name="job_preview"),
    path("v1/jobs/<str:job_id>/artifacts/<str:artifact_name>", views.job_artifact, name="job_artifact"),
    path("v1/jobs/<str:job_id>/feedback", views.job_feedback, name="job_feedback"),
]
