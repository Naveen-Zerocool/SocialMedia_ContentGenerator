# Social Media Content Generator

A Django app, run with Docker, that turns your photos (and optionally your music) into
ready-to-post content for **YouTube, Instagram, X, Threads, Facebook and Reddit**, for
any number of days at a time (7, 14, 30, …).

For every day and every platform you pick, it creates:

- **Media in the right size for that platform:** a slideshow video (4–5 photos with slow
  zoom/pan and crossfades) or an image / carousel post.
- **Music:** a random song from your library, or a calm **copyright-free track composed by
  the app** (synthesised from scratch, no samples).
- **Text written by Claude** in the language you choose: title, description, keyword tags,
  hashtags, captions, subreddit suggestions, written for each platform's limits and
  best practices.
- **An AI viral plan per platform and day:** the hook on the first frame, a call to action
  at the end, the strongest image first, the pacing, YouTube thumbnail text, the best time
  to post and growth tips.
- **Optional captions drawn on the images** (AI-written or typed by you), in any script
  (Latin, Devanagari, Tamil, Arabic, CJK, …).

You review each day in the web app, edit anything, **download the file**, **copy the text**
with one click, paste it on the platform, and mark it as posted.

> Phase 1 posts manually (download + copy). Automatic posting through each platform's
> API is planned for phase 2; the code has a publisher interface ready for it.

---

## 1. Requirements

- **Docker Desktop** (Windows/macOS) or Docker Engine + Compose (Linux)
- About 3 GB of free disk space for the image (ffmpeg and fonts)
- Optional: an **Anthropic API key** for AI-written text and captions
  ([console.anthropic.com](https://console.anthropic.com/)). Without a key the app still
  creates all media and fills in simple placeholder text.

Everything else (Python, Django, ffmpeg, fonts, PostgreSQL, Redis) is installed inside the
containers by `docker compose build`.

## 2. Setup

```powershell
# 1. Create your settings file
copy .env.example .env      # macOS/Linux: cp .env.example .env
```

Open `.env` and set at least:

| Setting | What to put |
|---|---|
| `DJANGO_SECRET_KEY` | Any long random string |
| `ANTHROPIC_API_KEY` | Your Claude API key (optional) |
| `CLAUDE_MODEL` | Default `claude-opus-5-5` |
| `CLAUDE_EFFORT` | `low`, `medium` (default) or `high`. Higher is better text but slower and costs more |

```powershell
# 2. Build and start (first build takes a few minutes)
docker compose up -d --build

# 3. Create your admin login
docker compose exec web python manage.py createsuperuser
```

Open **http://localhost:8000** and sign in.

Want to try it before uploading your own photos? Create 12 sample images and a demo campaign:

```powershell
docker compose exec web python manage.py seed_demo --campaign
```

## 3. How to use it

1. **Upload images:** *Upload images* button (or Admin → Image assets → *Bulk upload*).
   Select many files at once or upload one or more **.zip** files. Folders inside the ZIP are
   fine; unsupported files are skipped and listed. Add an optional description to an image
   in the admin to help the AI write accurate text.
2. **Upload music (optional):** *Upload music* (mp3, wav, m4a, aac, ogg, flac, or a ZIP).
   Only use music you have the rights to.
3. **Create a campaign:** *New campaign*:
   - *Topic*, *audience*, *tone* and *language*. These steer all the generated text.
   - *Days*: any number from 1 to 365 (e.g. 7, 14, 30), and the *start date*.
   - *Platforms & formats*: tick any combination (for example YouTube Short + Instagram
     carousel + X video).
   - *Image shapes*: **Match** (default) gives portrait images to vertical formats and
     landscape images to 16:9 formats; **Every image** uses all images in every format
     (other shapes get a blurred background). See below.
   - *Images per post* (3–5), *music* (none / my library / generate),
     *text on images* (none / AI / type my own).
   - *Seconds per image*: leave **empty for Auto** (the AI picks the pacing per platform:
     about 1.5–4 s for Shorts/Reels, 3–10 s for 16:9 videos), or type any value from 1 to 60
     to use it everywhere.
   - *Images*: leave empty to use all active images, or pick specific ones.
   - *AI viral plan* and *hook and call-to-action text* (both on by default). See below.
   - Optional: *let Claude search the web for trending keywords*. This is slower and costs more.
4. Click **Save and generate content**. The campaign page shows live progress, plus when
   generation **started**, when it **finished** and the **time taken** (also on the campaign
   list and in the admin). "Re-render" and "Retry failed" start a new timing run;
   re-rendering a single output doesn't.

   **Time zone:** all times are shown in your **browser's time zone**, detected automatically.
   To change it, click the time zone in the top bar (e.g. `Asia/Kolkata`) and pick another,
   or go back to "Use my browser's time zone". The choice is saved in that browser.
   `TIME_ZONE` in `.env` is only the fallback before the browser's zone is known.
5. Open a **day**. Each platform has its own tab:
   - Watch the video / view the images, then **Download**.
   - Edit the text if you like (**Save changes**), then **Copy** single fields or
     **Copy full post** (body + hashtags formatted the way that platform expects).
     Character counters turn red when you're over a limit.
   - **Regenerate text** or **Re-render** one output at any time.
   - The **Viral strategy** card shows the hook, pacing, thumbnail text (with a download
     link for 16:9 YouTube videos), best posting time and tips. **New AI plan & re-render**
     tries a different plan.
   - After posting, click **Mark as posted** (optionally paste the post link).

### The AI viral plan

Before rendering, Claude looks at each day's images and plans the post for that platform,
following a playbook per format (stored in `studio/services/ai/viral.py`):

| | What the plan decides |
|---|---|
| **YouTube Shorts** | A bold hook in the first second, fast pacing (15–35 s total), the strongest image first, a "subscribe" end card, tips like pinning a question comment |
| **YouTube 16:9** | 2–4 high-contrast thumbnail words (a custom 1280×720 thumbnail is created), a title angle that complements the thumbnail, calmer pacing |
| **Reels / Facebook / X / Threads** | Hook for muted autoplay, share-driving CTAs, conversational tone on Threads |
| **Reddit** | Plain, honest hooks and no "subscribe" CTA (Redditors dislike marketing) |
| **Carousels / image posts** | Most eye-catching image first, "save this" CTA on the last slide |

Each day gets a different hook from the earlier days, and the title and description are written
to match the plan's angle. Your own *seconds per image* always overrides the AI's pacing.
Without an API key, or with the plan turned off, sensible defaults are used (original image
order, standard pacing, general posting times) and the card says so.

### Images and music: how days are planned

- Every image is used once before any image repeats. After that the images are reshuffled,
  and no two days get the same set of images (as long as enough combinations exist).
  Example: 25 images, 5 days, 5 images per video means every image is used exactly once.
- **Image shapes, Match (default):** vertical formats (Shorts, Reels, 4:5 posts and carousels)
  draw from your **portrait** images and 16:9 formats from your **landscape** images. Each
  set has its own rotation, so with 25 portrait and 25 landscape images, 5 days of
  Shorts + 16:9 videos use each image exactly once. Formats of the same shape on the same day
  share their images (a Short and a Reel on day 3 show the same portrait set). If there
  are too few images of a shape, square images are added, then any image (shown on a
  blurred background), and the campaign status tells you so.
- **Image shapes, Every image:** all formats share one image set per day, whatever its
  shape. Images that don't match a format are shown whole on a blurred background.
- In library mode, songs are picked at random, never the same song two days in a row.
- In generated mode, every day gets its own unique track (ambient or lo-fi style, random
  key and tempo).

### Typing your own captions

Choose *"I'll type captions myself"* and click *Save and generate content*. The days are
planned but not rendered. Edit each day under **Admin → Day posts** (one caption per image),
then click **Re-render** on the campaign page.

## 4. Platform formats

| Platform | Formats | Size | Video length | Text limits used |
|---|---|---|---|---|
| YouTube | Video 16:9, Short 9:16 | 1920×1080 / 1080×1920 | Shorts ≤ 3 min | Title 100, description 5000, tags 500 chars total, 3–5 hashtags |
| Instagram | Reel 9:16, photo / carousel 4:5 | 1080×1920 / 1080×1350 | ≤ 3 min | Caption 2200, 3–5 hashtags |
| Facebook | Video 16:9, Reel 9:16, photo / multi-photo 4:5 | 1920×1080 / 1080×1920 / 1080×1350 | Reels ≤ 90 s | Short post, 1–3 hashtags |
| X | Video 16:9 or 9:16, image 16:9, multi-image 4:5 (≤4) | 1920×1080 / 1080×1920 / 1600×900 / 1080×1350 | ≤ 140 s | 280 chars incl. hashtags, 1–2 hashtags |
| Threads | Video 9:16, image / carousel 4:5 | 1080×1920 / 1080×1350 | ≤ 5 min | 500 chars, 1 topic tag |
| Reddit | Video 16:9 or 9:16, image / gallery 4:3 | 1920×1080 / 1080×1920 / 1600×1200 | ≤ 15 min | Title 300, no hashtags, subreddit suggestions |

All videos are MP4 (H.264 High, yuv420p, 30 fps, AAC 48 kHz stereo, fast-start), with audio
normalised to about −14 LUFS. Captions are kept clear of the top and bottom areas where the
platforms draw their own buttons. Platform limits change from time to time; they are
all defined in one file, `studio/services/platforms.py`.

## 5. Where files are stored

Everything is in the `media` folder next to this README (mounted into the containers):

```
media/
  uploads/images/…        your photos
  uploads/music/…         your songs and generated tracks
  outputs/campaign_<id>/day_<NN>/<platform>_<format>/…   rendered videos, images, thumbnails
```

## 6. AI usage and cost

Each output makes two Claude requests: the viral plan and the text (plus one more if the text
broke a length limit). AI captions add one request per day. A 30-day campaign for 3 platforms
is therefore about 180–220 requests. Small preview images (512 px) are sent with each request so the text
matches the photos. Turning on web search adds a few searches per request. Track your usage
in the Anthropic Console.

If a request fails (no key, network, rate limit), the output gets placeholder text, which is
clearly marked. Use **Regenerate text** or **Retry failed** later.

## 7. Useful commands

```powershell
docker compose logs -f worker                       # watch rendering progress / errors
docker compose exec web python manage.py test studio  # run the test suite
docker compose restart worker                       # after changing .env
docker compose down                                 # stop (data is kept)
```

## 8. Troubleshooting

- **Port 8000 already in use:** change `"8000:8000"` in `docker-compose.yml` to e.g.
  `"8080:8000"` and open http://localhost:8080.
- **Build fails with SSL / certificate errors:** your network (antivirus HTTPS scanning or a
  company proxy) intercepts HTTPS. Allow Docker through, or add your proxy's CA certificate to the image.
- **"Rendering failed" on an output:** open it in the admin (Platform outputs) to see the
  ffmpeg error, then use **Retry failed**.
- **Text in Hindi/Tamil/Arabic looks broken on images:** this only happens outside Docker.
  The image installs the Noto fonts and text-shaping library these scripts need.

## 9. Project layout

```
contentgen/            Django settings, URLs, Celery app
studio/
  models.py            ImageAsset, MusicTrack, Campaign, CampaignTarget, DayPost, PlatformOutput, OutputFile
  admin.py             admin, bulk upload, campaign actions
  views.py, presenters.py, templates/, static/   review UI
  tasks.py             Celery pipeline (plan, captions, music, render, text)
  actions.py           generate / render / retry operations
  services/
    platforms.py       sizes, durations and text limits per platform
    planner.py         image and music assignment per day
    image_ops.py       fit-to-canvas and caption drawing
    video.py           ffmpeg slideshow rendering
    music_synth.py     copyright-free music generator
    zip_import.py      safe ZIP / file import
    ai/                Claude client, metadata, captions, placeholder text
  publishers/base.py   publisher interface (manual now, platform APIs in phase 2)
  tests/               test suite
```

## 10. Roadmap (phase 2)

- Post automatically through the YouTube Data API, the Meta Graph API (Instagram, Facebook,
  Threads), the X API and the Reddit API, with OAuth connections stored per account.
- Scheduling posts at the best time per platform.
