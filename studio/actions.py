"""User-triggered operations shared by the admin and the review UI."""

from __future__ import annotations

from django.db import transaction

from . import tasks
from .models import Campaign, PlatformOutput


class ActionRefused(Exception):
    pass


def _check_idle(campaign: Campaign) -> None:
    if campaign.is_busy:
        raise ActionRefused(f"'{campaign}' is already being processed. Wait for it to finish.")


def start_generation(campaign: Campaign) -> str:
    """Plan all days from scratch and render everything."""
    _check_idle(campaign)
    if not campaign.targets.exists():
        raise ActionRefused(f"'{campaign}' has no platforms selected.")
    Campaign.objects.filter(pk=campaign.pk).update(status=Campaign.QUEUED, status_message="Waiting for a worker…")
    transaction.on_commit(lambda: tasks.generate_campaign.delay(campaign.pk))
    return f"Started generating '{campaign}'."


def start_render(campaign: Campaign) -> str:
    """Render using the existing plan (e.g. after typing captions by hand)."""
    _check_idle(campaign)
    if not PlatformOutput.objects.filter(day_post__campaign=campaign).exists():
        raise ActionRefused(f"'{campaign}' has not been planned yet. Use 'Generate content' first.")
    Campaign.objects.filter(pk=campaign.pk).update(status=Campaign.QUEUED, status_message="Waiting for a worker…")
    transaction.on_commit(lambda: tasks.render_campaign.delay(campaign.pk))
    return f"Started rendering '{campaign}' with its current plan and captions."


def retry_failed(campaign: Campaign) -> str:
    _check_idle(campaign)
    Campaign.objects.filter(pk=campaign.pk).update(status=Campaign.QUEUED, status_message="Retrying failed outputs…")
    transaction.on_commit(lambda: tasks.render_campaign.delay(campaign.pk, "", True))
    return f"Retrying failed outputs of '{campaign}'."
