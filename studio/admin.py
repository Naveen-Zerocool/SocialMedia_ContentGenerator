from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .forms import CampaignAdminForm
from .models import (
    Campaign,
    CampaignTarget,
    DayPost,
    DayPostImage,
    ImageAsset,
    MusicTrack,
    OutputFile,
    PlatformOutput,
)


@admin.register(ImageAsset)
class ImageAssetAdmin(admin.ModelAdmin):
    list_display = ("preview", "original_name", "orientation", "width", "height", "is_active", "uploaded_batch", "uploaded_at")
    list_display_links = ("preview", "original_name")
    list_editable = ("is_active",)
    list_filter = ("is_active", "orientation", "uploaded_batch")
    search_fields = ("original_name", "description", "tags")
    readonly_fields = ("preview_large", "width", "height", "orientation", "uploaded_at")
    fields = ("image", "preview_large", "original_name", "description", "tags", "is_active", "uploaded_batch", "width", "height", "orientation", "uploaded_at")
    actions = ["activate", "deactivate"]

    @admin.display(description="Preview")
    def preview(self, obj):
        if not obj.image:
            return "-"
        return format_html('<img src="{}" style="height:48px;border-radius:4px" loading="lazy">', obj.image.url)

    @admin.display(description="Preview")
    def preview_large(self, obj):
        if not obj.image:
            return "-"
        return format_html('<img src="{}" style="max-height:300px;max-width:100%">', obj.image.url)

    @admin.action(description="Mark selected images active")
    def activate(self, request, queryset):
        queryset.update(is_active=True)

    @admin.action(description="Mark selected images inactive")
    def deactivate(self, request, queryset):
        queryset.update(is_active=False)


@admin.register(MusicTrack)
class MusicTrackAdmin(admin.ModelAdmin):
    list_display = ("title", "source", "mood", "duration_display", "player", "is_active", "uploaded_at")
    list_editable = ("is_active",)
    list_filter = ("source", "is_active")
    search_fields = ("title", "mood")
    readonly_fields = ("duration", "player", "uploaded_at")

    @admin.display(description="Length")
    def duration_display(self, obj):
        if obj.duration is None:
            return "?"
        m, s = divmod(int(round(obj.duration)), 60)
        return f"{m}:{s:02d}"

    @admin.display(description="Listen")
    def player(self, obj):
        if not obj.file:
            return "-"
        return format_html('<audio controls preload="none" src="{}" style="height:32px"></audio>', obj.file.url)


@admin.register(Campaign)
class CampaignAdmin(admin.ModelAdmin):
    form = CampaignAdminForm
    list_display = ("name", "language", "days", "start_date", "target_list", "status", "view_link", "created_at")
    list_filter = ("status", "language", "days")
    search_fields = ("name", "topic")
    readonly_fields = ("status", "status_message", "created_at", "updated_at")
    filter_horizontal = ("images",)
    fieldsets = (
        ("About the content", {"fields": ("name", "topic", "target_audience", "tone", "language")}),
        ("Schedule", {"fields": ("days", "start_date")}),
        ("Where to post", {"fields": ("target_choices",)}),
        ("Media", {"fields": ("images_per_post", "seconds_per_image", "music_mode", "caption_mode", "images")}),
        ("AI options", {"fields": ("use_web_search_for_trends",)}),
        ("Status", {"fields": ("status", "status_message", "created_at", "updated_at")}),
    )

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        form.save_targets(form.instance)

    @admin.display(description="Platforms")
    def target_list(self, obj):
        return ", ".join(t.spec.label for t in obj.targets.all())

    @admin.display(description="Review")
    def view_link(self, obj):
        return format_html('<a href="{}">Open</a>', reverse("studio:campaign_detail", args=[obj.pk]))


class DayPostImageInline(admin.TabularInline):
    model = DayPostImage
    extra = 0
    fields = ("position", "image", "caption")
    autocomplete_fields = ("image",)


@admin.register(DayPost)
class DayPostAdmin(admin.ModelAdmin):
    list_display = ("campaign", "day_number", "date", "music", "theme")
    list_filter = ("campaign",)
    inlines = [DayPostImageInline]
    autocomplete_fields = ("music",)


class OutputFileInline(admin.TabularInline):
    model = OutputFile
    extra = 0
    readonly_fields = ("file", "kind", "position", "size_bytes")
    can_delete = False


@admin.register(PlatformOutput)
class PlatformOutputAdmin(admin.ModelAdmin):
    list_display = ("day_post", "target", "media_status", "text_status", "posted")
    list_filter = ("target__platform", "media_status", "text_status", "posted", "day_post__campaign")
    search_fields = ("title", "caption", "description")
    readonly_fields = ("media_status", "media_error", "text_status", "text_error", "width", "height", "duration", "updated_at")
    inlines = [OutputFileInline]
    fieldsets = (
        (None, {"fields": ("day_post", "target")}),
        ("Text", {"fields": ("title", "description", "caption", "tags", "hashtags", "extra", "text_is_placeholder", "text_status", "text_error")}),
        ("Media", {"fields": ("thumbnail", "width", "height", "duration", "media_status", "media_error")}),
        ("Posting", {"fields": ("posted", "posted_at", "post_url")}),
    )


admin.site.register(CampaignTarget)
