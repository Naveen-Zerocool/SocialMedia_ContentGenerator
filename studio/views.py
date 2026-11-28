from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, render

from .models import Campaign
from .services.ai import claude


@login_required
def home(request):
    campaigns = Campaign.objects.prefetch_related("targets")
    rows = [
        {
            "campaign": c,
            "progress": c.progress(),
            "targets": ", ".join(t.spec.label for t in c.targets.all()),
        }
        for c in campaigns
    ]
    return render(request, "studio/home.html", {"rows": rows, "ai_configured": claude.is_configured()})


@login_required
def campaign_detail(request, pk):
    campaign = get_object_or_404(Campaign, pk=pk)
    return render(request, "studio/campaign_detail.html", {"campaign": campaign})
