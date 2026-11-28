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

MAX_RESHUFFLE_ATTEMPTS = 200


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

    deck: list[int] = []
    used_sets: set[frozenset[int]] = set()
    plan: list[list[int]] = []

    def refill(exclude: set[int]) -> None:
        fresh = [i for i in pool if i not in exclude]
        rng.shuffle(fresh)
        deck.extend(fresh)
        # Images excluded only because they're already in the current set go
        # to the end of the deck so they're still used in this cycle.
        tail = [i for i in pool if i in exclude]
        rng.shuffle(tail)
        deck.extend(tail)

    for _ in range(days):
        chosen: list[int] | None = None
        for _attempt in range(MAX_RESHUFFLE_ATTEMPTS):
            candidate: list[int] = []
            snapshot = list(deck)
            while len(candidate) < size:
                if not deck:
                    refill(set(candidate))
                nxt = deck.pop(0)
                if nxt in candidate:
                    deck.append(nxt)
                    continue
                candidate.append(nxt)
            key = frozenset(candidate)
            if key not in used_sets or len(used_sets) >= _max_combinations(len(pool), size):
                chosen = candidate
                break
            # Duplicate set: put the cards back, shuffle the deck and try again.
            deck[:] = snapshot
            rng.shuffle(deck)
        if chosen is None:  # combinations exhausted; accept a repeat
            chosen = candidate
        used_sets.add(frozenset(chosen))
        plan.append(chosen)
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


@transaction.atomic
def build_day_posts(campaign, seed: int | None = None):
    """(Re)create the DayPosts, image links and empty PlatformOutputs for a campaign.

    Music is assigned here only in 'library' mode; generated music is created
    by the background task because it takes time.
    """
    from studio.models import Campaign, DayPost, DayPostImage, MusicTrack, PlatformOutput

    seed = campaign.pk if seed is None else seed
    targets = list(campaign.targets.all())
    if not targets:
        raise PlanningError("Pick at least one platform/format for this campaign.")

    image_ids = list(campaign.image_pool().order_by("id").values_list("id", flat=True))
    sets = plan_image_sets(image_ids, campaign.days, campaign.images_per_post, seed=seed)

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
    for index, (image_set, track_id) in enumerate(zip(sets, music)):
        day = DayPost.objects.create(
            campaign=campaign,
            day_number=index + 1,
            date=campaign.start_date + datetime.timedelta(days=index),
            music_id=track_id,
        )
        DayPostImage.objects.bulk_create(
            [DayPostImage(day_post=day, image_id=img_id, position=pos) for pos, img_id in enumerate(image_set)]
        )
        PlatformOutput.objects.bulk_create([PlatformOutput(day_post=day, target=t) for t in targets])
        days.append(day)
    return days
