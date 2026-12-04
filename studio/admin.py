from django.contrib import admin, messages
from django.shortcuts import redirect, render
from django.urls import path, reverse
from django.utils.html import format_html

from . import actions as studio_actions
from .forms import BulkUploadForm, CampaignAdminForm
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
from .services import zip_import


class BulkUploadMixin:
    """Adds a 'Bulk upload' page (multiple files or ZIP) to a model admin."""

    upload_kind = zip_import.IMAGE

    def get_urls(self):
        info = self.model._meta.app_label, self.model._meta.model_name
        custom = [
            path(
                "bulk-upload/",
                self.admin_site.admin_view(self.bulk_upload_view),
                name="%s_%s_bulk_upload" % info,
            )
        ]
        return custom + super().get_urls()

    def bulk_upload_view(self, request):
        if not self.has_add_permission(request):
            return redirect("admin:index")
        info = self.model._meta.app_label, self.model._meta.model_name
        skipped = []
        if request.method == "POST":
            form = BulkUploadForm(request.POST, request.FILES)
            if form.is_valid():
                result = zip_import.import_files(
                    form.cleaned_data["files"], self.upload_kind, form.cleaned_data.get("batch", "")
                )
                skipped = result.skipped
                if result.created:
                    self.message_user(request, f"Imported {len(result.created)} file(s).", messages.SUCCESS)
                if skipped:
                    self.message_user(
                        request, f"Skipped {len(skipped)} file(s); see the list below.", messages.WARNING
                    )
                else:
                    return redirect("admin:%s_%s_changelist" % info)
                form = BulkUploadForm()
        else:
            form = BulkUploadForm()
        exts = zip_import.IMAGE_EXTENSIONS if self.upload_kind == zip_import.IMAGE else zip_import.AUDIO_EXTENSIONS
        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": f"Bulk upload {self.model._meta.verbose_name_plural}",
            "form": form,
            "skipped": skipped,
            "accepted": ", ".join(sorted(exts)) + ", .zip",
        }
        return render(request, "admin/studio/bulk_upload.html", context)


@admin.register(ImageAsset)
class ImageAssetAdmin(BulkUploadMixin, admin.ModelAdmin):
    upload_kind = zip_import.IMAGE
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
class MusicTrackAdmin(BulkUploadMixin, admin.ModelAdmin):
    upload_kind = zip_import.AUDIO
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
    list_display = (
        "name", "language", "days", "start_date", "target_list", "status",
        "generation_started_at", "generation_finished_at", "time_taken", "view_link",
    )
    list_filter = ("status", "language", "days")
    search_fields = ("name", "topic")
    readonly_fields = (
        "status", "status_message", "plan_notes", "generation_started_at", "generation_finished_at", "time_taken",
        "created_at", "updated_at",
    )
    filter_horizontal = ("images",)
    fieldsets = (
        ("About the content", {"fields": ("name", "topic", "target_audience", "tone", "language")}),
        ("Schedule", {"fields": ("days", "start_date")}),
        ("Where to post", {"fields": ("target_choices",)}),
        ("Media", {"fields": ("image_fit", "images_per_post", "seconds_per_image", "music_mode", "caption_mode", "images")}),
        ("AI options", {"fields": ("use_viral_plan", "viral_overlays", "use_web_search_for_trends")}),
        ("Status", {"fields": (
            "status", "status_message", "plan_notes", "generation_started_at", "generation_finished_at", "time_taken",
            "created_at", "updated_at",
        )}),
    )

    radio_fields = {"image_fit": admin.VERTICAL}
    actions = ["generate_content", "render_existing_plan", "retry_failed_outputs"]

    def get_fieldsets(self, request, obj=None):
        fieldsets = super().get_fieldsets(request, obj)
        if obj is None:  # a new campaign has no status yet
            fieldsets = [fs for fs in fieldsets if fs[0] != "Status"]
        return fieldsets

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        form.save_targets(form.instance)

    def _run(self, request, queryset, func):
        for campaign in queryset:
            try:
                self.message_user(request, func(campaign), messages.SUCCESS)
            except studio_actions.ActionRefused as exc:
                self.message_user(request, str(exc), messages.WARNING)

    @admin.action(description="Generate content (plan days, then render everything)")
    def generate_content(self, request, queryset):
        self._run(request, queryset, studio_actions.start_generation)

    @admin.action(description="Render campaign (keep plan and captions)")
    def render_existing_plan(self, request, queryset):
        self._run(request, queryset, studio_actions.start_render)

    @admin.action(description="Retry failed outputs")
    def retry_failed_outputs(self, request, queryset):
        self._run(request, queryset, studio_actions.retry_failed)

    def response_add(self, request, obj, post_url_continue=None):
        if "_save_and_generate" in request.POST:
            self._run(request, [obj], studio_actions.start_generation)
            return redirect("studio:campaign_detail", pk=obj.pk)
        return super().response_add(request, obj, post_url_continue)

    def response_change(self, request, obj):
        if "_save_and_generate" in request.POST:
            self._run(request, [obj], studio_actions.start_generation)
            return redirect("studio:campaign_detail", pk=obj.pk)
        return super().response_change(request, obj)

    @admin.display(description="Time taken")
    def time_taken(self, obj):
        if not obj.generation_started_at:
            return "-"
        return obj.generation_time_display + ("" if obj.generation_finished_at else " (running)")

    @admin.display(description="Platforms")
    def target_list(self, obj):
        return ", ".join(t.spec.label for t in obj.targets.all())

    @admin.display(description="Review")
    def view_link(self, obj):
        return format_html('<a href="{}">Open</a>', reverse("studio:campaign_detail", args=[obj.pk]))


class DayPostImageInline(admin.TabularInline):
    model = DayPostImage
    extra = 0
    fields = ("group", "position", "preview", "image", "caption")
    readonly_fields = ("preview",)
    ordering = ("group", "position")
    autocomplete_fields = ("image",)

    @admin.display(description="Preview")
    def preview(self, obj):
        if not obj or not obj.image_id or not obj.image.image:
            return "-"
        return format_html('<img class="inline-preview" src="{}" alt="" loading="lazy">', obj.image.image.url)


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
