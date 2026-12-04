"""Background tasks: plan a campaign, then render media and write text per output.

generate_campaign(campaign_id)
    plan days -> (AI captions) -> render_campaign
render_campaign(campaign_id)
    generated music per day -> produce_target (one task per platform target):
        for each day in order: viral plan (hook, order, pacing, ...) -> render_output (queued)
        then generate_texts (in day order, so each day avoids earlier titles)
"""

from __future__ import annotations

import logging
import os
import tempfile

from celery import group, shared_task
from django.core.files import File
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import Campaign, DayPost, MusicTrack, OutputFile, PlatformOutput
from .services import image_ops, music_synth, planner, platforms, video
from .services.ai import captions as ai_captions
from .services.ai import claude, metadata, placeholder, viral

log = logging.getLogger(__name__)


def _set_campaign(campaign_id: int, status: str, message: str = "") -> None:
    Campaign.objects.filter(pk=campaign_id).update(status=status, status_message=message)
    if status in (Campaign.DONE, Campaign.FAILED):
        _finish_run(campaign_id)


def _start_run(campaign_id: int) -> None:
    """Record when a generation run (generate, re-render or retry) starts."""
    Campaign.objects.filter(pk=campaign_id).update(generation_started_at=timezone.now(), generation_finished_at=None)


def _finish_run(campaign_id: int) -> None:
    """Record when the run finished. Later single-output updates don't move it."""
    Campaign.objects.filter(
        pk=campaign_id, generation_started_at__isnull=False, generation_finished_at__isnull=True
    ).update(generation_finished_at=timezone.now())


# --- Orchestration ----------------------------------------------------------

@shared_task
def generate_campaign(campaign_id: int) -> None:
    """Plan the days (and AI captions), then start rendering."""
    campaign = Campaign.objects.get(pk=campaign_id)
    _start_run(campaign_id)
    _set_campaign(campaign_id, Campaign.PLANNING, "Choosing images and music for each day…")
    notes: list[str] = []
    try:
        _delete_generated_music(campaign)
        planner.build_day_posts(campaign, notes=notes)
    except planner.PlanningError as exc:
        _set_campaign(campaign_id, Campaign.FAILED, str(exc))
        return
    Campaign.objects.filter(pk=campaign_id).update(plan_notes="\n".join(notes))

    if campaign.caption_mode == Campaign.CAPTION_AI:
        if claude.is_configured():
            _set_campaign(campaign_id, Campaign.PLANNING, "Writing captions for the images…")
            notes += _write_ai_captions(campaign)
        else:
            notes.append("AI captions skipped: no ANTHROPIC_API_KEY is set.")

    if campaign.caption_mode == Campaign.CAPTION_MANUAL:
        _set_campaign(
            campaign_id,
            Campaign.DRAFT,
            " ".join(
                [
                    "Days are planned. Type the captions for each day (Admin → Day posts), then use "
                    "'Render campaign' to create the videos and images.",
                    *notes,
                ]
            ),
        )
        return
    render_campaign.delay(campaign_id, " ".join(notes), False, True)  # same run: keep the start time


def _write_ai_captions(campaign: Campaign) -> list[str]:
    themes: list[str] = []
    for day in campaign.day_posts.all():
        # One request per image set (vertical and horizontal sets have different images).
        for index, group in enumerate(day.groups()):
            try:
                theme, caps = ai_captions.generate_for_day(day, themes, group)
            except claude.ClaudeError as exc:
                log.warning("Caption generation failed for %s: %s", day, exc)
                return [f"AI captions stopped at day {day.day_number}: {exc}"]
            if index == 0:
                themes.append(theme)
                day.theme = theme
                day.save(update_fields=["theme"])
            for link, cap in zip(day.links(group), caps):
                link.caption = cap
                link.save(update_fields=["caption"])
    return []


@shared_task
def render_campaign(campaign_id: int, note: str = "", only_failed: bool = False, continue_run: bool = False) -> None:
    """Create generated music if needed, then queue media and text tasks.

    ``continue_run`` is True when called by generate_campaign (the run already started).
    """
    campaign = Campaign.objects.get(pk=campaign_id)
    if not continue_run:
        _start_run(campaign_id)
    outputs = PlatformOutput.objects.filter(day_post__campaign=campaign).select_related("target", "day_post")
    if only_failed:
        outputs = outputs.filter(
            Q(media_status=PlatformOutput.FAILED)
            | Q(text_status=PlatformOutput.FAILED)
            | Q(text_is_placeholder=True, text_error__gt="")
        )
    outputs = list(outputs.order_by("day_post__day_number"))
    if not outputs:
        _set_campaign(campaign_id, Campaign.FAILED, "Nothing to render. Check the campaign's platforms.")
        return

    if campaign.music_mode == Campaign.MUSIC_GENERATED:
        _set_campaign(campaign_id, Campaign.RENDERING, "Composing copyright-free music…")
        _ensure_generated_music(campaign)

    PlatformOutput.objects.filter(pk__in=[o.pk for o in outputs]).update(
        media_status=PlatformOutput.PENDING, text_status=PlatformOutput.PENDING, media_error="", text_error=""
    )
    _set_campaign(campaign_id, Campaign.RENDERING, note or "Rendering media and writing text…")

    by_target: dict[int, list[int]] = {}
    for o in outputs:
        by_target.setdefault(o.target_id, []).append(o.pk)
    # One task per platform target: viral plan per day (in order) -> queue render -> write text.
    work = group(produce_target.si(pks, 0, not only_failed) for pks in by_target.values())
    transaction.on_commit(work.apply_async)


@shared_task(bind=True, max_retries=5)
def produce_target(self, output_ids: list[int], start: int = 0, replan: bool = True) -> None:
    """Plan each day's post for one platform target, queue its render, then write the texts.

    Days are planned in order so each plan can avoid repeating earlier hooks.
    On a temporary API error the task retries from the day that failed.
    """
    for index in range(start, len(output_ids)):
        output_id = output_ids[index]
        try:
            _make_plan(output_id, replan=replan, allow_retry=self.request.retries < self.max_retries)
        except claude.ClaudeRetryable as exc:
            raise self.retry(args=[output_ids, index, replan], exc=exc, countdown=min(30 * 2**self.request.retries, 600))
        render_output.delay(output_id)
    generate_texts.delay(output_ids)


@shared_task(bind=True, max_retries=5)
def replan_output(self, output_id: int) -> None:
    """Make a fresh viral plan for one output, then re-render it."""
    try:
        _make_plan(output_id, replan=True, allow_retry=self.request.retries < self.max_retries)
    except claude.ClaudeRetryable as exc:
        raise self.retry(exc=exc, countdown=min(30 * 2**self.request.retries, 600))
    render_output.delay(output_id)


def _make_plan(output_id: int, replan: bool = True, allow_retry: bool = False) -> None:
    output = PlatformOutput.objects.select_related("target", "day_post__campaign").get(pk=output_id)
    if output.plan and not replan:
        return
    campaign = output.day_post.campaign
    images = output.images()
    if not campaign.use_viral_plan:
        plan = viral.fallback_plan(output, len(images), "AI viral plan is turned off for this campaign.")
    elif not claude.is_configured():
        plan = viral.fallback_plan(output, len(images), "No API key: using default pacing and order.")
    else:
        try:
            plan = viral.generate(output, images, _previous_hooks(output))
        except claude.ClaudeRetryable:
            if allow_retry:
                raise
            plan = viral.fallback_plan(output, len(images), "The AI was unavailable; using defaults.")
        except claude.ClaudeError as exc:
            log.warning("Viral plan for %s failed: %s", output, exc)
            plan = viral.fallback_plan(output, len(images), f"AI plan failed: {exc}"[:300])
    PlatformOutput.objects.filter(pk=output_id).update(plan=plan)


def _previous_hooks(output: PlatformOutput) -> list[str]:
    earlier = PlatformOutput.objects.filter(
        target=output.target, day_post__day_number__lt=output.day_post.day_number
    ).order_by("day_post__day_number").values_list("plan", flat=True)
    return [p.get("hook_text") for p in earlier if p and p.get("hook_text")]


def _video_seconds(campaign: Campaign) -> float:
    longest = 0.0
    for target in campaign.targets.all():
        spec = target.spec
        if spec.is_video:
            # With Auto pacing, size the music for the slowest pacing the AI may choose.
            seconds = (
                campaign.seconds_per_image
                if not campaign.auto_pacing
                else platforms.pacing_for(spec.format)["max"]
            )
            timing = video.plan_timing(campaign.images_per_post, seconds, spec.max_seconds)
            longest = max(longest, timing.total)
    return longest


def _ensure_generated_music(campaign: Campaign) -> None:
    seconds = _video_seconds(campaign)
    if not seconds:
        return  # image-only campaign: no music needed
    for day in campaign.day_posts.select_related("music"):
        track = day.music
        if track and track.source == MusicTrack.GENERATED and (track.duration or 0) >= seconds - 0.1:
            continue
        new_track = music_synth.create_track(seconds + 1, seed=campaign.pk * 1000 + day.day_number)
        day.music = new_track
        day.save(update_fields=["music"])
        if track and track.source == MusicTrack.GENERATED and not track.day_posts.exists():
            track.delete()


def _delete_generated_music(campaign: Campaign) -> None:
    ids = list(
        campaign.day_posts.filter(music__source=MusicTrack.GENERATED).values_list("music_id", flat=True)
    )
    for track in MusicTrack.objects.filter(pk__in=ids):
        if not track.day_posts.exclude(campaign=campaign).exists():
            track.delete()


def update_campaign_status(campaign_id: int) -> None:
    qs = PlatformOutput.objects.filter(day_post__campaign_id=campaign_id)
    busy = {PlatformOutput.PENDING, PlatformOutput.RENDERING}
    if qs.filter(media_status__in=busy).exists() or qs.filter(text_status__in=busy).exists():
        return
    total = qs.count()
    failed = qs.filter(media_status=PlatformOutput.FAILED).count() + qs.filter(text_status=PlatformOutput.FAILED).count()
    placeholders = qs.filter(text_is_placeholder=True).count()
    if failed and failed >= total * 2:
        _set_campaign(campaign_id, Campaign.FAILED, "Everything failed. Open an output in the admin to see the error.")
        return
    parts = [f"Ready: {total} outputs."]
    if failed:
        parts.append(f"{failed} step(s) failed; use 'Retry failed' to try them again.")
    if placeholders:
        parts.append(f"{placeholders} output(s) use placeholder text (no API key or AI error).")
    _set_campaign(campaign_id, Campaign.DONE, " ".join(parts))


def queue_output(output: PlatformOutput, media: bool = True, text: bool = True, replan: bool = False) -> None:
    """Re-render one output's media (optionally with a new viral plan) and/or rewrite its text."""
    fields = {}
    if media:
        fields.update(media_status=PlatformOutput.PENDING, media_error="")
    if text:
        fields.update(text_status=PlatformOutput.PENDING, text_error="")
    PlatformOutput.objects.filter(pk=output.pk).update(**fields)
    _set_campaign(output.day_post.campaign_id, Campaign.RENDERING, "Updating day %d…" % output.day_post.day_number)
    if media and replan:
        transaction.on_commit(lambda: replan_output.delay(output.pk))
    elif media:
        transaction.on_commit(lambda: render_output.delay(output.pk))
    if text:
        transaction.on_commit(lambda: generate_text.delay(output.pk))


# --- Media ------------------------------------------------------------------

def _clear_media(output: PlatformOutput) -> None:
    for f in output.files.all():
        f.delete()
    if output.thumbnail:
        output.thumbnail.delete(save=False)


@shared_task
def render_output(output_id: int) -> None:
    output = PlatformOutput.objects.select_related("target", "day_post__campaign", "day_post__music").get(pk=output_id)
    PlatformOutput.objects.filter(pk=output_id).update(media_status=PlatformOutput.RENDERING, media_error="")
    try:
        _render(output)
    except Exception as exc:  # noqa: BLE001 - any failure is recorded on the output
        log.exception("Rendering %s failed", output)
        PlatformOutput.objects.filter(pk=output_id).update(media_status=PlatformOutput.FAILED, media_error=str(exc)[:2000])
    else:
        PlatformOutput.objects.filter(pk=output_id).update(media_status=PlatformOutput.DONE)
    update_campaign_status(output.day_post.campaign_id)


def _render(output: PlatformOutput) -> None:
    day: DayPost = output.day_post
    campaign = day.campaign
    spec = output.target.spec
    use_captions = campaign.caption_mode != Campaign.CAPTION_NONE
    plan = output.plan or {}
    links = output.image_links()  # this format's image set (portrait/landscape/shared)
    if not links:
        raise RuntimeError("This day has no images")
    # The viral plan may put the strongest image first.
    order = plan.get("image_order") or []
    if sorted(order) == list(range(len(links))):
        links = [links[i] for i in order]
    if spec.format == platforms.IMAGE_POST:
        links = links[:1]
    elif not spec.is_video:
        links = links[: spec.max_images]

    overlays = campaign.viral_overlays
    hook = (plan.get("hook_text") or "").strip() if overlays else ""
    cta = (plan.get("cta_text") or "").strip() if overlays and len(links) > 1 else ""

    _clear_media(output)
    base = f"day{day.day_number:02d}_{spec.platform}_{spec.format}"
    with tempfile.TemporaryDirectory() as tmp:
        frames = []
        for i, link in enumerate(links):
            img = image_ops.prepare(link.image.image.path, spec)
            if use_captions and link.caption.strip():
                img = image_ops.draw_caption(img, link.caption, spec)
            if i == 0 and hook:
                img = image_ops.draw_hook(img, hook, spec)
            if i == len(links) - 1 and cta:
                img = image_ops.draw_cta(img, cta, spec)
            path = os.path.join(tmp, f"{base}_{i + 1}.jpg")
            image_ops.save_jpeg(img, path)
            frames.append(path)

        if spec.is_video:
            music = day.music.file.path if (day.music and campaign.music_mode != Campaign.MUSIC_NONE) else None
            out_path = os.path.join(tmp, f"{base}.mp4")
            seconds = plan.get("seconds_per_image") or campaign.seconds_for(spec.format)
            timing = video.render_video(frames, out_path, spec, seconds, music, seed=output.pk)
            _attach(output, out_path, OutputFile.VIDEO, 0)
            thumb_path = os.path.join(tmp, f"{base}_thumb.jpg")
            thumb_size = spec.thumbnail or (spec.width, spec.height)
            if spec.format == platforms.LONG_VIDEO and plan.get("thumbnail_text"):
                # Custom thumbnail: strongest image + big words (drives click-through on YouTube).
                image_ops.save_jpeg(
                    image_ops.make_thumbnail(links[0].image.image.path, thumb_size, plan["thumbnail_text"]), thumb_path
                )
            else:
                video.extract_thumbnail(out_path, thumb_path, thumb_size, at=min(1.0, timing.total / 2))
            output.duration = timing.total
        else:
            for i, path in enumerate(frames):
                _attach(output, path, OutputFile.IMAGE, i)
            thumb_path = frames[0]
            output.duration = None

        with open(thumb_path, "rb") as fh:
            output.thumbnail.save(f"{base}_thumb.jpg", File(fh), save=False)
    output.width, output.height = spec.width, spec.height
    output.save(update_fields=["thumbnail", "width", "height", "duration", "updated_at"])


def _attach(output: PlatformOutput, path: str, kind: str, position: int) -> None:
    with open(path, "rb") as fh:
        f = OutputFile(output=output, kind=kind, position=position, size_bytes=os.path.getsize(path))
        f.file.save(os.path.basename(path), File(fh), save=False)
        f.save()


# --- Text -------------------------------------------------------------------

@shared_task(bind=True, max_retries=5)
def generate_text(self, output_id: int) -> None:
    """Write the text for one output."""
    _texts_in_order(self, [output_id], single=True)


@shared_task(bind=True, max_retries=5)
def generate_texts(self, output_ids: list[int]) -> None:
    """Write the text for several outputs of one platform, in day order.

    Running them in order lets each day see the earlier days' titles and avoid
    repeating them. On a temporary API error the task retries from the output
    that failed.
    """
    _texts_in_order(self, output_ids)


def _texts_in_order(task, output_ids: list[int], single: bool = False) -> None:
    for index, output_id in enumerate(output_ids):
        try:
            _write_text(output_id, allow_retry=task.request.retries < task.max_retries)
        except claude.ClaudeRetryable as exc:
            remaining = output_ids[index:]
            raise task.retry(
                args=[remaining[0]] if single else [remaining],
                exc=exc,
                countdown=min(30 * 2**task.request.retries, 600),
            )


def _write_text(output_id: int, allow_retry: bool) -> None:
    output = PlatformOutput.objects.select_related("target", "day_post__campaign").get(pk=output_id)
    PlatformOutput.objects.filter(pk=output_id).update(text_status=PlatformOutput.RENDERING, text_error="")
    is_placeholder = False
    error = ""
    try:
        if claude.is_configured():
            meta = metadata.generate(output, _previous_titles(output))
        else:
            meta, is_placeholder = placeholder.generate(output), True
    except claude.ClaudeRetryable as exc:
        if allow_retry:
            raise
        meta, is_placeholder, error = placeholder.generate(output), True, str(exc)
    except Exception as exc:  # noqa: BLE001 - fall back to placeholder text, record the error
        log.exception("Text generation for %s failed", output)
        meta, is_placeholder, error = placeholder.generate(output), True, str(exc)[:2000]

    PlatformOutput.objects.filter(pk=output_id).update(
        **meta.as_fields(),
        text_is_placeholder=is_placeholder,
        text_status=PlatformOutput.DONE,
        text_error=error,
    )
    update_campaign_status(output.day_post.campaign_id)


def _previous_titles(output: PlatformOutput) -> list[str]:
    earlier = PlatformOutput.objects.filter(
        target=output.target, day_post__day_number__lt=output.day_post.day_number, text_status=PlatformOutput.DONE
    ).order_by("day_post__day_number")
    titles = []
    for o in earlier:
        text = o.title or o.caption or o.description
        if text:
            titles.append(text.splitlines()[0][:120])
    return titles
