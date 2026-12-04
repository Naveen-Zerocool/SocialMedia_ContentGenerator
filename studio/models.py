"""Database models for assets, campaigns, day posts and rendered outputs."""

from __future__ import annotations

import os

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from PIL import Image, ImageOps

from .languages import LANGUAGE_CHOICES
from .services import platforms, probe
from .services.platforms import FORMAT_CHOICES, PLATFORM_CHOICES


def format_duration(seconds: float) -> str:
    """e.g. 45s, 7m 12s, 1h 03m."""
    seconds = int(round(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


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


class Campaign(models.Model):
    """A batch of N days of content for one or more platforms."""

    MAX_DAYS = 365
    IMAGES_PER_POST_CHOICES = [(3, "3 images"), (4, "4 images"), (5, "5 images")]

    MUSIC_NONE = "none"
    MUSIC_LIBRARY = "library"
    MUSIC_GENERATED = "generated"
    MUSIC_CHOICES = [
        (MUSIC_NONE, "No music"),
        (MUSIC_LIBRARY, "Random song from my music library"),
        (MUSIC_GENERATED, "Generate copyright-free music"),
    ]

    CAPTION_NONE = "none"
    CAPTION_AI = "ai"
    CAPTION_MANUAL = "manual"
    CAPTION_CHOICES = [
        (CAPTION_NONE, "No text on images"),
        (CAPTION_AI, "AI writes short captions on images"),
        (CAPTION_MANUAL, "I'll type captions myself (edit each day before rendering)"),
    ]

    DRAFT = "draft"
    QUEUED = "queued"
    PLANNING = "planning"
    RENDERING = "rendering"
    DONE = "done"
    FAILED = "failed"
    STATUS_CHOICES = [
        (DRAFT, "Draft"),
        (QUEUED, "Queued"),
        (PLANNING, "Planning"),
        (RENDERING, "Rendering"),
        (DONE, "Done"),
        (FAILED, "Failed"),
    ]

    name = models.CharField(max_length=200)
    topic = models.TextField(
        help_text="What is this content about? e.g. 'Travel photos of Kerala backwaters for a travel page'."
    )
    target_audience = models.CharField(max_length=255, blank=True)
    tone = models.CharField(max_length=100, default="friendly and inspiring")
    language = models.CharField(max_length=8, choices=LANGUAGE_CHOICES, default="en")
    days = models.PositiveSmallIntegerField(
        default=10,
        validators=[MinValueValidator(1), MaxValueValidator(MAX_DAYS)],
        help_text=f"Any number from 1 to {MAX_DAYS}, e.g. 7, 10, 14, 30.",
    )
    start_date = models.DateField(help_text="Day 1 of the campaign.")
    images_per_post = models.PositiveSmallIntegerField(choices=IMAGES_PER_POST_CHOICES, default=5)
    seconds_per_image = models.FloatField(
        null=True,
        blank=True,
        default=None,
        help_text=(
            "How long each image shows in videos (1-60 seconds). Leave empty for Auto: the AI picks "
            "the best pacing for each platform (e.g. fast cuts for Shorts, slower for 16:9 videos)."
        ),
        validators=[MinValueValidator(1.0), MaxValueValidator(60.0)],
    )
    music_mode = models.CharField(max_length=10, choices=MUSIC_CHOICES, default=MUSIC_GENERATED)
    caption_mode = models.CharField(max_length=10, choices=CAPTION_CHOICES, default=CAPTION_NONE)
    IMAGE_FIT_MATCH = "match"
    IMAGE_FIT_ANY = "any"
    IMAGE_FIT_CHOICES = [
        (IMAGE_FIT_MATCH, "Match image shape to the format (portrait for Shorts/Reels, landscape for 16:9 videos)"),
        (IMAGE_FIT_ANY, "Use every image in every format (other shapes get a blurred background)"),
    ]
    image_fit = models.CharField(
        "Image shapes",
        max_length=8,
        choices=IMAGE_FIT_CHOICES,
        default=IMAGE_FIT_MATCH,
        help_text=(
            "Match: vertical formats get portrait images and 16:9 formats get landscape images, each with "
            "its own rotation (square images fill in when there aren't enough). Every image: all formats "
            "share one set of images per day."
        ),
    )
    use_viral_plan = models.BooleanField(
        "AI viral plan",
        default=True,
        help_text=(
            "For each platform and day, the AI picks the hook, image order, pacing (when Auto), "
            "thumbnail text, posting time and tips. Needs an API key; otherwise defaults are used."
        ),
    )
    viral_overlays = models.BooleanField(
        "Hook and call-to-action text on videos/images",
        default=True,
        help_text="Draw the AI's hook on the first image and its call to action on the last image.",
    )
    use_web_search_for_trends = models.BooleanField(
        default=False,
        help_text="Let Claude search the web for current trending keywords and hashtags (slower, costs more).",
    )
    images = models.ManyToManyField(
        ImageAsset,
        blank=True,
        related_name="campaigns",
        help_text="Images to use. Leave empty to use all active images.",
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=DRAFT, editable=False)
    status_message = models.TextField(blank=True, editable=False)
    plan_notes = models.TextField(
        "Planning notes", blank=True, editable=False,
        help_text="Remarks from planning, e.g. too few portrait images so square ones were added.",
    )
    generation_started_at = models.DateTimeField(
        "Generation started", null=True, blank=True, editable=False,
        help_text="When the last full generation (or re-render / retry) of this campaign started.",
    )
    generation_finished_at = models.DateTimeField(
        "Generation finished", null=True, blank=True, editable=False,
        help_text="When every video, image and text of that run was finished (or it failed).",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.name

    def progress(self) -> dict:
        """Counts of finished/failed steps for progress bars (media + text per output)."""
        outputs = PlatformOutput.objects.filter(day_post__campaign=self)
        total = outputs.count()
        steps = total * 2
        done = (
            outputs.filter(media_status=PlatformOutput.DONE).count()
            + outputs.filter(text_status=PlatformOutput.DONE).count()
        )
        failed = (
            outputs.filter(media_status=PlatformOutput.FAILED).count()
            + outputs.filter(text_status=PlatformOutput.FAILED).count()
        )
        return {
            "outputs": total,
            "done": done,
            "failed": failed,
            "percent": int(round(100 * (done + failed) / steps)) if steps else 0,
            "posted": outputs.filter(posted=True).count(),
        }

    def image_group_for(self, spec: platforms.FormatSpec) -> str:
        """Which image set a format uses: one shared set, or vertical/horizontal sets."""
        if self.image_fit == self.IMAGE_FIT_ANY:
            return DayPostImage.ALL
        return DayPostImage.VERTICAL if spec.aspect < 1 else DayPostImage.HORIZONTAL

    @property
    def auto_pacing(self) -> bool:
        return self.seconds_per_image is None

    def seconds_for(self, fmt: str, suggested: float | None = None) -> float:
        """Seconds per image for a video format: the campaign value, else the AI's
        suggestion (kept inside the format's range), else the format default."""
        if self.seconds_per_image is not None:
            return float(self.seconds_per_image)
        if suggested:
            return platforms.clamp_seconds(fmt, suggested)
        return platforms.pacing_for(fmt)["default"]

    @property
    def generation_seconds(self) -> float | None:
        """Time taken by the last run; while it's still running, the time so far."""
        if not self.generation_started_at:
            return None
        from django.utils import timezone

        end = self.generation_finished_at or timezone.now()
        return max((end - self.generation_started_at).total_seconds(), 0.0)

    @property
    def generation_time_display(self) -> str:
        seconds = self.generation_seconds
        if seconds is None:
            return "-"
        return format_duration(seconds)

    @property
    def is_busy(self) -> bool:
        return self.status in {self.QUEUED, self.PLANNING, self.RENDERING}

    def image_pool(self):
        chosen = self.images.filter(is_active=True)
        if chosen.exists():
            return chosen
        return ImageAsset.objects.filter(is_active=True)


class CampaignTarget(models.Model):
    """One platform + format a campaign produces for every day."""

    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="targets")
    platform = models.CharField(max_length=16, choices=PLATFORM_CHOICES)
    format = models.CharField(max_length=16, choices=FORMAT_CHOICES)

    class Meta:
        unique_together = [("campaign", "platform", "format")]
        ordering = ["platform", "format"]

    def __str__(self):
        return self.spec.label

    @property
    def spec(self) -> platforms.FormatSpec:
        return platforms.get_format(self.platform, self.format)

    def clean(self):
        try:
            platforms.get_format(self.platform, self.format)
        except platforms.UnsupportedFormat as exc:
            raise ValidationError(str(exc)) from exc


class DayPost(models.Model):
    """The content for one day of a campaign: which images and which music."""

    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="day_posts")
    day_number = models.PositiveSmallIntegerField()
    date = models.DateField()
    images = models.ManyToManyField(ImageAsset, through="DayPostImage", related_name="day_posts")
    music = models.ForeignKey(MusicTrack, null=True, blank=True, on_delete=models.SET_NULL, related_name="day_posts")
    theme = models.CharField(
        max_length=255, blank=True, help_text="Optional angle for this day's text (filled in by the AI)."
    )

    class Meta:
        unique_together = [("campaign", "day_number")]
        ordering = ["campaign", "day_number"]

    def __str__(self):
        return f"{self.campaign} - day {self.day_number}"

    def groups(self) -> list[str]:
        """The image-set groups this day has (e.g. ['vertical', 'horizontal'])."""
        return list(self.image_links.order_by("group").values_list("group", flat=True).distinct())

    def links(self, group: str | None = None):
        """Image links of one group in order. Falls back to any group the day has when
        ``group`` has none (e.g. the campaign's image-fit setting changed since planning)."""
        qs = self.image_links.select_related("image").order_by("position")
        if group is None:
            groups = self.groups()
            group = groups[0] if groups else DayPostImage.ALL
        chosen = list(qs.filter(group=group))
        if not chosen:
            groups = self.groups()
            if groups:
                chosen = list(qs.filter(group=groups[0]))
        return chosen

    def ordered_images(self, group: str | None = None):
        return [link.image for link in self.links(group)]

    def captions(self, group: str | None = None) -> list[str]:
        return [link.caption for link in self.links(group)]


class DayPostImage(models.Model):
    # Which outputs use this image set: every format, or only vertical / horizontal ones.
    ALL = "all"
    VERTICAL = "vertical"
    HORIZONTAL = "horizontal"
    GROUP_CHOICES = [
        (ALL, "All formats"),
        (VERTICAL, "Vertical formats (Shorts, Reels, 4:5 posts)"),
        (HORIZONTAL, "Horizontal formats (16:9 videos, landscape images)"),
    ]

    day_post = models.ForeignKey(DayPost, on_delete=models.CASCADE, related_name="image_links")
    image = models.ForeignKey(ImageAsset, on_delete=models.CASCADE)
    group = models.CharField(max_length=12, choices=GROUP_CHOICES, default=ALL)
    position = models.PositiveSmallIntegerField()
    caption = models.CharField(max_length=200, blank=True, help_text="Text drawn on this image (optional).")

    class Meta:
        ordering = ["group", "position"]
        unique_together = [("day_post", "group", "position")]

    def __str__(self):
        return f"{self.day_post} #{self.position} ({self.group})"


def _output_upload_to(instance, filename):
    out = instance.output if isinstance(instance, OutputFile) else instance
    day = out.day_post
    return f"outputs/campaign_{day.campaign_id}/day_{day.day_number:02d}/{out.target.platform}_{out.target.format}/{filename}"


class PlatformOutput(models.Model):
    """The rendered media and generated text for one day on one platform/format."""

    PENDING = "pending"
    RENDERING = "rendering"
    DONE = "done"
    FAILED = "failed"
    STATUS_CHOICES = [(PENDING, "Pending"), (RENDERING, "Rendering"), (DONE, "Done"), (FAILED, "Failed")]

    day_post = models.ForeignKey(DayPost, on_delete=models.CASCADE, related_name="outputs")
    target = models.ForeignKey(CampaignTarget, on_delete=models.CASCADE, related_name="outputs")

    # Media
    media_status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING)
    media_error = models.TextField(blank=True)
    thumbnail = models.ImageField(upload_to=_output_upload_to, blank=True)
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    duration = models.FloatField(null=True, blank=True)

    # Text
    text_status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING)
    text_error = models.TextField(blank=True)
    text_is_placeholder = models.BooleanField(default=False)
    title = models.CharField(max_length=300, blank=True)
    description = models.TextField(blank=True)
    caption = models.TextField(blank=True)
    tags = models.JSONField(default=list, blank=True)
    hashtags = models.JSONField(default=list, blank=True)
    extra = models.JSONField(default=dict, blank=True)

    # Viral plan (hook, CTA, image order, pacing, thumbnail text, posting time, tips)
    plan = models.JSONField(default=dict, blank=True)

    # Posting
    posted = models.BooleanField(default=False)
    posted_at = models.DateTimeField(null=True, blank=True)
    post_url = models.URLField(blank=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("day_post", "target")]
        ordering = ["day_post__day_number", "target__platform", "target__format"]

    def __str__(self):
        return f"{self.day_post} / {self.target}"

    @property
    def spec(self):
        return self.target.spec

    @property
    def is_video(self) -> bool:
        return self.spec.is_video

    @property
    def image_group(self) -> str:
        return self.day_post.campaign.image_group_for(self.spec)

    def image_links(self):
        """The day's images for this output's shape, in order."""
        return self.day_post.links(self.image_group)

    def images(self):
        return [link.image for link in self.image_links()]

    def captions(self) -> list[str]:
        return [link.caption for link in self.image_links()]

    @property
    def status(self) -> str:
        """Combined status for display."""
        states = {self.media_status, self.text_status}
        if self.FAILED in states:
            return self.FAILED
        if states == {self.DONE}:
            return self.DONE
        if self.RENDERING in states or self.DONE in states:
            return self.RENDERING
        return self.PENDING

    def ordered_files(self):
        return list(self.files.order_by("position"))

    def hashtag_string(self) -> str:
        return " ".join(f"#{h.lstrip('#')}" for h in self.hashtags)


class OutputFile(models.Model):
    """A file in an output: one video, or each image of a carousel."""

    VIDEO = "video"
    IMAGE = "image"
    KIND_CHOICES = [(VIDEO, "Video"), (IMAGE, "Image")]

    output = models.ForeignKey(PlatformOutput, on_delete=models.CASCADE, related_name="files")
    file = models.FileField(upload_to=_output_upload_to, max_length=300)
    kind = models.CharField(max_length=8, choices=KIND_CHOICES)
    position = models.PositiveSmallIntegerField(default=0)
    size_bytes = models.PositiveBigIntegerField(default=0)

    class Meta:
        ordering = ["position"]

    def __str__(self):
        return os.path.basename(self.file.name)

    @property
    def filename(self):
        return os.path.basename(self.file.name)
