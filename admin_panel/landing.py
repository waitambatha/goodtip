"""Landing pages: the four templates, the blocks a page is made of, and how a
page's content is read off the editor, checked and drawn.

THE BRIEF (Ian, "Good Tip landing page template brief", 8 Dec 2026)
------------------------------------------------------------------
One reusable template that ranks for a target keyword and turns a visitor into
a waiting-list sign-up, looking like the rest of goodtip.com.au. Four
templates share that look:

    landing     keyword landing page — Google Ads and SEO, one audience or one
                competition per page ("Workplace footy tipping")
    guide       evergreen guide — an in-depth article seasonal blog posts link
                back to ("What is footy tipping?")
    comparison  for people already choosing an app ("Good Tip vs a spreadsheet")
    ultimate    the long-form ultimate guide, in chapters, built to earn links
                ("The ultimate guide to workplace footy tipping")

A page is an ordered list of BLOCKS from a fixed set, each drawn by the site's
own stylesheet (gt-landing.css), so an editor can add, remove and reorder
sections but never break the layout. The hero is always first and the closing
call to action always last; the nav, breadcrumb, related pages and footer are
drawn around the blocks and are not editable here.

Content is stored as JSON on the page (`LandingPage.content`), one dict per
block: {"type": ..., "on": bool, fields..., "items": [{"title", "text"}]}.
Lists always use title/text so one editor row serves steps, cards, table rows
and questions alike; SECTION_TYPES says what the two mean for each block.

Copy rules the samples follow (and the editor's hints repeat): sentence-case
headings, no em dashes, "Good Tip" as two words in body copy.
"""
import copy
import re

from django.utils.html import escape
from django.utils.safestring import mark_safe

# Sentinel button address: opens the waiting-list sign-up over the page itself,
# so an ad click converts without leaving the page it landed on.
JOIN = "#join"
DEFAULT_CTA = "Join the waiting list"
#: Shown under the call-to-action band on workplace pages (brief, page structure 10).
FOUNDING_LINE = "Founding organisations lock in their rate before 31 January 2027."

# ---------------------------------------------------------------------------
# Blocks
# ---------------------------------------------------------------------------
# fields: what the editor shows, in order. items: how many list rows at most.
# fixed: drawn on every page in its place (hero first, cta last); the editor
# offers no move or remove for it.
SECTION_TYPES = {
    "hero": {
        "label": "Hero", "fixed": True,
        "help": "The first screen: what the page is about, who it is for, and the button.",
        "fields": ["eyebrow", "headline", "headline_accent", "sub", "cta_label", "cta_url",
                   "cta2_label", "cta2_url", "trust", "byline", "checked", "image", "image_alt"],
        "items": 0,
    },
    "stats": {
        "label": "Numbers strip",
        "help": "Three or four big figures under the hero.",
        "fields": [], "items": 4, "item_title": "Big figure", "item_text": "What it means",
    },
    "intro": {
        "label": "Intro",
        "help": "Two or three short paragraphs that answer the search directly. Google quotes this most.",
        "fields": ["body"], "items": 0,
    },
    "answer": {
        "label": "Short answer box",
        "help": "The answer in a box with a lime top. Lines starting with - become a numbered list.",
        "fields": ["heading", "body"], "items": 0,
    },
    "choose": {
        "label": "Which one suits you",
        "help": "Two cards side by side: when the other way still does the job, and when Good Tip is better.",
        "fields": [], "items": 2, "item_title": "Card heading", "item_text": "Card text",
    },
    "steps": {
        "label": "How it works (step cards)",
        "help": "Three numbered step cards in purple, blue and red.",
        "fields": ["heading", "sub", "intro", "link_label", "link_url"],
        "items": 3, "item_title": "Step heading", "item_text": "Step text",
    },
    "features": {
        "label": "Feature cards",
        "help": "Three or six cards in dark green, lime and pink, each with a heading and a line or two.",
        "fields": ["heading", "sub"],
        "items": 6, "item_title": "Card heading", "item_text": "Card text",
    },
    "showcase": {
        "label": "Product showcase",
        "help": "A phone showing the app beside a short paragraph. Lines starting with - become ticks. "
                "Add one to three of these; they alternate sides.",
        "fields": ["eyebrow", "heading", "body", "image", "image_alt", "flip"], "items": 0,
    },
    "compare": {
        "label": "Comparison table",
        "help": "Feature rows, two columns. In each row's second box write the two answers split by |, "
                "for example: no | yes. Yes and no become a tick and a cross.",
        "fields": ["heading", "sub", "col_a", "col_b", "note"],
        "items": 14, "item_title": "Feature", "item_text": "Left answer | right answer",
    },
    "table": {
        "label": "Simple table",
        "help": "A two-column table, such as points per game.",
        "fields": ["heading", "col_a", "col_b"],
        "items": 10, "item_title": "Left column", "item_text": "Right column",
    },
    "text": {
        "label": "Text section",
        "help": "A heading and body copy for longer explanations. ## makes a subheading, - a list, "
                "**bold**, [words](/address) a link.",
        "fields": ["heading", "body"], "items": 0,
    },
    "html": {
        "label": "Imported story text",
        "help": "Text brought across from a News & blog story, kept as it was written.",
        "fields": ["heading", "html"], "items": 0,
    },
    "callout": {
        "label": "Good to know box",
        "help": "A pink box for one useful aside.",
        "fields": ["heading", "text"], "items": 0,
    },
    "quote": {
        "label": "Pull quote",
        "help": "Only a real quote, used with permission.",
        "fields": ["text", "name", "role"], "items": 0,
    },
    "checklist": {
        "label": "Checklist",
        "help": "A box of tick-off lines, with an optional button (such as Download PDF).",
        "fields": ["heading", "cta_label", "cta_url"],
        "items": 10, "item_title": "Line", "item_text": "",
    },
    "image": {
        "label": "Picture break",
        "help": "A full-width picture between sections. 1600 x 840, flat illustration, no crests or players.",
        "fields": ["image", "image_alt", "caption"], "items": 0,
    },
    "chapter": {
        "label": "Chapter opener",
        "help": "A numbered chapter heading in the floodlight glow. The chapters list at the top is built from these.",
        "fields": ["heading", "intro"], "items": 0,
    },
    "midcta": {
        "label": "Call to action band",
        "help": "A band in the floodlight glow with one line and the button.",
        "fields": ["heading", "headline_accent", "text", "cta_label", "cta_url", "daytime"], "items": 0,
    },
    "minicta": {
        "label": "Small call to action",
        "help": "A compact dark box inside the reading column.",
        "fields": ["script", "heading", "cta_label", "cta_url"], "items": 0,
    },
    "pdf": {
        "label": "PDF download",
        "help": "Asks for an email address, then hands over the PDF. Attach the PDF here.",
        "fields": ["eyebrow", "heading", "text", "cta_label", "file", "cover_title"], "items": 0,
    },
    "faq": {
        "label": "Questions",
        "help": "Four to eight questions. All answers are in the page for Google, and become FAQ data.",
        "fields": ["script", "heading", "sub"],
        "items": 8, "item_title": "Question", "item_text": "Answer",
    },
    "cta": {
        "label": "Closing call to action", "fixed": True,
        "help": "The last band, in the floodlight glow.",
        "fields": ["heading", "headline_accent", "text", "cta_label", "cta_url"], "items": 0,
    },
}

#: Tick boxes rather than words.
CHECK_FIELDS = {"flip", "daytime"}

FIELD_LABELS = {
    "eyebrow": "Small line above the headline",
    "headline": "Headline (H1). Starts with the keyword",
    "headline_accent": "Lime second line",
    "sub": "Line under the headline",
    "cta_label": "Button words",
    "cta_url": "Button goes to",
    "cta2_label": "Second button words (optional)",
    "cta2_url": "Second button goes to",
    "trust": "Line under the button",
    "byline": "Byline (guides)",
    "checked": "Checked date line (comparisons)",
    "image": "Picture",
    "image_alt": "Picture description (for Google and screen readers)",
    "heading": "Heading",
    "sub": "Line under the heading",
    "intro": "Short intro",
    "body": "Text",
    "html": "Text",
    "flip": "Phone on the left",
    "daytime": "Daytime glow (sky blue into lime, for a lighter band)",
    "text": "Words",
    "name": "Who said it",
    "role": "Their role and organisation",
    "link_label": "Link under the cards (optional)",
    "link_url": "Link goes to",
    "col_a": "Left column heading",
    "col_b": "Right column heading",
    "note": "Small print under the table",
    "caption": "Caption (optional)",
    "script": "Handwritten line (optional)",
    "file": "PDF file",
    "cover_title": "Title on the PDF cover",
}
LONG_FIELDS = {"sub", "intro", "body", "text", "html"}
URL_FIELDS = {"cta_url", "cta2_url", "link_url"}
MAX_FIELD = 20000


def _items(*pairs):
    return [{"title": t, "text": x} for t, x in pairs]


def _hero(**kw):
    base = {"type": "hero", "cta_label": DEFAULT_CTA, "cta_url": JOIN,
            "trust": "Free for everyone who tips. Set up in minutes."}
    base.update(kw)
    return base


def _closing(heading="This season,", accent="a charity tops the ladder.", text=""):
    return {"type": "cta", "heading": heading, "headline_accent": accent, "text": text,
            "cta_label": DEFAULT_CTA, "cta_url": JOIN}


_STEPS = _items(
    ("Set up your comp.", "Name it, invite your team and run the Charity Vote."),
    ("Tip and track.", "AFLW, AFL, NRLW, NRL. Weekly tips, a live ladder and a running charity total."),
    ("Season done well.", "Last grand final done. A charity tops the ladder."),
)

# ---------------------------------------------------------------------------
# The four templates. Starting words come from Ian's mockups; every one can be
# replaced, and blocks marked "on": False are ready but hidden until switched on.
# ---------------------------------------------------------------------------
TEMPLATES = {
    "landing": {
        "label": "Keyword landing page",
        "blurb": "For Google Ads and SEO. One audience or one competition per page.",
        "best_for": "Workplace footy tipping, AFL tipping, footy tipping app",
        "sections": [
            _hero(eyebrow="Footy tipping app · AFLW, AFL, NRLW, NRL",
                  headline="The footy tipping app", headline_accent="that does good.",
                  sub="Tip every game from your phone. Your organisation picks the charity, "
                      "and tipping is free for everyone playing.",
                  cta2_label="How it works", cta2_url="/how-it-works/"),
            {"type": "stats", "items": _items(
                ("Free", "To play, for every participant"), ("23+", "Rounds a season"),
                ("4", "Competitions, every season"))},
            {"type": "intro", "body":
                "Good Tip is a footy tipping app built around your comp. Every competition is in one "
                "place, every game counts the same, and the banter has a home. Run it for your office, "
                "your club or the family group chat."},
            {"type": "showcase", "eyebrow": "Live this season", "heading": "The real ladder, in your pocket.",
             "body": "Tips, results and your comp's ladder update as the games finish. The Wall keeps the "
                     "banter in one place, and the charity total climbs all season.\n\n"
                     "- Tip on your phone or desktop\n- Finals are worth two, Origin is worth four\n"
                     "- Department ladders on the Workplace plan"},
            {"type": "steps", "heading": "How it works", "sub": "Same game. Different stakes.",
             "intro": "Three steps. One season. A donation your organisation made together.",
             "link_label": "See the full breakdown", "link_url": "/how-it-works/", "items": _STEPS},
            {"type": "features", "heading": "Built for your group", "sub": "Everything your comp needs, in one app.",
             "items": _items(
                 ("The Wall", "Your group's own feed for the banter, the upsets and the weekly recap."),
                 ("Prefect keeps it friendly", "Comments are flagged to your admin, so everyone feels welcome."),
                 ("Every game counts the same", "AFLW, AFL, NRLW and NRL from day one, each with its own ladder."))},
            {"type": "compare", "on": False, "heading": "A typical comp, and Good Tip", "sub": "",
             "col_a": "A typical comp", "col_b": "Good Tip", "note": "", "items": _items(
                 ("Results and the ladder update by themselves", "no | yes"),
                 ("Reminders before tips lock", "no | yes"),
                 ("A charity tops the ladder", "no | yes"))},
            {"type": "text", "on": False, "heading": "Why run a footy tipping comp", "body": ""},
            {"type": "midcta", "heading": "Ready for", "headline_accent": "round one?",
             "text": "Founding organisations lock in their rate before 31 January 2027.",
             "cta_label": DEFAULT_CTA, "cta_url": JOIN},
            {"type": "faq", "script": "Good Tip, Mate.", "heading": "FAQ", "sub": "Footy tipping app questions.",
             "items": _items(
                 ("Is the footy tipping app free?", "Yes. Tipping is free for everyone who plays. "
                  "Organisations pay one flat annual fee to run their comp."),
                 ("Can I tip AFL and NRL in one app?", "Yes. AFLW, AFL, NRLW and NRL are all in the one app. "
                  "Tip one competition or all four."),
                 ("How do I start a comp?", "Set up your organisation, name your comp and share the invite "
                  "link. It takes a few minutes."))},
            _closing(),
        ],
    },
    "guide": {
        "label": "Evergreen guide",
        "blurb": "An in-depth article that seasonal blog posts link back to: short answer, contents, teaching.",
        "best_for": "What is footy tipping?, how footy tipping scoring works, how to run a comp",
        "sections": [
            _hero(eyebrow="The complete guide", headline="What is", headline_accent="footy tipping?",
                  sub="How it works, how the points add up, and how to run a comp people actually finish. "
                      "Everything in one place, updated every season.",
                  byline="By the Good Tip team", cta_label="", trust=""),
            {"type": "stats", "items": _items(
                ("1 point", "Per correct tip"), ("2 points", "Finals"),
                ("4 points", "State of Origin"), ("4 comps", "AFLW, AFL, NRLW, NRL"))},
            {"type": "answer", "heading": "The short answer", "body":
                "Footy tipping is a season-long comp where everyone picks the winner of each game, round by "
                "round. You get a point for every correct tip, the points add up on a ladder, and whoever is "
                "on top after the grand final wins."},
            {"type": "text", "heading": "How a round works", "body":
                "Before the first game of each round, every tipper picks a winner for every game. Tips lock "
                "when that game starts. Once the results are in, the ladder updates and the next round opens."},
            {"type": "steps", "heading": "", "sub": "", "intro": "", "link_label": "", "link_url": "",
             "items": _items(("Pick your winners", ""), ("Tips lock at the bounce", ""),
                             ("The ladder updates", ""))},
            {"type": "text", "heading": "How scoring works", "body":
                "Most comps keep it simple. At Good Tip, the big games are worth more, and every "
                "competition counts the same."},
            {"type": "table", "heading": "", "col_a": "Game", "col_b": "Points per correct tip",
             "items": _items(("Home and away rounds", "1"), ("Finals", "2"), ("State of Origin", "4"))},
            {"type": "callout", "heading": "Good to know", "text":
                "Tip the AFLW and NRLW seasons too. Each has its own ladder, so the women's comps never get "
                "lost in the off-season."},
            {"type": "text", "heading": "Tiebreakers and margins", "body":
                "Plenty of tippers finish level on points. Most comps settle it with a margin tip: you guess "
                "the winning margin of a set game each round, and the closest guess over the season wins the tie."},
            {"type": "image", "image": "", "image_alt": "", "caption": ""},
            {"type": "text", "heading": "Running your own comp", "body":
                "Spreadsheets and group chats run out of puff by round six. An app does the chasing for you: "
                "reminders before lockout, automatic results and a ladder everyone can see."},
            {"type": "midcta", "heading": "This season,", "headline_accent": "a charity tops the ladder.",
             "text": "Your group votes on the charity. Good Tip gives.", "cta_label": DEFAULT_CTA, "cta_url": JOIN},
            {"type": "faq", "script": "", "heading": "Questions", "sub": "", "items": _items(
                ("Do you need to know footy to tip?", "No. Plenty of comps are won by people who tip on "
                 "colours. That's half the fun."),
                ("What happens if I miss a round?", "You score nothing for the games you missed, and you can "
                 "pick up again the next round."),
                ("Can I tip AFL and NRL in one comp?", "Yes. Every competition is in the one app, each with "
                 "its own ladder."))},
            _closing(),
        ],
    },
    "comparison": {
        "label": "Comparison page",
        "blurb": "For people already choosing an app. Factual, dated, and fair about who each one suits.",
        "best_for": "Good Tip vs a spreadsheet, ESPN Footytips alternative, best footy tipping app",
        "sections": [
            _hero(eyebrow="Comparison", headline="Good Tip vs", headline_accent="a tipping spreadsheet.",
                  sub="Spreadsheets have run office comps for decades. Here's an honest look at when one still "
                      "does the job, and when an app saves you the chasing.",
                  checked="Checked 8 December 2026 · Reviewed every season", cta_label="", trust=""),
            {"type": "choose", "items": _items(
                ("Stick with a spreadsheet if", "Your comp is small, one person loves running it, and nobody "
                 "minds waiting until Monday for the ladder."),
                ("Choose Good Tip if", "You want results, reminders and the ladder done for you, the whole "
                 "office tipping from their phones, and a charity at the top."))},
            {"type": "compare", "heading": "Side by side", "sub": "How they stack up.",
             "col_a": "Spreadsheet", "col_b": "Good Tip",
             "note": "Comparisons with other products are checked against their public sites on the date shown.",
             "items": _items(
                 ("Free for everyone who tips", "yes | yes"),
                 ("Results and ladder update by themselves", "no | yes"),
                 ("Reminders before tips lock", "no | yes"),
                 ("Tip from your phone", "Sort of | yes"),
                 ("AFLW, AFL, NRLW and NRL in one comp", "If you build it | yes"),
                 ("Department ladders", "If you build it | Workplace plan"),
                 ("A feed for the banter", "no | The Wall"),
                 ("A charity tops the ladder", "no | yes"),
                 ("Fully custom rules", "yes | Most rules"),
                 ("Costs the organisation nothing", "yes | One annual fee"))},
            {"type": "steps", "heading": "Switching", "sub": "Move your comp over in minutes.", "intro": "",
             "link_label": "", "link_url": "", "items": _items(
                 ("Set up your organisation.", "Name your comp and pick your competitions."),
                 ("Share one link.", "Paste it in the group chat or the all-staff email."),
                 ("Retire the spreadsheet.", "Results, reminders and the ladder run themselves."))},
            {"type": "faq", "script": "", "heading": "Questions", "sub": "", "items": _items(
                ("Can we keep our own comp rules?", "Most of them. Scoring, finals and Origin points are set, "
                 "and your admin controls who joins and how the ladders split."),
                ("Is it free for the people tipping?", "Yes. Tipping is free for everyone who plays."),
                ("What does the organisation pay?", "One flat annual fee to run the comp. See the pricing page "
                 "for this season's rates."))},
            _closing("We already do a comp.", "Just not like this."),
        ],
    },
    "ultimate": {
        "label": "Ultimate guide",
        "blurb": "The definitive long read for one audience, in chapters, built to earn links and rank for the head term.",
        "best_for": "The ultimate guide to workplace footy tipping",
        "sections": [
            _hero(eyebrow="The ultimate guide · 6 chapters", headline="The ultimate guide to",
                  headline_accent="workplace footy tipping.",
                  sub="Everything you need to run an office comp people still care about in round 20. Setup, "
                      "rules, keeping it fair, keeping it fun, and finishing with something to show for it.",
                  byline="By the Good Tip team", cta_label="Start reading", cta_url="#start",
                  cta2_label="Get the PDF version", cta2_url="#pdf", trust=""),
            {"type": "answer", "heading": "The short version", "body":
                "- Keep the rules short and written down before round one.\n"
                "- Automate the boring bits: results, reminders, the ladder.\n"
                "- Give people a reason to care in round 20, not just round one."},
            {"type": "text", "heading": "", "body":
                "Every office has one. The comp that starts with forty names in March and limps into September "
                "with six. It isn't that people stop caring about footy. It's that the comp stops giving them a "
                "reason to open it.\n\nThis guide is everything we've learned about running a workplace comp that "
                "lasts the season. Read it front to back, or jump to the chapter you need."},
            {"type": "chapter", "heading": "Why offices tip.", "intro":
                "It was never really about the footy. It's the Monday chat, the new starter who suddenly knows "
                "everyone, and the finance team beating sales."},
            {"type": "text", "heading": "", "body":
                "A tipping comp is one of the few things in an office that everyone can join, whatever their role "
                "or how much they know about the game. The person who tips on jersey colours has the same shot in "
                "round one as the person who watches every match.\n\n## The Monday effect\n"
                "The best comps make Monday morning better. A ladder to argue about, an upset nobody saw coming, "
                "and a reason to talk to someone from another floor."},
            {"type": "quote", "on": False, "text": "", "name": "", "role": ""},
            {"type": "minicta", "script": "Good Tip, Mate.",
             "heading": "Run your comp on Good Tip. Free for everyone who tips.",
             "cta_label": DEFAULT_CTA, "cta_url": JOIN},
            {"type": "chapter", "heading": "Setting up your comp.",
             "intro": "Two weeks before round one is the sweet spot. Here's the checklist."},
            {"type": "checklist", "heading": "The setup checklist", "cta_label": "Download PDF", "cta_url": "#pdf",
             "items": _items(("Pick your competitions: AFLW, AFL, NRLW, NRL", ""),
                             ("Write the rules and share them before round one", ""),
                             ("Run the Charity Vote", ""), ("Send the invite link to the whole office", ""))},
            {"type": "image", "image": "", "image_alt": "", "caption": ""},
            {"type": "pdf", "eyebrow": "Take it with you", "heading": "Get the whole guide as a PDF.",
             "text": "Plus the rules template and the setup checklist, ready to forward to the boss.",
             "cta_label": "Send me the guide", "file": "",
             "cover_title": "The ultimate guide to workplace footy tipping"},
            _closing(),
        ],
    },
}
TEMPLATE_CHOICES = [(k, v["label"]) for k, v in TEMPLATES.items()]


def blank_section(kind: str) -> dict:
    spec = SECTION_TYPES[kind]
    out = {"type": kind, "on": True}
    for f in spec["fields"]:
        out[f] = False if f in CHECK_FIELDS else ""
    if spec["items"]:
        out["items"] = []
    return out


def normalise(sections: list) -> list:
    """Hero first and the closing call to action last, exactly one of each,
    whatever order the editor posted. Old block names are read as new ones."""
    aliases = {"cards": "features", "story": "text", "split": "showcase"}
    body, hero, cta = [], None, None
    for s in sections:
        s["type"] = aliases.get(s.get("type"), s.get("type"))
        if s["type"] not in SECTION_TYPES:
            continue
        if s["type"] == "hero":
            hero = hero or s
        elif s["type"] == "cta":
            cta = cta or s
        else:
            body.append(s)
    hero = hero or blank_section("hero")
    cta = cta or _closing()
    hero["on"] = True
    cta["on"] = True
    return [hero, *body, cta]


def starter_content(template_key: str) -> list:
    """A fresh copy of a template's blocks, every field present."""
    tpl = TEMPLATES.get(template_key) or TEMPLATES["landing"]
    out = []
    for raw in copy.deepcopy(tpl["sections"]):
        sec = blank_section(raw["type"])
        sec.update(raw)
        sec.setdefault("on", True)
        out.append(sec)
    return normalise(out)


# ---------------------------------------------------------------------------
# Reading the editor back
# ---------------------------------------------------------------------------
def _clean(value) -> str:
    return (value or "").replace("\r\n", "\n").strip()[:MAX_FIELD]


def clean_url(value: str) -> str:
    """A button address: on-site path, #anchor, or http(s). Anything else
    (javascript:, data:) is dropped rather than stored."""
    v = (value or "").strip()
    if not v:
        return ""
    if v.startswith("/") or v.startswith("#"):
        return v[:500]
    if re.match(r"^https?://", v, re.I):
        return v[:500]
    return ""


def read_sections(post, files, existing: list, save_file, sanitize_html=None) -> list:
    """The page's blocks as posted by the editor.

    Fields are named s<index>_<field> and s<index>_i<n>_title / _text, in the
    order the blocks were drawn, so index i in the result is block i on the
    screen (the view's move/remove buttons rely on that). A picture or file
    keeps its stored value unless a new upload is posted, a library picture is
    chosen, or "remove" is ticked; `save_file(upload, kind)` stores an upload
    and returns its path.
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
        sec = {"type": kind, "on": bool(post.get(p + "on")) or spec.get("fixed", False)}
        for f in spec["fields"]:
            if f in ("image", "file"):
                upload = files.get(p + f)
                picked = (post.get(p + f + "_pick") or "").strip()
                if upload:
                    sec[f] = save_file(upload, f)
                elif post.get(p + f + "_clear"):
                    sec[f] = ""
                elif f == "image" and picked and clean_url(picked) and not picked.startswith("#"):
                    sec[f] = picked
                else:
                    sec[f] = old.get(f, "")
            elif f in CHECK_FIELDS:
                sec[f] = bool(post.get(p + f))
            elif f in URL_FIELDS:
                sec[f] = clean_url(post.get(p + f))
            elif f == "html":
                raw = post.get(p + f) or ""
                sec[f] = sanitize_html(raw) if sanitize_html else escape(raw)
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
_INLINE_LINK = re.compile(r"\[([^\]]+)\]\(((?:https?://|/|#)[^\s)]*)\)")


def _inline(text: str) -> str:
    out = escape(text)
    out = _INLINE_BOLD.sub(r"<strong>\1</strong>", out)
    out = _INLINE_LINK.sub(r'<a href="\2">\1</a>', out)
    return out


def render_text(text: str, *, ordered=False):
    """Plain words to safe HTML, with the conveniences an editor needs for a
    readable long page and nothing that can break the layout:

        a blank line        new paragraph
        ## Heading          a subheading (H3 inside a section)
        ### Heading         a smaller one (H4)
        - item              a list (numbered when `ordered`)
        **bold**            bold
        [words](/path)      a link (on-site path, #anchor or http/https)

    Everything is escaped first, so pasted HTML shows as text rather than
    running. Headings step down one level from the section's own H2, so the
    page never skips a level.
    """
    tag = "ol" if ordered else "ul"
    blocks = re.split(r"\n\s*\n", (text or "").strip())
    html = []
    for block in blocks:
        lines = [ln.rstrip() for ln in block.split("\n") if ln.strip()]
        para, bullets = [], []

        def flush():
            if para:
                html.append("<p>" + "<br>".join(_inline(x) for x in para) + "</p>")
                para.clear()

        def flush_list():
            if bullets:
                html.append(f"<{tag}>" + "".join(f"<li>{_inline(b)}</li>" for b in bullets) + f"</{tag}>")
                bullets.clear()

        for ln in lines:
            s = ln.strip()
            if s.startswith("### "):
                flush(); flush_list()
                html.append(f"<h4>{_inline(s[4:])}</h4>")
            elif s.startswith("## "):
                flush(); flush_list()
                html.append(f"<h3>{_inline(s[3:])}</h3>")
            elif s.startswith("- ") or s.startswith("* "):
                flush()
                bullets.append(s[2:])
            else:
                flush_list()
                para.append(s)
        flush(); flush_list()
    return mark_safe("".join(html))


def split_row(text: str) -> tuple:
    """A comparison row's "left | right" answers."""
    parts = [x.strip() for x in (text or "").split("|", 1)]
    return (parts[0], parts[1] if len(parts) > 1 else "")


def cell(value: str) -> dict:
    """yes / no become a tick and a cross; anything else is words."""
    v = (value or "").strip()
    low = v.lower().rstrip(".")
    if low in ("yes", "y", "tick", "✓"):
        return {"mark": "yes"}
    if low in ("no", "n", "cross", "x", "✗"):
        return {"mark": "no"}
    return {"text": v}


# ---------------------------------------------------------------------------
# Words, and the admin checks
# ---------------------------------------------------------------------------
_TAGS = re.compile(r"<[^>]+>")
_MARKUP = re.compile(r"[#*\[\]()|]")


def _words_in(s: dict) -> list:
    out = []
    for k, v in s.items():
        if k in ("type", "on", "image", "file", "flip", "daytime") or k.endswith("_url") or not isinstance(v, str):
            continue
        out.append(_TAGS.sub(" ", v) if k == "html" else v)
    for it in s.get("items") or []:
        out.extend([it.get("title", ""), it.get("text", "")])
    return out


def page_text(sections: list) -> str:
    chunks = []
    for s in sections:
        if s.get("on", True):
            chunks.extend(_words_in(s))
    return _MARKUP.sub(" ", " ".join(chunks))


def word_count(sections: list) -> int:
    return len(re.findall(r"[A-Za-z0-9'’]+", page_text(sections)))


def read_minutes(sections: list) -> int:
    return max(1, round(word_count(sections) / 220))


def first_text(sections: list) -> str:
    """Something to describe the page with when the SEO box is empty: the
    hero's line, else the intro (the brief: "falling back to the H1 and intro")."""
    for s in sections:
        if s.get("on", True) and s.get("type") == "hero" and s.get("sub"):
            return s["sub"]
    for s in sections:
        if s.get("on", True):
            for key in ("body", "intro", "text"):
                if s.get(key):
                    return _MARKUP.sub("", s[key]).replace("\n", " ").strip()[:300]
    return ""


TITLE_MAX = 60
DESC_MIN, DESC_MAX = 70, 155
MIN_WORDS = 600


def checks(page) -> list:
    """The brief's admin checks, as rows the editor prints: [{ok, text}].

    Warnings, not blocks — a page can still be published — because the team
    knows things these rules do not (an ad page is deliberately short)."""
    sections = page.content or []
    hero = next((s for s in sections if s.get("type") == "hero"), {})
    h1 = " ".join(x for x in (hero.get("headline", ""), hero.get("headline_accent", "")) if x)
    kw = (page.primary_keyword or "").strip().lower()
    title = page.meta_title or h1
    desc = page.meta_description or first_text(sections)
    words = word_count(sections)
    out = []
    if not kw:
        out.append({"ok": False, "text": "No primary keyword yet. Add the search this page is built for."})
    else:
        out.append({"ok": kw in h1.lower(),
                    "text": (f"The H1 contains “{page.primary_keyword}”." if kw in h1.lower()
                             else f"The H1 doesn't contain “{page.primary_keyword}”.")})
    out.append({"ok": 0 < len(title) <= TITLE_MAX,
                "text": f"Meta title is {len(title)} characters (60 or fewer)."})
    out.append({"ok": DESC_MIN <= len(desc) <= DESC_MAX,
                "text": f"Meta description is {len(desc)} characters (70 to 155)."})
    out.append({"ok": words >= MIN_WORDS, "text": f"{words} words on the page (600 or more)."})
    if "—" in page_text(sections):
        out.append({"ok": False, "text": "There's an em dash in the copy. The style guide uses none."})
    return out
