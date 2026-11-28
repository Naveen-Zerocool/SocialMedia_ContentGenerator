"""Turn a PlatformOutput into the fields shown (and copied) on the day page."""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import PlatformOutput
from .services import platforms


@dataclass
class TextField:
    name: str  # model field / form key
    label: str
    value: str
    multiline: bool = False
    limit: int | None = None
    help: str = ""
    readonly: bool = False


@dataclass
class OutputPanel:
    output: PlatformOutput
    label: str
    fields: list[TextField] = field(default_factory=list)
    body_field: str = ""  # which field holds the main post text
    body_limit: int | None = None
    hashtag_join: str = "\n\n"  # how hashtags are appended to the body ("" = not appended)
    files: list = field(default_factory=list)

    @property
    def folder(self) -> str:
        return self.files[0].file.name.rsplit("/", 1)[0] if self.files else ""


def _hashtags(o: PlatformOutput) -> str:
    return " ".join(f"#{h}" for h in o.hashtags)


def build_panel(o: PlatformOutput) -> OutputPanel:
    spec = o.target.spec
    p = spec.platform
    text = platforms.get_platform(p).text
    panel = OutputPanel(output=o, label=spec.label, files=o.ordered_files())
    hashtags = TextField("hashtags", "Hashtags", _hashtags(o), limit=None, help=f"Up to {text.max_hashtags}, separated by spaces.")

    if p == platforms.YOUTUBE:
        panel.fields = [
            TextField("title", "Title", o.title, limit=text.title, help=f"Best under {text.title_ideal} characters."),
            TextField("description", "Description", o.description, multiline=True, help="Hashtags are added on the last line when you copy the full description."),
            hashtags,
            TextField("tags", "Tags (paste into YouTube Studio → Tags)", ", ".join(o.tags), limit=text.tags_total_chars),
        ]
        if o.extra.get("category"):
            panel.fields.append(TextField("category", "Category", o.extra["category"], readonly=True))
        panel.body_field, panel.body_limit, panel.hashtag_join = "description", text.description, "youtube"
    elif p == platforms.REDDIT:
        subs = " ".join(f"r/{s}" for s in o.extra.get("subreddits", []))
        panel.fields = [
            TextField("title", "Title", o.title, limit=text.title),
            TextField("description", "Body text (optional)", o.description, multiline=True),
            TextField("subreddits", "Suggested subreddits", subs, readonly=True, help="Read each subreddit's rules before posting."),
        ]
        if o.extra.get("flair"):
            panel.fields.append(TextField("flair", "Suggested flair", o.extra["flair"], readonly=True))
        panel.body_field, panel.body_limit, panel.hashtag_join = "description", text.description, ""
    else:
        fields = []
        if p == platforms.FACEBOOK:
            fields.append(TextField("title", "Title (for the video/Reel)", o.title, limit=text.title))
        label = {platforms.X: "Post text", platforms.THREADS: "Post text"}.get(p, "Caption")
        fields += [TextField("caption", label, o.caption, multiline=True), hashtags]
        if o.extra.get("alt_text"):
            fields.append(TextField("alt_text", "Alt text (accessibility)", o.extra["alt_text"], readonly=True))
        panel.fields = fields
        panel.body_field, panel.body_limit = "caption", text.description
        panel.hashtag_join = " " if p == platforms.X else "\n\n"
    return panel
