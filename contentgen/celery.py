"""Celery application for background rendering and AI tasks."""

import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "contentgen.settings")

app = Celery("contentgen")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
