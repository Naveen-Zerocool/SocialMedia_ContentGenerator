from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import actions, tasks, timezones
from .models import Campaign, PlatformOutput
from .presenters import build_panel
from .publishers.base import get_publisher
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


def timezone_settings(request):
    """Pick the time zone used to show times, or follow the browser's."""
    next_url = request.POST.get("next") or request.GET.get("next") or "/"
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        next_url = "/"
    if request.method == "POST":
        mode = request.POST.get("mode", timezones.AUTO)
        name = request.POST.get("browser_tz") if mode == timezones.AUTO else request.POST.get("tz")
        if mode not in (timezones.AUTO, timezones.MANUAL) or not timezones.is_valid(name):
            messages.error(request, "That time zone isn't recognised. Please pick one from the list.")
            return redirect(f"{reverse('studio:timezone')}?next={next_url}")
        response = redirect(next_url)
        timezones.set_cookies(response, name, mode)
        messages.success(request, f"Times are now shown in {name}.")
        return response
    return render(
        request,
        "studio/timezone.html",
        {"timezones": timezones.all_timezones(), "next": next_url},
    )


@login_required
def campaign_detail(request, pk):
    campaign = get_object_or_404(Campaign.objects.prefetch_related("targets"), pk=pk)
    outputs = (
        PlatformOutput.objects.filter(day_post__campaign=campaign)
        .select_related("target", "day_post")
        .order_by("day_post__day_number", "target__platform", "target__format")
    )
    days: dict[int, dict] = {}
    for o in outputs:
        row = days.setdefault(o.day_post.day_number, {"day": o.day_post, "outputs": [], "thumb": ""})
        row["outputs"].append(o)
        if not row["thumb"] and o.thumbnail:
            row["thumb"] = o.thumbnail.url
    context = {
        "campaign": campaign,
        "progress": campaign.progress(),
        "targets": ", ".join(t.spec.label for t in campaign.targets.all()),
        "days": list(days.values()),
        "has_plan": bool(days),
    }
    return render(request, "studio/campaign_detail.html", context)


CAMPAIGN_ACTIONS = {
    "generate": actions.start_generation,
    "render": actions.start_render,
    "retry": actions.retry_failed,
}


@login_required
@require_POST
def campaign_action(request, pk, action):
    campaign = get_object_or_404(Campaign, pk=pk)
    func = CAMPAIGN_ACTIONS.get(action)
    if func is None:
        raise Http404("Unknown action")
    try:
        messages.success(request, func(campaign))
    except actions.ActionRefused as exc:
        messages.warning(request, str(exc))
    return redirect("studio:campaign_detail", pk=pk)


@login_required
def campaign_status(request, pk):
    """JSON used by progress.js to update the page while rendering."""
    campaign = get_object_or_404(Campaign, pk=pk)
    outputs = PlatformOutput.objects.filter(day_post__campaign=campaign).values(
        "pk", "media_status", "text_status", "posted"
    )
    states = {}
    for o in outputs:
        pair = {o["media_status"], o["text_status"]}
        if o["posted"]:
            state = "posted"
        elif PlatformOutput.FAILED in pair:
            state = PlatformOutput.FAILED
        elif pair == {PlatformOutput.DONE}:
            state = PlatformOutput.DONE
        elif PlatformOutput.RENDERING in pair or PlatformOutput.DONE in pair:
            state = PlatformOutput.RENDERING
        else:
            state = PlatformOutput.PENDING
        states[o["pk"]] = state
    return JsonResponse(
        {
            "status": campaign.status,
            "status_display": campaign.get_status_display(),
            "message": campaign.status_message,
            "busy": campaign.is_busy,
            "progress": campaign.progress(),
            "outputs": states,
            "run": {
                "started": campaign.generation_started_at.isoformat() if campaign.generation_started_at else None,
                "finished": campaign.generation_finished_at.isoformat() if campaign.generation_finished_at else None,
                "seconds": campaign.generation_seconds,
                "display": campaign.generation_time_display,
            },
        }
    )


def _split_tags(value: str, sep: str | None) -> list[str]:
    parts = value.split(sep) if sep else value.replace(",", " ").split()
    return [p.strip().lstrip("#") for p in parts if p.strip().lstrip("#")]


@login_required
@require_POST
def output_action(request, pk, action):
    output = get_object_or_404(PlatformOutput.objects.select_related("day_post__campaign", "target"), pk=pk)
    day = output.day_post
    if action == "save":
        fields = {}
        for name in ("title", "description", "caption"):
            if name in request.POST:
                fields[name] = request.POST[name].strip()
        if "hashtags" in request.POST:
            fields["hashtags"] = _split_tags(request.POST["hashtags"], None)
        if "tags" in request.POST:
            fields["tags"] = _split_tags(request.POST["tags"], ",")
        if fields:
            fields["text_is_placeholder"] = False
            PlatformOutput.objects.filter(pk=pk).update(**fields)
        messages.success(request, f"Saved your changes for {output.target}.")
    elif action == "regenerate-text":
        tasks.queue_output(output, media=False, text=True)
        messages.info(request, f"Writing new text for {output.target}…")
    elif action == "rerender":
        tasks.queue_output(output, media=True, text=False)
        messages.info(request, f"Re-rendering {output.target}…")
    elif action == "replan":
        tasks.queue_output(output, media=True, text=False, replan=True)
        messages.info(request, f"Making a new viral plan for {output.target} and re-rendering…")
    elif action == "toggle-posted":
        publisher = get_publisher(output.target.platform)
        if output.posted:
            result = publisher.unpublish(output)
        else:
            result = publisher.publish(output, url=request.POST.get("post_url", ""))
        level = messages.SUCCESS if result.ok else messages.ERROR
        messages.add_message(request, level, f"{output.target}: {result.message}")
    else:
        raise Http404("Unknown action")
    url = reverse("studio:day_detail", args=[day.campaign_id, day.day_number])
    return redirect(f"{url}#tab-{output.pk}")


@login_required
def day_detail(request, pk, day):
    campaign = get_object_or_404(Campaign, pk=pk)
    day_post = get_object_or_404(campaign.day_posts, day_number=day)
    outputs = day_post.outputs.select_related("target").prefetch_related("files").order_by(
        "target__platform", "target__format"
    )
    numbers = list(campaign.day_posts.values_list("day_number", flat=True))
    context = {
        "campaign": campaign,
        "day": day_post,
        "panels": [build_panel(o) for o in outputs],
        "prev_day": day - 1 if day - 1 in numbers else None,
        "next_day": day + 1 if day + 1 in numbers else None,
    }
    return render(request, "studio/day_detail.html", context)
