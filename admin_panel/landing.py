"""Landing pages: the templates an admin starts from, and how a page's
content is read off the editor and drawn.

WHY TEMPLATES OF SECTIONS AND NOT A FREE CANVAS
-----------------------------------------------
Asked for as "a way to create new landing pages with some templates to use —
content-rich landing pages for SEO and AdWords" (Ian, 8 Dec 2026). A page
builder that lets anyone put anything anywhere produces pages that look like
somebody else made them, and the first casualty is the phone layout. So a
page is an ordered list of SECTIONS from a fixed set — hero, numbers, cards,
steps, a long read, picture-and-words, a quote, questions, a closing call —
each drawn by the site's own stylesheet. A template is a starting list of
those sections with sample words already in them; every section can be
switched off, and every word replaced.

Content is stored as JSON on the page (`LandingPage.content`), one dict per
section: {"type": ..., "on": bool, fields..., "items": [{"title", "text"}]}.
Lists always use title/text so one editor row serves cards, steps, numbers and
questions alike; SECTION_TYPES says what each of the two means for each type.
"""
import copy
import re

from django.utils.html import escape
from django.utils.safestring import mark_safe

# Sentinel CTA address: opens the waiting-list sign-up over the landing page
# itself, so an ad click converts without leaving the page it landed on.
JOIN = "#join"

# ---------------------------------------------------------------------------
# Section types: what each one holds, and what the editor calls its fields.
# ---------------------------------------------------------------------------
SECTION_TYPES = {
    "hero": {
        "label": "Top of the page",
        "fields": ["eyebrow", "headline", "sub", "cta_label", "cta_url", "image", "image_alt"],
        "items": 0,
    },
    "stats": {
        "label": "Numbers strip",
        "fields": [],
        "items": 4, "item_title": "Big figure", "item_text": "What it means",
    },
    "cards": {
        "label": "Benefit cards",
        "fields": ["heading", "intro"],
        "items": 6, "item_title": "Card heading", "item_text": "Card text",
    },
    "steps": {
        "label": "How it works",
        "fields": ["heading", "intro"],
        "items": 5, "item_title": "Step", "item_text": "What happens",
    },
    "story": {
        "label": "Long read (best for Google)",
        "fields": ["heading", "body"],
        "items": 0,
    },
    "split": {
        "label": "Picture and words",
        "fields": ["heading", "body", "image", "image_alt", "flip"],
        "items": 0,
    },
    "quote": {
        "label": "Quote",
        "fields": ["text", "name", "role"],
        "items": 0,
    },
    "faq": {
        "label": "Questions and answers",
        "fields": ["heading"],
        "items": 8, "item_title": "Question", "item_text": "Answer",
    },
    "cta": {
        "label": "Closing call to action",
        "fields": ["heading", "text", "cta_label", "cta_url"],
        "items": 0,
    },
}

FIELD_LABELS = {
    "eyebrow": "Small line above the headline",
    "headline": "Headline (the page's H1)",
    "sub": "Line under the headline",
    "cta_label": "Button words",
    "cta_url": "Button goes to",
    "image": "Picture",
    "image_alt": "Picture description (for Google and screen readers)",
    "heading": "Heading",
    "intro": "Short intro",
    "body": "Text",
    "flip": "Picture on the right",
    "text": "Words",
    "name": "Who said it",
    "role": "Their role or organisation",
}
LONG_FIELDS = {"sub", "intro", "body", "text"}
MAX_FIELD = 6000


def _items(*pairs):
    return [{"title": t, "text": x} for t, x in pairs]


# ---------------------------------------------------------------------------
# The templates. Sample words are honest about GoodTip — nothing here claims a
# figure the product cannot back up — so a page published unedited is still
# true, merely generic.
# ---------------------------------------------------------------------------
_HOW = _items(
    ("Start a comp", "Create your organisation's tipping competition in a few minutes. AFL, NRL and more."),
    ("Pick a charity", "Your organisation chooses the cause its season supports."),
    ("Tip every round", "Members tip on their phone or laptop. Tipping is free."),
    ("Do some good", "GoodTip gives a share of the platform fee to your charity."),
)

_FAQ = _items(
    ("Does it cost anything to tip?", "No. Tipping is free for every member. Your organisation pays one platform fee."),
    ("Which sports can we tip?", "AFL and NRL, with more competitions available for organisations that want them."),
    ("Who chooses the charity?", "Your organisation does. GoodTip gives a share of the platform fee to the charity you pick."),
    ("Can we run more than one group?", "Yes. Teams, offices or year levels can each run their own group under one organisation."),
)

TEMPLATES = {
    "campaign": {
        "label": "Ad campaign",
        "blurb": "Built for Google Ads and social ads. One message, one button, no menu to wander off into.",
        "best_for": "Paid traffic: a single offer that should turn a click into a sign-up.",
        "minimal_nav": True,
        "sections": [
            {"type": "hero", "eyebrow": "Footy tipping, for good",
             "headline": "Run your footy tipping comp, and raise money while you do it.",
             "sub": "Free for members to tip. Your organisation picks the charity.",
             "cta_label": "Join the waiting list", "cta_url": JOIN},
            {"type": "cards", "heading": "Why organisations switch",
             "intro": "", "items": _items(
                ("Free to tip", "Nobody pays to take part. Just pick your winners each round."),
                ("Your charity, your choice", "Your organisation picks the cause the season supports."),
                ("Set up in minutes", "Invite your people with a link. Fixtures and results load themselves."),
             )},
            {"type": "steps", "heading": "How it works", "intro": "", "items": _HOW[:3]},
            {"type": "quote", "text": "", "name": "", "role": "", "on": False},
            {"type": "faq", "heading": "Questions", "items": _FAQ[:3]},
            {"type": "cta", "heading": "Get in before the season starts.",
             "text": "Join the waiting list and we will email you the day GoodTip opens.",
             "cta_label": "Lock in my spot", "cta_url": JOIN},
        ],
    },
    "audience": {
        "label": "Audience page",
        "blurb": "Speaks to one kind of organisation: workplaces, schools, clubs or charities.",
        "best_for": "Pages like “footy tipping for workplaces” that rank for one audience and convert it.",
        "minimal_nav": False,
        "sections": [
            {"type": "hero", "eyebrow": "For workplaces",
             "headline": "Footy tipping for workplaces that want it to mean something.",
             "sub": "The office comp everyone already loves, now raising money for a cause your team chooses.",
             "cta_label": "Join the waiting list", "cta_url": JOIN},
            {"type": "stats", "items": _items(
                ("Free", "for members to tip"), ("AFL & NRL", "and more competitions"),
                ("1", "platform fee for the organisation"), ("You", "choose the charity"),
            )},
            {"type": "cards", "heading": "Made for the way your organisation runs a comp",
             "intro": "", "items": _items(
                ("Groups for every team", "Each office, department or squad gets its own ladder."),
                ("No spreadsheets", "Fixtures, results and the ladder update on their own."),
                ("Reminders that work", "Members get a nudge before each round locks."),
                ("A cause to rally behind", "The season supports the charity your people pick."),
             )},
            {"type": "steps", "heading": "Up and running in an afternoon", "intro": "", "items": _HOW},
            {"type": "split", "heading": "Bring the whole organisation in",
             "body": "Share one invitation link and people join from their phone. Admins see who has tipped, who has not, and can send a reminder in one press.",
             "image_alt": "", "flip": False},
            {"type": "quote", "text": "", "name": "", "role": "", "on": False},
            {"type": "faq", "heading": "Questions organisations ask", "items": _FAQ},
            {"type": "cta", "heading": "Ready for this season?",
             "text": "Join the waiting list and be first in when GoodTip opens.",
             "cta_label": "Join the waiting list", "cta_url": JOIN},
        ],
    },
    "guide": {
        "label": "SEO guide",
        "blurb": "A long, useful article that answers what people search for, with questions Google can show.",
        "best_for": "Organic search: “how to run a footy tipping comp”, “footy tipping fundraiser ideas”.",
        "minimal_nav": False,
        "sections": [
            {"type": "hero", "eyebrow": "Guide",
             "headline": "How to run a footy tipping competition at work",
             "sub": "Everything you need to set up, run and finish a season, from the first invite to the last round.",
             "cta_label": "Start with GoodTip", "cta_url": JOIN},
            {"type": "story", "heading": "Why run a tipping comp?",
             "body": "A tipping competition gives people a reason to talk every week of the season. "
                     "It works across teams, offices and locations, and it costs nothing to take part.\n\n"
                     "## What you need\n"
                     "- A list of people who want to play\n"
                     "- A way to collect tips before each round locks\n"
                     "- A ladder everyone can see\n\n"
                     "## Making it count\n"
                     "With GoodTip the season also supports a charity your organisation chooses, so the comp does some good while it runs."},
            {"type": "steps", "heading": "Step by step", "intro": "", "items": _HOW},
            {"type": "faq", "heading": "Frequently asked questions", "items": _FAQ},
            {"type": "cta", "heading": "Run your comp on GoodTip",
             "text": "Free for members, and your charity gets a share of the fee.",
             "cta_label": "Join the waiting list", "cta_url": JOIN},
        ],
    },
    "cause": {
        "label": "Charity & fundraising",
        "blurb": "Leads with the good: for charities, schools and clubs raising money through tipping.",
        "best_for": "Fundraising searches and partner charities sharing a link with their supporters.",
        "minimal_nav": False,
        "sections": [
            {"type": "hero", "eyebrow": "Fundraising",
             "headline": "A footy tipping comp that raises money all season.",
             "sub": "Your supporters tip for free. GoodTip gives a share of the platform fee to your cause.",
             "cta_label": "Join the waiting list", "cta_url": JOIN},
            {"type": "split", "heading": "Fundraising people actually enjoy",
             "body": "No raffle tickets, no chocolate boxes. People tip every round because they want to, and your cause benefits the whole way through.",
             "image_alt": "", "flip": False},
            {"type": "cards", "heading": "Why it works", "intro": "", "items": _items(
                ("Every round, not one day", "The season runs for months, so support keeps coming."),
                ("Free to join", "Members never pay to tip, so more people say yes."),
                ("Easy to share", "One link brings supporters, families and friends in."),
             )},
            {"type": "quote", "text": "", "name": "", "role": "", "on": False},
            {"type": "faq", "heading": "Questions", "items": _FAQ},
            {"type": "cta", "heading": "Put your cause on the ladder.",
             "text": "Join the waiting list and we will be in touch before the season starts.",
             "cta_label": "Join the waiting list", "cta_url": JOIN},
        ],
    },
}

TEMPLATE_CHOICES = [(k, v["label"]) for k, v in TEMPLATES.items()]


def blank_section(kind: str) -> dict:
    spec = SECTION_TYPES[kind]
    out = {"type": kind, "on": True}
    for f in spec["fields"]:
        out[f] = False if f == "flip" else ""
    if spec["items"]:
        out["items"] = []
    return out


def starter_content(template_key: str) -> list:
    """A fresh copy of a template's sections, every field present."""
    tpl = TEMPLATES.get(template_key) or TEMPLATES["campaign"]
    out = []
    for raw in copy.deepcopy(tpl["sections"]):
        sec = blank_section(raw["type"])
        sec.update(raw)
        sec.setdefault("on", True)
        out.append(sec)
    return out


# ---------------------------------------------------------------------------
# Reading the editor back
# ---------------------------------------------------------------------------
def _clean(value) -> str:
    return (value or "").replace("\r\n", "\n").strip()[:MAX_FIELD]


def clean_url(value: str) -> str:
    """A button address: on-site path, #join, or http(s). Anything else
    (javascript:, data:) is dropped rather than stored."""
    v = (value or "").strip()
    if not v:
        return ""
    if v == JOIN or v.startswith("/") or v.startswith("#"):
        return v[:500]
    if re.match(r"^https?://", v, re.I):
        return v[:500]
    return ""


def read_sections(post, files, existing: list, save_image) -> list:
    """The page's sections as posted by the editor.

    Fields are named s<index>_<field> and s<index>_i<n>_title / _text, in the
    order the sections were drawn, so index i in the result is section i on
    the screen (the view's move/remove buttons rely on that). A picture field keeps its stored path unless a new file is posted or
    "remove" is ticked; `save_image(upload)` stores a file and returns its path.
    """
    out = []
    count = int(post.get("section_count") or 0)
    for i in range(count):
        p = f"s{i}_"
        kind = post.get(p + "type")
        if kind not in SECTION_TYPES:
            continue
        spec = SECTION_TYPES[kind]
        old = existing[i] if i < len(existing) and existing[i].get("type") == kind else {}
        sec = {"type": kind, "on": bool(post.get(p + "on"))}
        for f in spec["fields"]:
            if f == "image":
                upload = files.get(p + "image")
                if upload:
                    sec["image"] = save_image(upload)
                elif post.get(p + "image_clear"):
                    sec["image"] = ""
                else:
                    sec["image"] = old.get("image", "")
            elif f == "flip":
                sec["flip"] = bool(post.get(p + "flip"))
            elif f == "cta_url":
                sec["cta_url"] = clean_url(post.get(p + "cta_url"))
            else:
                sec[f] = _clean(post.get(p + f))
        if spec["items"]:
            items = []
            for n in range(spec["items"]):
                t = _clean(post.get(f"{p}i{n}_title"))
                x = _clean(post.get(f"{p}i{n}_text"))
                if t or x:
                    items.append({"title": t, "text": x})
            sec["items"] = items
        out.append(sec)
    return out


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------
_INLINE_BOLD = re.compile(r"\*\*(.+?)\*\*")
_INLINE_LINK = re.compile(r"\[([^\]]+)\]\(((?:https?://|/)[^\s)]+)\)")


def _inline(text: str) -> str:
    out = escape(text)
    out = _INLINE_BOLD.sub(r"<strong>\1</strong>", out)
    out = _INLINE_LINK.sub(r'<a href="\2">\1</a>', out)
    return out


def render_text(text: str):
    """Plain words to safe HTML, with three conveniences an editor needs for a
    readable long page and nothing that can break the layout:

        a blank line        new paragraph
        ## Heading          a subheading (H2)
        ### Heading         a smaller one (H3)
        - item              a bulleted list
        **bold**            bold
        [words](/path)      a link (on-site path or http/https only)

    Everything is escaped first, so pasted HTML shows as text rather than
    running.
    """
    blocks = re.split(r"\n\s*\n", (text or "").strip())
    html = []
    for block in blocks:
        lines = [ln.rstrip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        para = []

        def flush():
            if para:
                html.append("<p>" + "<br>".join(_inline(x) for x in para) + "</p>")
                para.clear()

        bullets = []

        def flush_list():
            if bullets:
                html.append("<ul>" + "".join(f"<li>{_inline(b)}</li>" for b in bullets) + "</ul>")
                bullets.clear()

        for ln in lines:
            s = ln.strip()
            if s.startswith("### "):
                flush(); flush_list()
                html.append(f"<h3>{_inline(s[4:])}</h3>")
            elif s.startswith("## "):
                flush(); flush_list()
                html.append(f"<h2>{_inline(s[3:])}</h2>")
            elif s.startswith("- ") or s.startswith("* "):
                flush()
                bullets.append(s[2:])
            else:
                flush_list()
                para.append(s)
        flush(); flush_list()
    return mark_safe("".join(html))


def first_text(sections: list) -> str:
    """Something to describe the page with when the SEO box is empty."""
    for s in sections:
        if s.get("on") and s.get("type") == "hero" and s.get("sub"):
            return s["sub"]
    for s in sections:
        if s.get("on"):
            for key in ("intro", "body", "text"):
                if s.get(key):
                    return re.sub(r"[#*\-\[\]()]", "", s[key])[:300]
    return ""
