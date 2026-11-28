from django import forms

from .models import Campaign, CampaignTarget
from .services import platforms


class CampaignAdminForm(forms.ModelForm):
    """Campaign form with a checkbox list of platform/format targets."""

    target_choices = forms.MultipleChoiceField(
        label="Platforms & formats",
        choices=platforms.target_choices,
        widget=forms.CheckboxSelectMultiple,
        help_text="Pick one or more. Each day gets one output per selection, sized for that platform.",
    )

    class Meta:
        model = Campaign
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.initial["target_choices"] = [
                f"{t.platform}:{t.format}" for t in self.instance.targets.all()
            ]

    def save_targets(self, campaign: Campaign) -> None:
        wanted = set()
        for value in self.cleaned_data.get("target_choices", []):
            platform, fmt = value.split(":", 1)
            wanted.add((platform, fmt))
        existing = {(t.platform, t.format): t for t in campaign.targets.all()}
        for key, target in existing.items():
            if key not in wanted:
                target.delete()
        for platform, fmt in wanted - set(existing):
            CampaignTarget.objects.create(campaign=campaign, platform=platform, format=fmt)


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput())
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single = super().clean
        if isinstance(data, (list, tuple)):
            return [single(d, initial) for d in data]
        return [single(data, initial)] if data else []


class BulkUploadForm(forms.Form):
    files = MultipleFileField(
        label="Files or ZIP archives",
        help_text="Select many files at once, or one or more .zip files. Unsupported files are skipped and listed.",
    )
    batch = forms.CharField(
        max_length=64,
        required=False,
        label="Batch label (optional)",
        help_text="A label to find this upload later, e.g. 'kerala-trip'.",
    )
