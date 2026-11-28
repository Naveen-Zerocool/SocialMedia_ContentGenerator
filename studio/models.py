"""Database models for assets, campaigns, day posts and rendered outputs."""

from __future__ import annotations

import os

from django.db import models
from PIL import Image, ImageOps

from .services import probe


def _image_upload_to(instance, filename):
    return f"uploads/images/{filename}"


def _music_upload_to(instance, filename):
    return f"uploads/music/{filename}"


class ImageAsset(models.Model):
    LANDSCAPE = "landscape"
    PORTRAIT = "portrait"
    SQUARE = "square"
    ORIENTATION_CHOICES = [(LANDSCAPE, "Landscape"), (PORTRAIT, "Portrait"), (SQUARE, "Square")]

    image = models.ImageField(upload_to=_image_upload_to, width_field="width", height_field="height")
    original_name = models.CharField(max_length=255, blank=True)
    width = models.PositiveIntegerField(default=0, editable=False)
    height = models.PositiveIntegerField(default=0, editable=False)
    orientation = models.CharField(max_length=10, choices=ORIENTATION_CHOICES, blank=True, editable=False)
    description = models.TextField(
        blank=True, help_text="Optional: what the image shows. Helps the AI write better text."
    )
    tags = models.CharField(max_length=255, blank=True, help_text="Comma-separated, optional.")
    uploaded_batch = models.CharField(max_length=64, blank=True, db_index=True)
    is_active = models.BooleanField(default=True, help_text="Inactive images are not used in new campaigns.")
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at", "id"]

    def __str__(self):
        return self.original_name or os.path.basename(self.image.name)

    def save(self, *args, **kwargs):
        if not self.original_name and self.image:
            self.original_name = os.path.basename(self.image.name)
        super().save(*args, **kwargs)
        # Account for EXIF rotation when deciding orientation.
        if self.image and not self.orientation:
            try:
                with Image.open(self.image.path) as img:
                    w, h = ImageOps.exif_transpose(img).size
            except (OSError, ValueError):
                w, h = self.width, self.height
            if abs(w - h) <= max(w, h) * 0.05:
                orientation = self.SQUARE
            else:
                orientation = self.LANDSCAPE if w > h else self.PORTRAIT
            ImageAsset.objects.filter(pk=self.pk).update(orientation=orientation)
            self.orientation = orientation


class MusicTrack(models.Model):
    UPLOADED = "uploaded"
    GENERATED = "generated"
    SOURCE_CHOICES = [(UPLOADED, "Uploaded"), (GENERATED, "Generated (copyright-free)")]

    file = models.FileField(upload_to=_music_upload_to)
    title = models.CharField(max_length=255, blank=True)
    duration = models.FloatField(null=True, blank=True, editable=False, help_text="Seconds")
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES, default=UPLOADED)
    mood = models.CharField(max_length=64, blank=True)
    is_active = models.BooleanField(default=True, help_text="Inactive tracks are not picked at random.")
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at", "id"]

    def __str__(self):
        return self.title or os.path.basename(self.file.name)

    def save(self, *args, **kwargs):
        if not self.title and self.file:
            self.title = os.path.splitext(os.path.basename(self.file.name))[0]
        super().save(*args, **kwargs)
        if self.file and self.duration is None:
            seconds = probe.duration_seconds(self.file.path)
            if seconds is not None:
                MusicTrack.objects.filter(pk=self.pk).update(duration=seconds)
                self.duration = seconds
