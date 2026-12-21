import re

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.text import slugify


class SeoFieldsMixin(models.Model):
    """The fields an SEO team edits, on anything that has a public URL.

    WHY A MIXIN AND NOT TWO COPIES
    ------------------------------
    A story and a marketing page need exactly the same seven things — a title
    for the tab, a description for the result, what a share preview says, which
    address is the real one, and whether to be indexed at all. Written twice
    they drift, and the half that drifts is always the one nobody is looking
    at. `admin_panel.seo` renders these into a response's <head> without caring
    which model they came from, which is only possible because the names match.

    EVERY FIELD IS AN OVERRIDE, NOT A VALUE.
    ---------------------------------------
    Blank means "work it out", and what it works out is already right for most
    pages: the headline is the meta title, the teaser is the description, the
    featured image is the share image. So an SEO team fills in the handful that
    need to differ from what a reader sees, and leaves the rest alone — rather
    than being handed a form of empty boxes that must all be filled before
    anything has a title at all.
    """

    meta_title = models.CharField(
        max_length=200, blank=True,
        help_text="The browser tab and the blue line in Google. Leave blank to "
                  "use the headline. Around 60 characters before it is cut off.",
    )
    meta_description = models.CharField(
        max_length=320, blank=True,
        help_text="The grey summary under the link in Google. Leave blank to "
                  "use the teaser. Around 155 characters before it is cut off.",
    )
    og_title = models.CharField(
        max_length=200, blank=True,
        help_text="The headline on a Facebook or LinkedIn share card. Leave "
                  "blank to use the meta title.",
    )
    og_description = models.CharField(
        max_length=320, blank=True,
        help_text="The text under it on the share card. Leave blank to use the "
                  "meta description.",
    )
    og_image = models.ImageField(
        upload_to="seo/", blank=True, null=True,
        help_text="The picture on the share card. 1200x630 reads best. Leave "
                  "blank to use the page's own image.",
    )
    canonical_url = models.URLField(
        blank=True,
        help_text="Only when this page duplicates another one. Points search "
                  "engines at the address that should be indexed instead.",
    )
    # Two booleans rather than one "index,follow" string. The string form is
    # what goes in the tag, but it is not what anybody is deciding: "should
    # this be in Google" and "should links from it pass on credit" are separate
    # questions, and a free-text field invites `noindex nofollow` (no comma,
    # silently half-ignored) and `none` (valid, and means both, and nobody
    # knows that).
    robots_index = models.BooleanField(
        default=True, help_text="Uncheck to keep this page out of Google.",
    )
    robots_follow = models.BooleanField(
        default=True, help_text="Uncheck to stop links on this page passing on ranking.",
    )

    class Meta:
        abstract = True

    @property
    def robots_directive(self) -> str:
        """What goes in <meta name="robots">."""
        return ",".join([
            "index" if self.robots_index else "noindex",
            "follow" if self.robots_follow else "nofollow",
        ])

    @property
    def is_indexable(self) -> bool:
        """Whether this belongs in the XML sitemap.

        A canonical pointing somewhere else says "the other address is the real
        one", so listing this one in the sitemap would be asking for exactly
        what the canonical asks against.
        """
        return self.robots_index and not self.canonical_url


class LivePostManager(models.Manager):
    """Published AND due.

    Scheduling only works if there is exactly one definition of "a reader can
    see this", and it is applied everywhere. Before this there were three
    copies of `filter(is_published=True)` — the list, the detail page and the
    dashboard — and adding a fourth condition to two of them would have meant a
    scheduled story that was hidden from the list and served happily to anyone
    who guessed its address.
    """

    def get_queryset(self):
        return super().get_queryset().filter(
            is_published=True, published_at__lte=timezone.now(),
        )


class NewsPost(SeoFieldsMixin, models.Model):
    """News / blog posts shown on the member dashboard.

    Authored only by the platform super admin (is_superuser) from the manage
    area — group admins never see the authoring UI.
    """

    TAG_CHOICES = [
        ("AFL", "AFL"),
        ("AFLW", "AFLW"),
        ("NRL", "NRL"),
        ("NRLW", "NRLW"),
        ("EPL", "Premier League"),
        ("LA-LIGA", "La Liga"),
        ("SERIE-A", "Serie A"),
        ("BUNDESLIGA", "Bundesliga"),
        ("UCL", "Champions League"),
        ("ALM", "A-League Men"),
        ("ALW", "A-League Women"),
        ("NBA", "NBA"),
        ("WNBA", "WNBA"),
        ("NBL", "NBL"),
        ("NFL", "NFL"),
        ("NHL", "NHL"),
        ("MLB", "MLB"),
        ("BBL", "Big Bash"),
        ("F1", "Formula 1"),
        ("NEWS", "News"),
        ("BLOG", "Blog"),
    ]
    # Tags whose code is not their competition's slug.
    TAG_SLUGS = {"ALM": "a-league-men", "ALW": "a-league-women"}

    title = models.CharField(max_length=200)
    # Rich-formatted headline (bold/colour/font size etc) from the story editor.
    # `title` stays the plain-text version — derived from this on save — and is
    # what's used for the URL slug, page <title>, email subject and OG tags.
    title_html = models.TextField(blank=True)
    # EDITABLE, but not free-for-all. See `save` for what happens to the old
    # address when this changes.
    slug = models.SlugField(
        max_length=220, unique=True, blank=True,
        help_text="The last part of the story's address. Changing it leaves a "
                  "redirect behind so links already shared keep working.",
    )
    # ONE STORY, SEVERAL CODES.
    #
    # `tag` was a single choice, and a piece about both AFLW and NRLW had to
    # pick one and be wrong on the other — which also meant it was missing from
    # one of the two tag filters readers use to find it. Tags are a list now.
    #
    # `tag` is kept, not dropped: it is a NOT NULL column with data in it, the
    # news list's ?code= filter and a handful of templates still read
    # get_tag_display, and a column removal is the one migration that cannot be
    # walked back on a live database. It is maintained as the FIRST of `tags`
    # (see `save`) so anything still reading it reads the primary tag, and
    # nothing has to be found and changed in the same breath as this feature.
    tag = models.CharField(max_length=10, choices=TAG_CHOICES, default="NEWS")
    tags = models.JSONField(
        default=list, blank=True,
        help_text="Every code this story is about. A piece on AFLW and NRLW "
                  "shows under both.",
    )
    excerpt = models.TextField(blank=True, help_text="Short teaser shown under the headline.")
    # Rich-formatted teaser, same split as title/title_html: `excerpt` keeps the
    # plain-text version because the teaser is reused where markup cannot go —
    # the OG/meta description, the announcement email, and the `truncatechars`
    # cards on the dashboard and news list.
    excerpt_html = models.TextField(blank=True)
    body = models.TextField(blank=True, help_text="Rich HTML from the story editor.")
    image = models.ImageField(upload_to="news/", blank=True, null=True)
    # Read aloud by a screen reader, and shown if the file 404s. Its own field
    # rather than reusing the headline: "what this picture shows" and "what
    # this story is called" are different sentences, and search engines read
    # the first one as a description of the image.
    image_alt = models.CharField(
        max_length=200, blank=True,
        help_text="What the picture shows, for screen readers and search engines.",
    )
    # Deprecated. Every story now lives at its own auto-generated /news/<slug>/
    # URL, so "read the original elsewhere" had nowhere sensible to point, and
    # where a story came from is recorded in `sources` instead. The column stays
    # so the URLs already saved against old posts are not destroyed.
    link_url = models.URLField(blank=True, help_text="Deprecated, use `sources`.")
    # Optional citations shown under the story: [{"label": "...", "url": "..."}, ...].
    sources = models.JSONField(default=list, blank=True)
    is_published = models.BooleanField(default=True)
    # BACKDATING AND SCHEDULING ARE THE SAME FIELD.
    #
    # It was set to `timezone.now()` at creation and never shown, so every
    # story was published "today" whatever it was about — a piece written up
    # from last weekend's games sat above this weekend's on the list. It is
    # editable now, and the readers' queries filter on it (see
    # `PublishedPostManager`), which makes one field do both jobs: a date in
    # the past is a backdated story that sorts where it belongs, and a date in
    # the future is a scheduled one that appears on its own without anybody
    # having to be at a keyboard.
    #
    # No cron. A scheduled post is invisible because every reader-facing query
    # asks for `published_at <= now`, so the moment arrives on its own; a job
    # that flipped a flag could be late, could double-fire, and would be one
    # more thing to install on two servers.
    published_at = models.DateTimeField(
        default=timezone.now,
        help_text="When this story counts as published. A date in the past "
                  "backdates it; a date in the future holds it back until then.",
    )
    # When this post was emailed to members. Emailing is a deliberate, separate
    # action from publishing — otherwise toggling publish off and on would mail
    # everyone again — and the stamp makes it once-only.
    announced_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="news_posts",
    )
    # Not shown anywhere yet — added for sync_newsposts (client, 15 Oct
    # 2026: a post written on either side reaches the other "immediately").
    # Live and staging each have their own copy of this table; matching is
    # by `slug` (unique here and nowhere shared between the two databases
    # otherwise) and whichever side was edited more recently wins on a
    # conflict. `published_at` can't do that job — it's deliberately
    # editable for backdating and scheduling, so it says nothing about when
    # a row last changed.
    updated_at = models.DateTimeField(auto_now=True)

    objects = models.Manager()
    # Everything a reader is allowed to see, at this moment. Used by every
    # public view and by the sitemap, so "published" means one thing in one
    # place — see `live_only` for why that matters more than it sounds.
    live = LivePostManager()

    class Meta:
        ordering = ["-published_at"]

    def __str__(self):
        return self.title

    def get_absolute_url(self) -> str:
        from django.urls import reverse

        return reverse("news_detail", args=[self.slug])

    # ---- tags -------------------------------------------------------------

    @property
    def tag_list(self) -> list:
        """The codes on this story, cleaned. Never empty.

        Reads through `tags` but falls back to the old single `tag`, because
        rows written before the migration ran — and any written by something
        that still only knows about `tag` — have to keep showing their code.
        """
        chosen = [t for t in (self.tags or []) if t in dict(self.TAG_CHOICES)]
        return chosen or ([self.tag] if self.tag else [])

    @property
    def tag_labels(self) -> list:
        labels = dict(self.TAG_CHOICES)
        return [labels.get(t, t) for t in self.tag_list]

    @property
    def tag_pairs(self) -> list:
        """(code, label) for every tag, the code lower-cased for `data-code`.

        A TAG WEARS ITS CODE'S COLOUR, everywhere a story appears (client, Sep
        2026: "if it's a blog that is NRL it should carry its colour"). The
        colours are the product's own competition tokens — `[data-code="nrl"]`
        and friends in goodtip.css — which key off the lower-case slug, so the
        NRL chip on a story is the same amber as the NRL chip on the ladder.
        """
        labels = dict(self.TAG_CHOICES)
        return [(t.lower(), labels.get(t, t)) for t in self.tag_list]

    @property
    def code_colour(self) -> str:
        """The colour of the competition this story is about — its first
        competition tag (client, 28 Oct 2026: "if it's a blog of the NRL, let
        it have that colour") — or the brand's deep green for general news."""
        colours = [b["colour"] for b in self.tag_badges if b["is_code"]]
        return colours[0] if colours else "#1F3A2C"

    @property
    def tag_badges(self) -> list:
        """Every tag as a badge: its label, its competition's colour and logo
        (client, 2 Nov 2026), or the brand's green for News and Blog."""
        from catalog.models import Series

        labels = dict(self.TAG_CHOICES)
        badges = []
        for tag in self.tag_list:
            slug = self.TAG_SLUGS.get(tag, tag.lower())
            badges.append({
                "label": labels.get(tag, tag),
                "colour": Series.COLOURS.get(slug, "#1F3A2C"),
                "logo": Series.LOGOS.get(slug, ""),
                "is_code": slug in Series.COLOURS,
            })
        return badges

    @property
    def code_fill(self) -> str:
        """The story's colour as a CSS background: its competition's, or those
        of every competition it covers running into one another (client, 31
        Oct 2026: "the blog card match the colour... even if we have 3 or 4")."""
        colours = list(dict.fromkeys(b["colour"] for b in self.tag_badges if b["is_code"])) or ["#1F3A2C"]
        return colours[0] if len(colours) == 1 else f"linear-gradient(115deg, {', '.join(colours)})"

    @property
    def is_scheduled(self) -> bool:
        """Published, but not yet. The editor says so rather than showing a
        green Published dot against something no reader can reach."""
        return self.is_published and self.published_at > timezone.now()

    @property
    def is_live(self) -> bool:
        return self.is_published and self.published_at <= timezone.now()

    #: Match-day photographs the site already ships, split by code. Used when a
    #: story has no picture of its own — see `fallback_scene`.
    _SCENES = {
        "AFL":  ["afl-goal-posts.jpg", "afl-training.jpg", "afl-posts-mcg.jpg",
                 "mcg-match.jpg", "afl-ground.jpg"],
        "NRL":  ["nrl-ground-dusk.jpg", "nrl-player-fence.jpg", "nrl-goal-posts.jpg",
                 "nrl-players-fans.jpg", "nrl-scoreboard.jpg"],
        None:   ["stadium-lights-grass.jpg", "aussie-crowd-flag.jpg",
                 "mcg-stadium.jpg", "stadium-panorama.jpg"],
    }

    @property
    def fallback_scene(self) -> str:
        """A photograph to stand in when the story has none of its own.

        The reader page has always done this — a story with no picture gets the
        site's own match-day shots rather than a flat green panel. The cards on
        the news list did not, so a list of pictureless stories read as a page
        that had failed to load rather than as a list of stories.

        PICKED BY CODE, so an NRL piece does not get a photograph of the MCG:
        AFL and AFLW draw from the AFL set, NRL and NRLW from the league set,
        and anything filed under News alone gets a neutral stadium.

        STABLE PER STORY, because it keys off the primary key rather than
        random. A card that showed a different photograph on every page load
        would read as broken in a different way — and the same story has to
        look the same on the list, on the dashboard and in the "more from
        GoodTip" row at the foot of another story.
        """
        code = (self.tag_list or [None])[0]
        if code in ("AFL", "AFLW"):
            pool = self._SCENES["AFL"]
        elif code in ("NRL", "NRLW"):
            pool = self._SCENES["NRL"]
        else:
            pool = self._SCENES[None]
        return f"img/scenes/{pool[(self.pk or 0) % len(pool)]}"

    # ---- the pictures a card turns through ---------------------------------

    #: Pulled out of `body` rather than stored alongside it. A story's pictures
    #: are already in the story — the featured image, and whatever the editor
    #: put into the prose or into a slideshow (see gt-slides.js) — and a second
    #: list of "card images" maintained by hand is a list that goes stale the
    #: first time somebody swaps a picture in the body and not in the list.
    _MEDIA_RE = re.compile(
        r"""<(img|video)\b[^>]*?\bsrc\s*=\s*["']([^"']+)["'][^>]*>""",
        re.IGNORECASE | re.DOTALL,
    )
    _ALT_RE = re.compile(r"""\balt\s*=\s*["']([^"']*)["']""", re.IGNORECASE)

    #: How many frames a card will turn through. A card that has been turning
    #: for half a minute before it repeats has stopped being a card and become
    #: a screensaver.
    CARD_SLIDE_MAX = 6

    @property
    def featured_media(self) -> list:
        """The pictures and clips at the top of the story, in order.

        `[{"kind", "url", "alt"}, ...]` — the same shape as `card_media`, so
        anything that renders one can render the other. Up to three of each
        kind; see NewsMedia.

        Falls back to the single `image` for a story written before the set
        existed, which is every story on the site today: it has a featured
        picture, and it must not lose it because it has no NewsMedia rows.
        """
        rows = []
        if self.pk:
            rows = [
                {"kind": m.kind, "url": m.url, "alt": m.alt}
                for m in self.media.all() if m.url
            ]
        if rows:
            return rows
        if self.image:
            try:
                return [{"kind": "image", "url": self.image.url, "alt": self.image_alt or ""}]
            except ValueError:
                pass
        return []

    @property
    def card_media(self) -> list:
        """The story's own pictures and clips, featured image first.

        `[{"kind": "image"|"video", "url": ..., "alt": ...}, ...]`, de-duplicated
        by URL and capped at `CARD_SLIDE_MAX`. Empty when the story carries no
        pictures of its own — `card_slides` is what a template should render,
        because it covers that case too.
        """
        out, seen = [], set()

        def add(kind, url, alt=""):
            if not url or url in seen or len(out) >= self.CARD_SLIDE_MAX:
                return
            seen.add(url)
            out.append({"kind": kind, "url": url, "alt": alt})

        # The featured set first — it is what the author chose to lead with —
        # and then anything else they put in the body.
        for item in self.featured_media:
            add(item["kind"], item["url"], item["alt"])

        for match in self._MEDIA_RE.finditer(self.body or ""):
            tag, url = match.group(1), match.group(2)
            alt = self._ALT_RE.search(match.group(0))
            add("video" if tag.lower() == "video" else "image",
                url, alt.group(1) if alt else "")
        return out

    @property
    def fallback_scenes(self) -> list:
        """The whole match-day pool for this story's code, not just one of it.

        `fallback_scene` picks one and is what a single-picture slot wants. A
        card that turns wants the set — a story with no picture of its own
        still turns through the site's own photographs of the right sport
        rather than sitting on one still while every card beside it moves.

        Rotated to start at `fallback_scene`, so the first frame a card shows
        is the same photograph the story wears everywhere else it appears.
        """
        code = (self.tag_list or [None])[0]
        if code in ("AFL", "AFLW"):
            pool = self._SCENES["AFL"]
        elif code in ("NRL", "NRLW"):
            pool = self._SCENES["NRL"]
        else:
            pool = self._SCENES[None]
        start = (self.pk or 0) % len(pool)
        ordered = pool[start:] + pool[:start]
        return [f"img/scenes/{name}" for name in ordered[: self.CARD_SLIDE_MAX]]

    @property
    def card_slides(self) -> list:
        """What a card actually turns through — never empty.

        The story's own media where it has any, and its code's match-day
        photographs where it has none.

        A single real picture is NOT padded out with stock ones to make the
        card move, and a stand-in photograph is never given the story's alt
        text: a card that turns through pictures the story does not contain is
        telling the reader something untrue about it. `kind` is "scene" for
        the stand-ins so a template can tell the two apart.
        """
        media = self.card_media
        if media:
            return media
        return [{"kind": "scene", "url": path, "alt": ""} for path in self.fallback_scenes]

    @property
    def card_turns(self) -> bool:
        """Whether this card has more than one frame to turn through."""
        return len(self.card_slides) > 1

    def save(self, *args, **kwargs):
        # The slug is generated from the headline only when there isn't one —
        # it is editable after that, but it does not MOVE on its own. A slug
        # that followed every tweak of a headline would break every link
        # already shared, silently, at the moment somebody fixed a typo.
        if not self.slug:
            self.slug = self._make_unique_slug()
        # Keep the retired single-tag column pointing at the primary tag, so
        # anything still reading `tag` or `get_tag_display` reads something
        # true. See the field comment.
        primary = self.tag_list
        if primary:
            self.tag = primary[0]
        super().save(*args, **kwargs)

    def _make_unique_slug(self):
        base = slugify(self.title)[:200] or "post"
        slug = base
        suffix = 2
        while NewsPost.objects.filter(slug=slug).exclude(pk=self.pk).exists():
            slug = f"{base}-{suffix}"
            suffix += 1
        return slug


class NewsPostTombstone(models.Model):
    """A post deleted on THIS database, so sync_newsposts knows not to bring
    it back from the other side next run.

    Live and staging each keep their own copy of every post (sync_newsposts,
    client 15 Oct 2026) and the merge only ever fills in a slug that's
    MISSING on one side — which "a slug that never reached this side yet"
    and "a slug that was here and got deleted" both look like, from a bare
    row count. Deleting a post writes one of these (see the post_delete
    signal below) so the sync can tell the two apart: a tombstone means stay
    deleted, here, nowhere else — deleting from live never touches staging's
    copy, and deleting from staging (Ian-only, see AdminAccess.can_delete_real)
    never touches live's.
    """

    slug = models.SlugField(max_length=220)
    deleted_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [models.Index(fields=["slug"])]


def _tombstone_deleted_post(sender, instance, **kwargs):
    NewsPostTombstone.objects.create(slug=instance.slug)


models.signals.post_delete.connect(
    _tombstone_deleted_post, sender=NewsPost, dispatch_uid="newspost_tombstone",
)


class NewsMedia(models.Model):
    """The pictures and clips at the top of a story — up to three of each.

    WHY A TABLE AND NOT MORE COLUMNS
    --------------------------------
    The client, Sep 2026: "the place where we have featured image, can it take
    3 images and 3 videos as well, that will also be changing." Six nullable
    columns would encode the cap in the schema, so raising it to four means a
    migration; and "which of image_2 / image_3 is missing" is a question no
    query should have to answer. Rows, ordered, counted at the point of entry.

    `NewsPost.image` IS NOT RETIRED. It stays the story's primary picture and
    is kept pointing at the first image in this set (see NewsPost.save), the
    same arrangement `tag` has with `tags`. Everything that needs ONE image —
    the Open Graph card, the SEO defaults, the share preview, the sitemap —
    goes on reading it and needed no change; a share card cannot rotate, so
    "the featured image" still has to mean one file.

    THE FILE IS ALREADY ON DISK by the time a row is written. The editor
    uploads through the same endpoint the body and the slideshows use, which
    is where every size, type and length limit lives, and posts back the paths
    it was given. One place enforces the rules rather than three.
    """

    IMAGE = "image"
    VIDEO = "video"
    KIND_CHOICES = [(IMAGE, "Picture"), (VIDEO, "Video")]

    #: Three of each. Not three in total: a story with three photographs and a
    #: clip is a normal thing to publish, and the two kinds do different jobs.
    MAX_PER_KIND = 3

    post = models.ForeignKey(
        "NewsPost", on_delete=models.CASCADE, related_name="media",
    )
    kind = models.CharField(max_length=5, choices=KIND_CHOICES, default=IMAGE)
    file = models.FileField(upload_to="news/featured/")
    alt = models.CharField(
        max_length=200, blank=True,
        help_text="What this one shows, for screen readers and search engines.",
    )
    #: Explicit, because the order is the order they are shown in and a reader
    #: reorders them by dragging. `pk` would be the order they were uploaded.
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "pk"]
        verbose_name = "story picture or clip"
        verbose_name_plural = "story pictures and clips"

    def __str__(self):
        return f"{self.get_kind_display()} for {self.post_id}"

    @property
    def url(self) -> str:
        try:
            return self.file.url
        except ValueError:
            return ""


class Enquiry(models.Model):
    """A message from the public contact form.

    Before this the form was a mockup — `onsubmit="return false"`, no action,
    no field names, no CSRF — so every enquiry anyone ever typed into it was
    discarded on submit. Nothing reached an inbox and nothing was stored.

    Enquiries are kept here rather than only emailed because an email thread is
    not a record: it lives in one person's mailbox, it cannot be counted, and
    "did anyone answer this?" has no answer. The reply is stored alongside the
    question so the whole exchange is on one page.
    """

    STATUS_NEW = "new"
    STATUS_REPLIED = "replied"
    STATUS_CLOSED = "closed"
    STATUS_CHOICES = [
        (STATUS_NEW, "New"),
        (STATUS_REPLIED, "Replied"),
        (STATUS_CLOSED, "Closed"),
    ]

    # Mirrors the options in the public form's dropdown. Free text rather than
    # choices: the form is marketing copy and its wording will change, and an
    # old enquiry should keep the words the person actually picked.
    name = models.CharField(max_length=120)
    email = models.EmailField()
    organisation = models.CharField(max_length=160, blank=True)
    interest = models.CharField(max_length=120, blank=True)
    message = models.TextField()

    created_at = models.DateTimeField(default=timezone.now)
    # Where they were when they wrote it — the contact form is on five pages and
    # "pricing" versus "how it works" changes what they are likely asking.
    source_page = models.CharField(max_length=200, blank=True)

    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_NEW)
    reply_body = models.TextField(blank=True)
    replied_at = models.DateTimeField(null=True, blank=True)
    replied_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="enquiry_replies",
    )

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "enquiries"

    def __str__(self):
        return f"{self.name} <{self.email}>"

    @property
    def is_answered(self) -> bool:
        return self.status == self.STATUS_REPLIED


class PageEdit(models.Model):
    """One block of wording on one page, rewritten by an admin.

    HOW A BLOCK IS IDENTIFIED
    -------------------------
    Not by position. An edit keyed on "the fourth paragraph" moves onto a
    different paragraph the moment a developer adds one above it, and silently
    rewrites the wrong sentence — which is worse than losing the edit.

    So the key is built from the wording the edit replaced: the tag name plus a
    hash of that element's original inner HTML (see `pagetext.block_key`). An
    edit therefore survives the page being reordered, sections being added
    around it, and the element moving anywhere on the page. What it does not
    survive is somebody changing that original wording in the template — and
    that is the point, because at that moment nobody can honestly say whether
    the admin's rewrite still means what they wanted it to. The edit stops
    applying, the original shows, and the manage page marks it stale rather
    than pretending.

    `original_html` is kept alongside for exactly that: so the manage page can
    show what was replaced, and so a stale edit can still be read back.
    """

    KIND_TEXT = "text"
    KIND_IMAGE = "image"
    KIND_CHOICES = [(KIND_TEXT, "Wording"), (KIND_IMAGE, "Image")]

    # A key from admin_panel.pages.PAGES. Not an FK — the registry is code, not
    # rows, and an edit for a page that has since been retired should sit
    # harmlessly in the table rather than block a deploy.
    page = models.CharField(max_length=40)
    block_key = models.CharField(max_length=64)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default=KIND_TEXT)

    # What the admin wants shown. For KIND_TEXT this is the element's new inner
    # HTML; for KIND_IMAGE it is empty and `image` carries the replacement.
    html = models.TextField(blank=True)
    image = models.ImageField(upload_to="page_edits/", blank=True, null=True)
    # Alt text for a KIND_IMAGE replacement. Swapping a photograph used to keep
    # the original's alt attribute, so every replaced picture on the site was
    # described as whatever the picture before it showed — worse than an empty
    # alt, because it reads as correct. Blank leaves the original's alt alone.
    image_alt = models.CharField(
        max_length=200, blank=True,
        help_text="What the new picture shows, for screen readers and search engines.",
    )

    # What was there before, so the manage page can show the change and so a
    # stale edit is still readable.
    original_html = models.TextField(blank=True)

    # Stamped every time the rewriter actually uses this edit. Null means it
    # has never matched since it was saved — the wording it was made against
    # is gone, and the page is showing the original.
    last_applied_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="page_edits",
    )

    class Meta:
        ordering = ["page", "block_key"]
        constraints = [
            models.UniqueConstraint(
                fields=["page", "block_key"], name="uniq_page_edit_block",
            ),
        ]
        indexes = [models.Index(fields=["page"])]

    def __str__(self):
        return f"{self.page}:{self.block_key}"

    @property
    def is_live(self) -> bool:
        """Whether this edit is currently showing on the page.

        False means the template's own wording has changed since the edit was
        made, so the key no longer matches anything and readers are seeing the
        original. See the class docstring for why that is the safe answer.
        """
        return self.last_applied_at is not None

    @property
    def replacement(self) -> str:
        if self.kind == self.KIND_IMAGE:
            return self.image.url if self.image else ""
        return self.html


class PageSeo(SeoFieldsMixin, models.Model):
    """The SEO settings for one page of the site.

    ONE ROW PER PAGE, CREATED ON DEMAND.
    ------------------------------------
    Keyed on a key from `admin_panel.pages` — the same registry the wording
    editor uses, and for the same reason: the pages are code, not rows, so a
    page that is retired leaves its settings sitting harmlessly in the table
    instead of holding up a deploy. A page with no row here is a page with no
    overrides, which is the normal state and costs nothing.

    WHY THE PATH IS HERE
    --------------------
    `path_override` is the "editable URL slug, not permanently locked to the
    page title" of the brief. A marketing page's address is a route in
    `goodtip/urls.py`, so it cannot be a slug field the way a story's is
    without something that knows about these rows — which is what
    `admin_panel.seo.serve_override` is, called from the 404 fallback rather
    than mounted as a URL pattern (see its docstring for why that distinction
    matters more than it looks). Setting one serves the page at the new address
    AND sends the old one there permanently, so nothing that was already linked
    or indexed is dropped on the floor.
    """

    page = models.CharField(max_length=40, unique=True)

    path_override = models.CharField(
        max_length=200, blank=True,
        help_text="Serve this page at a different address, e.g. /why-goodtip/. "
                  "The old address redirects here, so nothing already shared "
                  "breaks. Leave blank to keep the built-in one.",
    )

    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="page_seo_edits",
    )

    class Meta:
        ordering = ["page"]
        verbose_name = "page SEO"
        verbose_name_plural = "page SEO"

    def __str__(self):
        return f"SEO: {self.page}"

    @property
    def is_customised(self) -> bool:
        """Whether this row is saying anything at all.

        The editor saves a row for a page as soon as it is opened and saved,
        even with every box left empty, so "has a row" is not the same as "has
        settings". The index needs the second one.
        """
        return any([
            self.meta_title, self.meta_description, self.og_title,
            self.og_description, self.og_image, self.canonical_url,
            self.path_override,
        ]) or not self.robots_index or not self.robots_follow


class Redirect(models.Model):
    """An old address, and where it goes now.

    WHY NOT django.contrib.redirects
    --------------------------------
    That app is keyed on `django.contrib.sites`, which this project does not
    install and should not: a SITE_ID is a per-environment constant, and the
    one thing the two environments here must never share is a setting that
    silently makes staging behave as production. It also has no way to answer
    "is this redirect actually being used", which is the question that decides
    whether one can ever be deleted.

    ON A 404, NOT BEFORE IT
    -----------------------
    Matched in `process_response` when the response is a 404, not on the way
    in. A redirect table consulted on every request is a database read on every
    request, including every one of the thousands that resolve perfectly well;
    consulted only when routing has already failed, it costs nothing until it
    is needed. It also means a redirect can never shadow a real page — put one
    in for an address that later becomes a live route, and the live route wins,
    which is the safe direction.
    """

    old_path = models.CharField(
        max_length=200, unique=True, db_index=True,
        help_text="The address that no longer exists, e.g. /old-pricing/. "
                  "Start it with a slash; leave the domain off.",
    )
    new_path = models.CharField(
        max_length=400,
        help_text="Where it should go instead. A path like /pricing/, or a "
                  "full https:// address for somewhere off the site.",
    )
    # 301 tells search engines to move the ranking and stop asking; 302 says
    # this is temporary. The difference is unrecoverable in practice — a 301 is
    # cached hard by browsers — so it is a deliberate choice rather than a
    # default nobody sees.
    is_permanent = models.BooleanField(
        default=True,
        help_text="Permanent (301) moves the search ranking to the new address. "
                  "Uncheck for a temporary (302) move.",
    )
    note = models.CharField(
        max_length=200, blank=True,
        help_text="Why this exists, for whoever finds it in a year.",
    )

    # So a redirect can be retired on evidence rather than on a guess.
    hits = models.PositiveIntegerField(default=0)
    last_hit_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="redirects",
    )

    class Meta:
        ordering = ["old_path"]

    def __str__(self):
        return f"{self.old_path} → {self.new_path}"

    @property
    def status_code(self) -> int:
        return 301 if self.is_permanent else 302

    @staticmethod
    def normalise(path: str) -> str:
        """A path as it will be compared: leading slash, no query, no host.

        Typed by hand into a form, so "pricing", "/pricing", "/pricing/" and a
        pasted "https://goodtip.com.au/pricing/" all mean the same thing and
        all get typed. Normalising on the way in means the lookup on the way
        out is a single exact match rather than four.
        """
        path = (path or "").strip()
        if not path:
            return ""
        for prefix in ("https://", "http://"):
            if path.lower().startswith(prefix):
                rest = path[len(prefix):]
                path = "/" + rest.partition("/")[2]
                break
        path = path.split("?", 1)[0].split("#", 1)[0]
        if not path.startswith("/"):
            path = "/" + path
        return path


class Audience(models.Model):
    """Who a landing page is for: Workplaces, Schools, Sports clubs, Families,
    Community groups (Ian's brief, 8 Dec 2026). Editable in HQ so more can be
    added later — pubs, podcast comps — without a deploy. Each has its own
    colour: the tag in a page's hero, its item in the "Footy tipping for" bar,
    and its hub at /footy-tipping/<slug>/ listing every page made for it."""

    name = models.CharField(max_length=60)
    slug = models.SlugField(max_length=60, unique=True)
    colour = models.CharField(max_length=7, default="#6B34B8")
    ink = models.CharField(
        max_length=7, default="#FFFFFF",
        help_text="Text colour on the tag. White on dark colours, deep green on lime or pink.")
    intro = models.TextField(blank=True, help_text="A line or two at the top of the audience's hub page.")
    sort_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return f"/footy-tipping/{self.slug}/"


class LandingPage(SeoFieldsMixin, models.Model):
    """A keyword page built from a template, served at the site root:
    /footy-tipping-app/, /workplace-footy-tipping/ (Ian's brief, 8 Dec 2026).

    Four templates — keyword landing page, evergreen guide, comparison, and
    the long-form ultimate guide — share one look. The words live in
    `content`, an ordered list of sections described in
    `admin_panel.landing`; the layout is the stylesheet's, never the editor's,
    so a page built in five minutes still holds together on a phone.

    `slug` changes leave a redirect behind: an address that is the target of a
    running ad must not start 404ing because somebody tidied the wording.
    """

    PREFIX = "/"
    KIND_LANDING, KIND_GUIDE, KIND_COMPARISON, KIND_ULTIMATE = "landing", "guide", "comparison", "ultimate"
    GLOW_CHOICES = [("lime", "Lime (most pages)"), ("pink", "Pink (AFLW and NRLW pages)")]

    name = models.CharField(
        max_length=160,
        help_text="What admins call this page, and the last step of its breadcrumb.",
    )
    slug = models.SlugField(max_length=120, unique=True)
    template = models.CharField(max_length=20, default=KIND_LANDING)
    audience = models.ForeignKey(Audience, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="pages")
    primary_keyword = models.CharField(
        max_length=120, blank=True,
        help_text="Internal only. The search this page is built to rank for; the checks use it.")
    glow = models.CharField(max_length=10, choices=GLOW_CHOICES, default="lime")
    is_app_page = models.BooleanField(
        default=False, help_text="About the app itself: adds SoftwareApplication data for Google.")
    show_in_footer = models.BooleanField(
        default=False, help_text="Listed under Footy tipping in the site footer.")
    redirect_from = models.CharField(
        max_length=300, blank=True,
        help_text="An old address (say a News draft) that should send people here once this page is live.")
    related_pages = models.ManyToManyField("self", blank=True, symmetrical=False, related_name="+")
    related_stories = models.ManyToManyField("NewsPost", blank=True, related_name="+")
    content = models.JSONField(default=list, blank=True)
    is_published = models.BooleanField(default=False)
    published_at = models.DateTimeField(null=True, blank=True)
    views = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return f"{self.PREFIX}{self.slug}/"

    @property
    def source_tag(self) -> str:
        """What the waiting-list row records as where a sign-up came from."""
        return f"landing:{self.slug}"[:200]

    def _hero(self) -> dict:
        for s in self.content or []:
            if s.get("type") == "hero":
                return s
        return {}

    @property
    def headline(self) -> str:
        """The H1 as one line of text: the white part and the lime part."""
        h = self._hero()
        text = " ".join(x for x in (h.get("headline", ""), h.get("headline_accent", "")) if x).strip()
        return text or self.name

    @property
    def summary(self) -> str:
        return self._hero().get("sub", "")

    @property
    def card_label(self) -> str:
        """The small line over this page on a related-pages card."""
        if self.audience_id:
            return f"For {self.audience.name}"
        return {"guide": "Guide", "comparison": "Compare", "ultimate": "The ultimate guide"}.get(
            self.template, "Footy tipping")

    @classmethod
    def unique_slug(cls, text: str, *, exclude_pk=None) -> str:
        base = slugify(text)[:100] or "page"
        slug, n = base, 2
        qs = cls.objects.all()
        if exclude_pk:
            qs = qs.exclude(pk=exclude_pk)
        while qs.filter(slug=slug).exists() or slug_taken_by_site(slug):
            slug = f"{base}-{n}"
            n += 1
        return slug


def slug_taken_by_site(slug: str) -> bool:
    """Whether /<slug>/ already belongs to some other page of the site.

    Landing pages live at the root, beside /pricing/ and /news/, so a page
    called "pricing" would otherwise be unreachable (the real route wins) —
    or worse, look published in HQ while visitors see something else."""
    from django.urls import Resolver404, resolve

    try:
        match = resolve(f"/{slug}/")
    except Resolver404:
        return False
    return match.url_name != "landing_page"


class LandingLead(models.Model):
    """An email left on a landing page in exchange for its PDF (the ultimate
    guide's "Get the whole guide as a PDF"). Kept apart from the waiting list:
    asking for a download is not asking to be told when GoodTip opens."""

    page = models.ForeignKey(LandingPage, null=True, on_delete=models.SET_NULL, related_name="leads")
    email = models.EmailField()
    utm = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.email


def _forget_live_landing_pages(**kwargs):
    """The gate and the footer cache which landing pages are live; a save or
    a delete makes them look again, so publishing takes effect at once."""
    from django.core.cache import cache

    cache.delete_many(["landing:live-slugs", "landing:footer-links"])


models.signals.post_save.connect(_forget_live_landing_pages, sender=LandingPage,
                                 dispatch_uid="landing-live-save")
models.signals.post_delete.connect(_forget_live_landing_pages, sender=LandingPage,
                                   dispatch_uid="landing-live-delete")


# ---------------------------------------------------------------------------
# Search performance, from Google Search Console (Ian, 17 Dec 2026: track the
# digital footprint, the keywords, the indexing). Filled by the
# sync_search_console job; read by HQ > Search (admin_panel.search_views).
# ---------------------------------------------------------------------------

class SearchDay(models.Model):
    """One search term, on one page, on one day, as Google reports it.

    Google's own numbers, kept as it gives them. Search Console keeps sixteen
    months; this keeps whatever has been fetched, so the trend survives past
    that and survives Google changing what it shows."""
    date = models.DateField(db_index=True)
    query = models.CharField(max_length=500, db_index=True)
    page = models.CharField(max_length=500, db_index=True)
    clicks = models.PositiveIntegerField(default=0)
    impressions = models.PositiveIntegerField(default=0)
    # Average position that day, 1 = top. Weighted by impressions when summed.
    position = models.FloatField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["date", "query", "page"], name="searchday_unique")]
        ordering = ["-date"]

    def __str__(self):
        return f"{self.date} {self.query[:40]} {self.page[:40]}"


class SearchPageStatus(models.Model):
    """Google's answer, for one of our addresses, to "is this indexed?" (the
    URL Inspection API). One row per address, overwritten each check."""
    url = models.CharField(max_length=500, unique=True)
    verdict = models.CharField(max_length=40, blank=True, help_text="PASS, NEUTRAL, FAIL…")
    coverage = models.CharField(max_length=200, blank=True, help_text="Google's own words, e.g. 'Submitted and indexed'.")
    indexing_state = models.CharField(max_length=60, blank=True)
    robots_state = models.CharField(max_length=60, blank=True)
    page_fetch_state = models.CharField(max_length=60, blank=True)
    google_canonical = models.CharField(max_length=500, blank=True)
    user_canonical = models.CharField(max_length=500, blank=True)
    last_crawl = models.DateTimeField(null=True, blank=True)
    checked_at = models.DateTimeField(default=timezone.now)
    error = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["url"]

    @property
    def is_indexed(self) -> bool:
        return self.verdict == "PASS"

    @property
    def canonical_mismatch(self) -> bool:
        return bool(self.google_canonical and self.user_canonical and self.google_canonical != self.user_canonical)


class WatchedKeyword(models.Model):
    """A search term the team wants to see the position of over time, whether
    or not Google has started showing the site for it yet."""
    phrase = models.CharField(max_length=200, unique=True)
    note = models.CharField(max_length=200, blank=True)
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["phrase"]

    def save(self, *args, **kwargs):
        self.phrase = " ".join((self.phrase or "").lower().split())
        super().save(*args, **kwargs)

    def __str__(self):
        return self.phrase


class SearchSyncRun(models.Model):
    """One run of sync_search_console: when, whether it worked, what it got."""
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)
    ok = models.BooleanField(default=False)
    rows = models.PositiveIntegerField(default=0)
    pages_checked = models.PositiveIntegerField(default=0)
    message = models.TextField(blank=True)

    class Meta:
        ordering = ["-started_at"]


# ---------------------------------------------------------------------------
# Guides (Ian, 18 Dec 2026): a downloadable PDF at an address that never
# changes, and the sign-up form that sends it.
# ---------------------------------------------------------------------------

class Guide(models.Model):
    """A printable guide, such as the NRL signings field guide.

    The PDF is served at /guides/<slug>/, always the same address, so the file
    can be swapped in HQ as things change without breaking the link in the
    ActiveCampaign email. That address is kept out of Google (X-Robots-Tag:
    noindex) and out of the sitemap.

    The form is reusable: each guide carries its own ActiveCampaign tag, and
    the tag is what starts the email with the download link. It appears where
    a story says [[guide:<slug>]], in place of a .gt-callout box whose link is
    tagged utm_campaign=<tag>, and on the coming-soon page when on_coming_soon.
    """

    slug = models.SlugField(max_length=80, unique=True,
                            help_text="The address: goodtip.com.au/guides/<slug>/")
    title = models.CharField(max_length=160)
    file = models.FileField(upload_to="guides/", blank=True)
    file_name = models.CharField(max_length=200, blank=True,
                                 help_text="The name the download is saved under.")
    file_updated_at = models.DateTimeField(null=True, blank=True)
    ac_tag = models.CharField("ActiveCampaign tag", max_length=120)
    heading = models.CharField(max_length=160, blank=True)
    blurb = models.TextField(blank=True)
    button_label = models.CharField(max_length=60, default="Send me the guide")
    thanks = models.CharField(max_length=300, blank=True)
    form_on = models.BooleanField("Form showing", default=True)
    on_coming_soon = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title

    @property
    def thanks_message(self):
        return self.thanks or f"Thanks! Your {self.title} is on its way to your inbox."


class GuideSignup(models.Model):
    """One sign-up from a guide form. Kept here first, then sent to
    ActiveCampaign; a send that fails is tried again by sync_guide_signups,
    so nobody is lost to a slow API or a key not yet set."""

    COMP_CHOICES = [("", "No answer"), ("yes", "Yes"), ("no", "No")]

    guide = models.ForeignKey(Guide, on_delete=models.CASCADE, related_name="signups")
    email = models.EmailField()
    first_name = models.CharField(max_length=80, blank=True)
    runs_comp = models.CharField(max_length=3, choices=COMP_CHOICES, blank=True)
    consent_text = models.CharField(max_length=200)
    source = models.CharField(max_length=200, blank=True)
    utm = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    ac_contact_id = models.CharField(max_length=40, blank=True)
    synced_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_try_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["synced_at", "next_try_at"])]

    def __str__(self):
        return self.email
