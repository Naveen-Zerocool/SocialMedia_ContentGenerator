from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, render

from .models import Campaign


@login_required
def home(request):
    return render(request, "studio/home.html")


@login_required
def campaign_detail(request, pk):
    campaign = get_object_or_404(Campaign, pk=pk)
    return render(request, "studio/campaign_detail.html", {"campaign": campaign})
