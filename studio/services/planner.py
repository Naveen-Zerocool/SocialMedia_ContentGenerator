"""Decide which images and which music each day of a campaign gets.

Rules for images:
1. Every image in the pool is used once before any image repeats.
2. After the pool is used up it is reshuffled, and no two days get the same
   *set* of images (as long as enough combinations exist).
3. A single day never contains the same image twice.
"""

from __future__ import annotations

import datetime
import random
from collections.abc import Sequence

from django.db import transaction

MAX_RESHUFFLE_ATTEMPTS = 200  # tries to find an unused set of images for a day


class PlanningError(ValueError):
    pass


def plan_image_sets(pool: Sequence[int], days: int, per_post: int, seed: int | None = None) -> list[list[int]]:
    """Return ``days`` lists of image ids, each with ``per_post`` distinct ids.

    If the pool is smaller than ``per_post``, every day uses the whole pool
    (in a different order).
    """
    pool = list(dict.fromkeys(pool))  # de-duplicate, keep order
    if not pool:
        raise PlanningError("There are no active images to use. Upload some images first.")
    if days < 1 or per_post < 1:
        raise PlanningError("days and per_post must be at least 1")
    rng = random.Random(seed)
    size = min(per_post, len(pool))
    all_combinations = _max_combinations(len(pool), size)

    # Images not yet used in the current cycle through the pool.
    remaining: list[int] = list(pool)
    used_sets: set[frozenset[int]] = set()
    plan: list[list[int]] = []

    for _ in range(days):
        candidate: list[int] = []
        fill: list[int] = []
        for _attempt in range(MAX_RESHUFFLE_ATTEMPTS):
            # Take unused images first; only top up with already-used ones at
            # the end of a cycle, so every image appears before any repeats.
            fresh = rng.sample(remaining, min(size, len(remaining)))
            others = [i for i in pool if i not in fresh]
            fill = rng.sample(others, size - len(fresh))
            candidate = fresh + fill
            rng.shuffle(candidate)
            if frozenset(candidate) not in used_sets or len(used_sets) >= all_combinations:
                break
        else:
            # The leftover images of this cycle only form sets already used.
            # A repeated post is worse than a slightly uneven order, so pick
            # any unused set from the whole pool instead.
            for _attempt in range(MAX_RESHUFFLE_ATTEMPTS):
                candidate = rng.sample(pool, size)
                if frozenset(candidate) not in used_sets:
                    fill = [i for i in candidate if i not in remaining]
                    break
        used_sets.add(frozenset(candidate))
        plan.append(candidate)

        remaining = [i for i in remaining if i not in candidate]
        if not remaining:
            # New cycle; images used as top-up today already count toward it.
            remaining = [i for i in pool if i not in fill]
    return plan


def _max_combinations(n: int, k: int) -> int:
    from math import comb

    return comb(n, k)


def plan_music(track_ids: Sequence[int], days: int, seed: int | None = None) -> list[int | None]:
    """Pick a random track for each day, avoiding the same track two days in a row."""
    tracks = list(dict.fromkeys(track_ids))
    if not tracks:
        return [None] * days
    rng = random.Random(seed)
    picks: list[int | None] = []
    previous = None
    for _ in range(days):
        options = [t for t in tracks if t != previous] or tracks
        previous = rng.choice(options)
        picks.append(previous)
    return picks


GROUP_WORDS = {"vertical": ("portrait", "vertical formats"), "horizontal": ("landscape", "16:9 formats")}


def pool_for_group(images: list[tuple[int, str]], group: str, per_post: int, days: int) -> tuple[list[int], list[str]]:
    """Choose the image pool for one group from (id, orientation) pairs.

    vertical -> portrait images, horizontal -> landscape images. If there are fewer
    than one post's worth, square images are added; if still too few, every image is
    used (other shapes then get a blurred background). Returns (ids, notes).
    """
    all_ids = [i for i, _ in images]
    if group == "all":
        return all_ids, []
    wanted = "portrait" if group == "vertical" else "landscape"
    word, formats = GROUP_WORDS[group]
    primary = [i for i, o in images if o == wanted]
    squares = [i for i, o in images if o == "square"]
    notes = []
    if len(primary) >= per_post:
        pool = primary
    elif len(primary) + len(squares) >= per_post:
        pool = primary + squares
        notes.append(f"Only {len(primary)} {word} image(s) for {formats}: square images were added.")
    else:
        pool = all_ids
        notes.append(
            f"Only {len(primary)} {word} image(s) for {formats}: other images were used too "
            "(shown on a blurred background). Upload more to fix this."
        )
    needed = days * per_post
    if 0 < len(pool) < needed:
        notes.append(
            f"{formats.capitalize()}: {len(pool)} images for {needed} image slots, so images repeat "
            f"(each one is used before any repeats)."
        )
    return pool, notes


def needed_groups(campaign) -> list[str]:
    groups = {campaign.image_group_for(t.spec) for t in campaign.targets.all()}
    return sorted(groups)


@transaction.atomic
def build_day_posts(campaign, seed: int | None = None, notes: list[str] | None = None):
    """(Re)create the DayPosts, image links and empty PlatformOutputs for a campaign.

    With 'match' image shapes, vertical and horizontal formats get separate image
    sets (each with its own rotation); otherwise all formats share one set per day.
    Music is assigned here only in 'library' mode; generated music is created
    by the background task because it takes time. Planning remarks (e.g. too few
    portrait images) are appended to ``notes``.
    """
    from studio.models import Campaign, DayPost, DayPostImage, MusicTrack, PlatformOutput

    seed = campaign.pk if seed is None else seed
    notes = notes if notes is not None else []
    targets = list(campaign.targets.all())
    if not targets:
        raise PlanningError("Pick at least one platform/format for this campaign.")

    images = [
        (img.id, img.orientation or _orientation(img.width, img.height))
        for img in campaign.image_pool().order_by("id").only("id", "orientation", "width", "height")
    ]
    if not images:
        raise PlanningError("There are no active images to use. Upload some images first.")
    sets_by_group: dict[str, list[list[int]]] = {}
    for offset, group in enumerate(needed_groups(campaign)):
        pool, group_notes = pool_for_group(images, group, campaign.images_per_post, campaign.days)
        notes.extend(group_notes)
        sets_by_group[group] = plan_image_sets(pool, campaign.days, campaign.images_per_post, seed=seed + offset)

    music: list[int | None] = [None] * campaign.days
    if campaign.music_mode == Campaign.MUSIC_LIBRARY:
        track_ids = list(
            MusicTrack.objects.filter(is_active=True, source=MusicTrack.UPLOADED).order_by("id").values_list("id", flat=True)
        )
        if not track_ids:
            raise PlanningError("Music mode is 'library' but there are no active uploaded songs.")
        music = plan_music(track_ids, campaign.days, seed=seed)

    campaign.day_posts.all().delete()
    days = []
    for index, track_id in enumerate(music):
        day = DayPost.objects.create(
            campaign=campaign,
            day_number=index + 1,
            date=campaign.start_date + datetime.timedelta(days=index),
            music_id=track_id,
        )
        DayPostImage.objects.bulk_create(
            [
                DayPostImage(day_post=day, image_id=img_id, group=group, position=pos)
                for group, sets in sets_by_group.items()
                for pos, img_id in enumerate(sets[index])
            ]
        )
        PlatformOutput.objects.bulk_create([PlatformOutput(day_post=day, target=t) for t in targets])
        days.append(day)
    return days


def _orientation(width: int, height: int) -> str:
    if not width or not height or abs(width - height) <= max(width, height) * 0.05:
        return "square"
    return "landscape" if width > height else "portrait"
