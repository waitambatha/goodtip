"""Season Champion Certificates (Spec addendum, Ian Hopkinson, 14 Aug 2026).

WHAT THE SPEC ASKS FOR, AND WHERE EACH PART LIVES HERE
  * §2 season champion only — one certificate per internal leaderboard the
    organisation runs. AFL, AFLW, NRL and NRLW are scored as separate boards,
    so up to four a season, all four the same design and the same status.
    -> CERT_SERIES, competitions_for()
  * §2 co-champions (tiebreaker spec step 3) each get their OWN certificate,
    same title, same wording — no split billing, no asterisk.
    -> champions(): everyone still sharing rank 1 after apply_tiebreakers
  * §2 content is the win only: no charity total, no donation figure, no
    org-wide stats. -> Certificate carries name, competition, year, org and
    the season's close; nothing else exists on it to leak.
  * §3 fields: winner display name; "2026 AFL Season Champion" (comp + year,
    never a round number); organisation name; issue context (the season's
    final round, once the board is locked). -> Certificate
  * §4 trigger: only once that competition's season is final and locked —
    never speculatively mid-season. -> season_state()
  * §5 two exports, same content: a landscape PDF for print and a landscape
    PNG to post (client, 13 Oct 2026: the square and portrait story versions
    went — "it must look exactly as that image"). -> render_pdf(), render_png()

"FINAL AND LOCKED". There is no separate "close the season" switch in the
data, so it is read from the fixtures themselves: the GRAND FINAL has been
played and graded, and so has every other match the organisation's season
holds for that competition (a postponed match that never got a result is the
only exception — it was not played, so nothing waits on it).

The grand final is recognised as the competition's latest finals round having
exactly ONE match — true of the AFL, AFLW, NRL and NRLW alike, and of no other
finals week in any of them. It has to be that specific: finals fixtures arrive
a week at a time as the teams become known, so "nothing left ungraded" is also
briefly true after every earlier finals week, and a certificate issued then
would name a champion with games still to play. That is the same moment the
tiebreaker rules can name a champion: before it, a later result could still
change the top of the board, so a certificate would be a guess.
"""
from __future__ import annotations

import contextlib
import contextvars
import io
import os
import threading
from dataclasses import dataclass
from datetime import datetime

from django.utils import timezone

#: The internal leaderboards that get a certificate (§2). State of Origin and
#: the others are not separate season boards in the spec's sense.
CERT_SERIES = ("AFL", "AFLW", "NRL", "NRLW")

#: One accent per competition, the same four the site uses for them, deep
#: enough to carry white type and to print.
ACCENTS = {
    "AFL": "#1F6FD1",
    "AFLW": "#C2306B",
    "NRL": "#C9700A",
    "NRLW": "#6B34B8",
}
FOREST = "#2A7337"

# The certificate is the client's own artwork (an AI-generated banner they
# supplied on 12 Oct 2026, "the certificate must look exactly as that image").
# certificate_assets/ holds it with the sample person and the per-certificate
# words taken out: the template, the photo frame's shape as a mask, and the
# frame's lime outline. Each certificate is that artwork with the champion's
# own photo and details put back in — so the preview, the PNG and the PDF are
# all the same picture.
ASSET_DIR = os.path.join(os.path.dirname(__file__), "certificate_assets")
FONT_DIR = os.path.join(os.path.dirname(__file__), "certificate_fonts")
FONTS = {
    "name": "Montserrat-ExtraBold.ttf",
    "initials": "Montserrat-Bold.ttf",
    "pill": "Barlow-Bold.ttf",
    "text": "Barlow-Medium.ttf",
    "text_b": "Barlow-SemiBold.ttf",
}


# ---------------------------------------------------------------------------
# The rules: which competitions, whether a season is final, who won it
# ---------------------------------------------------------------------------

def competitions_for(org):
    """Every competition this organisation has a season in — the ones it has
    rounds for — the spec's four first, then the rest by name.

    WIDENED 14 Nov 2026 (client: "when I download it I see the sport — NRL,
    EPL, golf or whatever ... the admin decides which sports the organisation
    tips"). It was the four in CERT_SERIES only, so an organisation tipping the
    Premier League or golf had a leaderboard for it and no certificate."""
    from catalog.models import Series

    # WIDENED AGAIN 17 Nov 2026 (client: "all sports that that organisation
    # admin has allowed his people to tip should be there, so if he has
    # allowed 16 different sports I should see it"): every competition the
    # admin switched on (Sports & competitions — the organisation's own and,
    # for a group, its parent's), plus any it already has rounds for.
    have = set(org.rounds.values_list("series_id", flat=True))
    for o in {org, getattr(org, "root", org)}:
        have.update(o.competitions.values_list("series__id", flat=True))
    have.discard(None)
    found = list(Series.objects.filter(id__in=have, is_active=True))
    first = {n: i for i, n in enumerate(CERT_SERIES)}
    return sorted(found, key=lambda s: (first.get(s.name, len(first)), s.name))


def is_cert_series(org, name: str) -> bool:
    """Whether ``name`` is a competition ``org`` can issue certificates for."""
    return any(s.name == name for s in competitions_for(org))


def accent_for(series) -> str:
    """The certificate's colour: the four agreed ones, else the competition's
    own (catalog.Series.colour), else forest."""
    name = getattr(series, "name", series)
    if name in ACCENTS:
        return ACCENTS[name]
    colour = getattr(series, "colour", "") or ""
    return colour if colour.startswith("#") and len(colour) in (4, 7) else FOREST


@dataclass
class SeasonState:
    final: bool
    reason: str                    # what to tell an admin while it is not
    closed_on: datetime | None     # kickoff of the season's last match
    last_round_label: str


#: Answers already worked out inside one remember_season_states() block.
_season_memo = contextvars.ContextVar("season_state_memo", default=None)


@contextlib.contextmanager
def remember_season_states():
    """Inside this block each (organisation, competition) season is worked out
    once. The leaderboard's certificate count asks the same question dozens of
    times — once per competition, again per group board, and again for every
    organisation in a national pool — and each answer is several queries.
    Scoped to the block, never a process cache: a grading run between two
    page loads must be seen by the second."""
    token = _season_memo.set({})
    try:
        yield
    finally:
        _season_memo.reset(token)


def season_state(org, series) -> SeasonState:
    """Whether ``series``' season is final and locked for ``org`` (§4)."""
    memo = _season_memo.get()
    if memo is None:
        return _season_state(org, series)
    key = (org.pk, series.pk)
    if key not in memo:
        memo[key] = _season_state(org, series)
    return memo[key]


def _season_state(org, series) -> SeasonState:
    from tipping.models import Match, Round

    rounds = Round.objects.filter(org=org, series=series)
    if not rounds.exists():
        return SeasonState(False, "No rounds yet.", None, "")
    matches = Match.objects.filter(round__in=rounds)
    if not matches.exists():
        return SeasonState(False, "No fixtures yet.", None, "")
    played = matches.exclude(status=Match.STATUS_POSTPONED, result__isnull=True)
    last = played.order_by("-kickoff_at").select_related("round").first()
    finals = rounds.filter(stage=Round.STAGE_FINALS)
    if not finals.exists():
        return SeasonState(False, "The season hasn't reached its finals yet.", None, "")
    # One query for every finals round's last kickoff, not one per round:
    # a league tipping nineteen codes has ~100 finals rounds between them.
    from django.db.models import Max
    latest_finals = max(finals.annotate(last_ko=Max("matches__kickoff_at")),
                        key=lambda r: (r.last_ko or r.lockout_at, r.round_number))
    if latest_finals.matches.count() != 1:
        return SeasonState(False, "The finals are under way; the grand final hasn't been played yet.", None, "")
    waiting = played.filter(result__isnull=True).count()
    if waiting:
        return SeasonState(
            False,
            f"{waiting} match{'es' if waiting != 1 else ''} still to be played or graded.",
            None, "",
        )
    if last is None or last.kickoff_at > timezone.now():
        return SeasonState(False, "The season's last match hasn't been played.", None, "")
    # A certificate only exists after the grand final (see above), so that is
    # what the round is called on it — the app's own finals labels count weeks
    # from whichever finals rounds this league happens to hold, and a league
    # that joined mid-finals would otherwise print "Finals Week 2".
    return SeasonState(True, "", last.kickoff_at, "Grand Final")


#: Certificates are for people (Ian and the client, 2 Nov 2026): the top three
#: in an organisation, in a group, and on all of GoodTip. An organisation earns
#: a badge on the leaderboard instead. "org" covers an organisation and a group.
SCOPE_ORG = "org"
SCOPE_INDIVIDUAL_NATIONAL = "individual_national"

#: A group needs this many tippers to award anything: with three or fewer,
#: everyone who plays is in the top three, and second of two is not an honour.
MIN_GROUP_FIELD = 4

PLACES = {1: "Season Champion", 2: "Season Runner-Up", 3: "Season Third Place"}


@dataclass
class Certificate:
    org_name: str
    winner: str
    series: str
    year: int
    closed_on: datetime
    last_round_label: str
    user_id: int | None = None
    # A preview made before the season is final (client, 7 Oct 2026: "a test
    # button that showcases the certificate"). Same design, but it says SAMPLE
    # and "season in progress" on its face, and in its filename, so a
    # downloaded preview can never pass for a real champion's certificate.
    sample: bool = False
    scope: str = SCOPE_ORG
    place: int = 1
    #: The group this was earned in, if it was earned in one.
    group_name: str = ""

    @property
    def place_label(self) -> str:
        return PLACES.get(self.place, PLACES[1])

    @property
    def headline(self) -> str:
        """§3 for a season inside one organisation or group; nationally it
        names the field instead, there being no single season to cite."""
        if self.scope == SCOPE_INDIVIDUAL_NATIONAL:
            title = {1: "Top Tipper Nationwide", 2: "Second Nationwide", 3: "Third Nationwide"}[self.place]
            return f"{title} · {self.year} {self.series}"
        return f"{self.year} {self.series} {self.place_label}"

    @property
    def accent(self) -> str:
        if self.series in ACCENTS:
            return ACCENTS[self.series]
        from catalog.models import Series

        return accent_for(Series.objects.filter(name=self.series).first() or self.series)

    @property
    def closed_label(self) -> str:
        return timezone.localtime(self.closed_on).strftime("%-d %B %Y")

    def filename(self, ext: str) -> str:
        import re

        slug = re.sub(r"[^a-z0-9]+", "-", self.winner.lower()).strip("-") or "champion"
        tail = "-sample" if self.sample else ""
        place = {1: "champion", 2: "runner-up", 3: "third"}[self.place]
        return f"goodtip-{self.year}-{self.series.lower()}-{place}-{slug}{tail}.{ext}"

    @property
    def footer_line(self) -> str:
        if self.sample:
            return "SAMPLE  ·  SEASON IN PROGRESS"
        return f"SEASON CLOSED {self.closed_label.upper()}  ·  {self.last_round_label.upper()}"


def placegetters(org, series, group=None) -> list[Certificate]:
    """The top three of ``series`` in ``org`` (or one of its groups), one
    Certificate each. Empty until the season is final (§4).

    Uses that board's own ladder with the tiebreakers already specified; anyone
    still level after all of them shares the place and gets their own
    certificate (§2). Nobody places on zero points.
    """
    from tipping.services import leaderboard_for_org

    state = season_state(org, series)
    if not state.final:
        return []
    board = leaderboard_for_org(org, series=series, group=group)
    if group is not None and sum(1 for u in board if u.points or u.tips_total) < MIN_GROUP_FIELD:
        return []
    year = org.season.year if org.season_id else timezone.localtime(state.closed_on).year
    return [
        Certificate(
            org_name=f"{group.name} · {org.name}" if group else org.name,
            winner=(u.display_name or u.email.split("@")[0]),
            series=series.name,
            year=year,
            closed_on=state.closed_on,
            last_round_label=state.last_round_label,
            user_id=u.id,
            place=u.rank,
            group_name=group.name if group else "",
        )
        for u in board if (getattr(u, "rank", 9) or 9) <= 3 and (u.points or 0) > 0
    ]


def champions(org, series) -> list[Certificate]:
    """Every season champion of ``series`` in ``org``: first place only."""
    return [c for c in placegetters(org, series) if c.place == 1]


def sample_certificate(org, series, viewer) -> Certificate:
    """A preview of ``series``'s certificate while its season is still going.

    It names the person asking for it, with their own profile photo (client,
    13 Oct 2026: "it should have my name and the image that I have as a
    profile") — it used to name whoever led the board, which read as somebody
    else's data. Never a champion: it carries ``sample``.
    """
    return Certificate(
        org_name=org.name,
        winner=(viewer.display_name or viewer.email.split("@")[0]),
        series=series.name,
        year=org.season.year if org.season_id else timezone.localtime().year,
        closed_on=timezone.now(),
        last_round_label="Grand Final",
        user_id=viewer.id,
        sample=True,
    )


# ---------------------------------------------------------------------------
# Beyond one organisation (client, 12 Oct 2026): "if my organisation is the
# best... if it's me... irrespective of the type of organisation... we should
# also get a certificate". Three more scopes on top of the per-org champion
# above — an organisation against its own type, an organisation against
# every organisation, and a person against every organisation's tippers.
#
# CONSENT. Comparing one organisation's numbers against another's is exactly
# what the Good List and the national/industry ladders already do, and both
# only ever include an organisation that opted in — ``is_public_listed``. The
# same gate applies here: an organisation that has not opted into being
# compared does not get pulled into a comparison just because a certificate
# asked for one.
#
# "FINAL", AT THIS SCOPE. Organisations do not all run the same fixtures on
# the same clock (``national_ladder`` scopes every org to its OWN season for
# the same reason) — so there is no single grand final to wait for. Instead:
# every consenting organisation that runs this competition must have reached
# ITS OWN final and locked state (season_state() again, unchanged) before a
# wider winner is named, the same way the per-org certificate refuses to
# speculate mid-season. Fewer than two such organisations, or too few
# consenting organisations overall (the credibility floor the ladder itself
# uses), and nothing is named — a "winner" of a field of one is not a claim
# worth printing.
# ---------------------------------------------------------------------------

def _consenting_orgs_for(series):
    """Consenting organisations that actually run ``series``."""
    from orgs.models import Organisation

    qs = Organisation.objects.filter(is_public_listed=True).select_related("organisation_type", "season")
    return [o for o in qs if o.season_id and series in competitions_for(o)]


def _scope_is_final(orgs, series) -> bool:
    from .national_ladder import board_is_live

    if len(orgs) < 2 or not board_is_live():
        return False
    return all(season_state(o, series).final for o in orgs)


def national_top_three(org, series) -> list[Certificate]:
    """The three people with the most points for ``series`` across every
    consenting organisation, as far as ``org`` is concerned: only those who
    tipped for it. An organisation celebrates its own, not a stranger who
    happens to be in first."""
    from django.db.models import Sum, Value
    from django.db.models.functions import Coalesce

    from accounts.models import User

    from .models import Tip

    if not org.is_public_listed or org.organisation_type_id is None or not org.season_id:
        return []
    pool = _consenting_orgs_for(series)
    if org.id not in {o.id for o in pool} or not _scope_is_final(pool, series):
        return []
    year = org.season.year
    rows = list(
        Tip.objects.filter(
            org_id__in=[o.id for o in pool], group__isnull=True,
            match__round__series=series, match__round__competition__season__year=year,
            is_correct__isnull=False,
        ).values("user").annotate(points=Coalesce(Sum("points_awarded"), Value(0)))
        .filter(points__gt=0).order_by("-points", "user")[:3]
    )
    state = season_state(org, series)
    out = []
    for place, row in enumerate(rows, start=1):
        if not Tip.objects.filter(user_id=row["user"], org=org).exists():
            continue
        person = User.objects.get(id=row["user"])
        out.append(Certificate(
            org_name="GoodTip",
            winner=(person.display_name or person.email.split("@")[0]),
            series=series.name,
            year=year,
            closed_on=state.closed_on,
            last_round_label=state.last_round_label,
            user_id=person.id,
            scope=SCOPE_INDIVIDUAL_NATIONAL,
            place=place,
        ))
    return out


def national_individual_champion(org, series) -> Certificate | None:
    """First place of ``national_top_three``, or ``None``."""
    return next((c for c in national_top_three(org, series) if c.place == 1), None)


def certificate_progress(user, org) -> list[dict]:
    """Per competition, how ``user`` stands against a certificate: where they
    are and what it would take while the season runs, and what they can
    download once it has ended."""
    from tipping.services import leaderboard_for_org

    earned = member_certificates(user, org)
    out = []
    for series in competitions_for(org):
        board = [u for u in leaderboard_for_org(org, series=series) if u.points or u.tips_total]
        me = next((u for u in board if u.id == user.id), None)
        podium = [u for u in board if u.rank <= 3 and u.points > 0]
        place = me.rank if me is not None and me in podium else None
        out.append({
            "series": series,
            "final": season_state(org, series).final,
            "rank": me.rank if me is not None else None,
            "of": len(board),
            "place": place,
            "to_top3": (podium[-1].points - me.points + 1
                        if me is not None and place is None and len(podium) >= 3 else None),
            "certificates": [c for c in earned if c["cert"].series == series.name],
        })
    return out


def member_certificates(user, org) -> list[dict]:
    """Every certificate ``user`` can download from ``org`` right now, for the
    leaderboard: their organisation's, each group's, and the national one."""
    with remember_season_states():
        return _member_certificates(user, org)


def _member_certificates(user, org) -> list[dict]:
    from orgs.models import Group, GroupMember

    groups = list(Group.objects.filter(
        id__in=GroupMember.objects.filter(user=user, group__org=org).values("group_id")))
    out = []
    for series in competitions_for(org):
        # SPEED (8 Dec 2026). Nothing in a competition can be downloaded until
        # this organisation's season in it is final: placegetters() returns []
        # otherwise, and national_top_three() needs every organisation in its
        # pool final, this one included. Asking once here skips the per-group
        # boards and the national pool scan — which alone walked every public
        # organisation's competitions — for every season still in progress.
        # On staging that was most of the leaderboard's 855 queries.
        if not season_state(org, series).final:
            continue
        for group in [None, *groups]:
            for cert in placegetters(org, series, group=group):
                if cert.user_id == user.id:
                    out.append({"cert": cert, "where": group.name if group else org.name, "group": group})
        for cert in national_top_three(org, series):
            if cert.user_id == user.id:
                out.append({"cert": cert, "where": "GoodTip nationwide", "national": True})
    return out


# ---------------------------------------------------------------------------
# Drawing: the client's artwork, with this certificate's photo and words in it
# ---------------------------------------------------------------------------

#: The artwork's own size, in which every position below is measured.
ART_W, ART_H = 1672, 941
#: Output is the artwork ×1.5 (2508×1412): crisp type for a print and a post.
SCALE = 1.5

_assets = {}
_assets_lock = threading.Lock()


def _asset(name):
    """The artwork, opened once per process and shared.

    THREAD-SAFE (13 Nov 2026). The image used to go into the cache straight
    from Image.open() and only then be load()ed, so a second request rendering
    a certificate at the same moment picked up a half-read file and failed
    ("unrecognized data stream", or an AssertionError inside PIL) — the page
    of certificates renders two at once. It is now read completely under a
    lock and only then published; every caller converts/resizes it, which
    returns a new image and never writes to the shared one.
    """
    img = _assets.get(name)
    if img is not None:
        return img
    from PIL import Image

    with _assets_lock:
        img = _assets.get(name)
        if img is None:
            img = Image.open(os.path.join(ASSET_DIR, name))
            img.load()
            _assets[name] = img
    return img


def _font(key, size):
    from PIL import ImageFont

    return ImageFont.truetype(os.path.join(FONT_DIR, FONTS[key]), max(1, int(size)))


def _tracked_w(font, text, tracking):
    return sum(font.getlength(ch) for ch in text) + tracking * max(0, len(text) - 1)


def _tracked(draw, x, y, text, font, fill, tracking):
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill)
        x += font.getlength(ch) + tracking


def _fit_tracked(text, key, size, ratio, max_w):
    """A tracked line at the artwork's size, made smaller only if it would
    run past ``max_w`` (a long organisation or a scope headline)."""
    while size > 8:
        f = _font(key, size)
        if _tracked_w(f, text, size * ratio) <= max_w:
            return f, size * ratio
        size -= 1
    return _font(key, size), size * ratio


def _gradient_text(img, xy, text, font, top, bottom):
    """``text`` filled top-to-bottom from ``top`` to ``bottom``, with the soft
    drop shadow the artwork's name has."""
    from PIL import Image, ImageDraw, ImageFilter

    m = Image.new("L", img.size, 0)
    ImageDraw.Draw(m).text(xy, text, font=font, fill=255)
    shadow = m.filter(ImageFilter.GaussianBlur(9 * SCALE / 1.5))
    img.paste((0, 0, 0), (0, int(6 * SCALE)), shadow.point(lambda v: int(v * 0.55)))
    l, t, r, b = font.getbbox(text)
    y0, y1 = int(xy[1] + t), int(xy[1] + b)
    grad = Image.new("RGB", img.size, top)
    g = ImageDraw.Draw(grad)
    for y in range(y0, y1 + 1):
        f = (y - y0) / max(1, y1 - y0)
        g.line([(0, y), (img.size[0], y)], fill=tuple(int(top[k] + (bottom[k] - top[k]) * f) for k in range(3)))
    img.paste(grad, (0, 0), m)


def _load_photo(photo_field):
    """Opens a champion's photo field (``ChampionPhoto.image``,
    ``User.avatar`` or ``Organisation.logo``) whatever the storage backend.
    ``None`` for no photo, or a file Pillow can't read as an image."""
    from PIL import Image, ImageOps

    if not photo_field:
        return None
    try:
        photo_field.open("rb")
        data = photo_field.read()
    except Exception:  # noqa: BLE001 — storage hiccup; fall back to initials
        return None
    finally:
        try:
            photo_field.close()
        except Exception:  # noqa: BLE001
            pass
    try:
        photo = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    except Exception:  # noqa: BLE001 — not an image Pillow can read
        return None
    return _trim_bars(photo)


def _trim_bars(photo):
    """Cut away the solid bars a phone or editor padded a picture with — a
    profile photo letterboxed in black filled the top of the frame with it."""
    from PIL import Image, ImageChops

    edge = Image.new("RGB", photo.size, photo.getpixel((0, 0)))
    box = ImageChops.difference(photo, edge).convert("L").point(lambda v: 255 if v > 24 else 0).getbbox()
    if box and (box[2] - box[0]) * (box[3] - box[1]) >= 0.3 * photo.size[0] * photo.size[1]:
        return photo.crop(box)
    return photo


def _scene(cert: "Certificate", photo=None):
    """The certificate as an image: the artwork, the photo in its frame, and
    this certificate's own words and trophy stacked down the right."""
    from PIL import Image, ImageDraw, ImageOps

    s = SCALE
    W, H = int(ART_W * s), int(ART_H * s)
    img = _asset("champion_template.png").convert("RGB").resize((W, H), Image.LANCZOS)
    mask = _asset("champion_photo_mask.png").resize((W, H), Image.LANCZOS)
    box = mask.getbbox()

    if photo is not None:
        fitted = ImageOps.fit(photo, (box[2] - box[0], box[3] - box[1]), Image.LANCZOS, centering=(0.5, 0.3))
        layer = Image.new("RGB", (W, H))
        layer.paste(fitted, box[:2])
        img.paste(layer, (0, 0), mask)
    else:
        initials = "".join(w[0] for w in cert.winner.split()[:2]).upper() or "?"
        f = _font("initials", 190 * s)
        d = ImageDraw.Draw(img)
        d.text((380 * s, 440 * s), initials, font=f, fill=(198, 247, 70), anchor="mm")
    outline = _asset("champion_frame_outline.png").resize((W, H), Image.LANCZOS)
    img.paste(outline, (0, 0), outline)

    d = ImageDraw.Draw(img)
    # One centred stack down the right (client, 13 Oct 2026): the GOODTIP
    # wordmark on top, the competition pill, SEASON CHAMPION, the trophy, then
    # the name on one line in capitals, the rule, headline and organisation.
    cx = 1195 * s
    lime_rule = (148, 206, 62)

    def centred(text, font, cap_bottom, fill, tracking):
        x = cx - _tracked_w(font, text, tracking) / 2
        _tracked(d, x, cap_bottom * s - font.getbbox("H")[3], text, font, fill, tracking)

    mark_f = _font("name", 50 * s)
    good, tip = "GOOD", "TIP."
    mw = mark_f.getlength(good) + mark_f.getlength(tip)
    mx, my = cx - mw / 2, 82 * s - mark_f.getbbox("H")[3]
    d.text((mx, my), good, font=mark_f, fill=(255, 255, 255))
    d.text((mx + mark_f.getlength(good), my), tip, font=mark_f, fill=(190, 246, 60))

    pill_f = _font("pill", 29 * s)
    label = f"{cert.series} \u00b7 {cert.year}"
    pw, ph = pill_f.getlength(label) + 90 * s, 50 * s
    top = 112 * s
    left, right = cx - pw / 2, cx + pw / 2
    rule_y = top + ph / 2
    d.line([(cx - 300 * s, rule_y), (left - 22 * s, rule_y)], fill=lime_rule, width=max(2, int(2 * s)))
    d.line([(right + 22 * s, rule_y), (cx + 300 * s, rule_y)], fill=lime_rule, width=max(2, int(2 * s)))
    d.rounded_rectangle([left, top, right, top + ph], radius=ph / 2, fill=(194, 250, 72))
    d.text((cx, rule_y), label, font=pill_f, fill=(9, 40, 22), anchor="mm")

    label_f = _font("text_b", 32 * s)
    # The place actually earned (12 Nov 2026: second place was printing
    # SEASON CHAMPION). Same design for 1st, 2nd and 3rd; the words say which.
    if cert.scope == SCOPE_INDIVIDUAL_NATIONAL:
        place_words = {1: "TOP TIPPER NATIONWIDE", 2: "SECOND NATIONWIDE", 3: "THIRD NATIONWIDE"}.get(cert.place, "TOP TIPPER NATIONWIDE")
    else:
        place_words = cert.place_label.upper()
    centred(place_words, label_f, 222, (255, 255, 255), 0.42 * 32 * s)

    trophy = _asset("champion_trophy.png")
    tw, th = int(trophy.size[0] * 0.92 * s), int(trophy.size[1] * 0.92 * s)
    trophy = trophy.resize((tw, th), Image.LANCZOS)
    img.paste(trophy, (int(cx - tw / 2), int(242 * s)), trophy)

    # The name on one line, in capitals: first name white, the rest lime.
    parts = cert.winner.upper().split(None, 1)
    first, rest = (parts[0], parts[1]) if len(parts) == 2 else (parts[0] if parts else "", "")
    size = 92
    while size > 36:
        name_f = _font("name", size * s)
        space = name_f.getlength(" ") if rest else 0
        total = name_f.getlength(first) + space + (name_f.getlength(rest) if rest else 0)
        if total <= 820 * s:
            break
        size -= 2
    # Centred in the gap between trophy and rule, so a long name set smaller
    # doesn't float away from the trophy.
    cap_t, cap_b = name_f.getbbox("H")[1], name_f.getbbox("H")[3]
    y = 494 * s - (cap_b - cap_t) / 2 - cap_t
    x = cx - total / 2
    _gradient_text(img, (x, y), first, name_f, (255, 255, 255), (206, 214, 210))
    if rest:
        _gradient_text(img, (x + name_f.getlength(first) + space, y), rest, name_f, (236, 255, 178), (168, 228, 48))
    d = ImageDraw.Draw(img)

    dy, half, dm = 562 * s, 310 * s, 8 * s
    d.line([(cx - half, dy), (cx - dm - 10 * s, dy)], fill=lime_rule, width=max(2, int(2 * s)))
    d.line([(cx + dm + 10 * s, dy), (cx + half, dy)], fill=lime_rule, width=max(2, int(2 * s)))
    d.polygon([(cx, dy - dm), (cx + dm, dy), (cx, dy + dm), (cx - dm, dy)], fill=(5, 30, 20), outline=(190, 246, 60), width=max(2, int(2 * s)))

    head = cert.headline.upper()
    hf, htr = _fit_tracked(head, "text_b", 28 * s, 0.29, 800 * s)
    centred(head, hf, 612, (255, 255, 255), htr)
    org = cert.org_name.upper()
    of, otr = _fit_tracked(org, "text", 21 * s, 0.21, 800 * s)
    centred(org, of, 656, (178, 192, 184), otr)

    # The status line along the foot.
    status = cert.footer_line.replace("  ·  ", " • ")
    ff, ftr = _fit_tracked(status, "text", 16 * s, 0.21, 640 * s)
    _tracked(d, 122 * s, 866 * s - ff.getbbox("H")[3], status, ff, (232, 238, 234), ftr)
    return img


# ---------------------------------------------------------------------------
# The two exports (§5): a landscape PNG, and the same picture as a PDF page
# ---------------------------------------------------------------------------

def render_png(cert: Certificate, photo_field=None) -> bytes:
    # compress_level 6, not optimize=True: optimize spent ~5s squeezing out
    # 5% (client, 17 Nov 2026: "I need it to be as fast as possible").
    out = io.BytesIO()
    _scene(cert, _load_photo(photo_field)).save(out, "PNG", compress_level=6)
    return out.getvalue()


def render_preview(cert: Certificate, photo_field=None) -> bytes:
    """The picture shown on a page: the same drawing as a 1400px JPEG, about
    a twentieth of the PNG's weight, so it appears at once. Downloads stay
    the full-size PNG and PDF."""
    out = io.BytesIO()
    img = _scene(cert, _load_photo(photo_field)).convert("RGB")
    img.thumbnail((1400, 1400))
    img.save(out, "JPEG", quality=86, optimize=True, progressive=True)
    return out.getvalue()


#: Bump when the artwork or the drawing changes, so every cached file redraws.
DRAWING_VERSION = "2026-11-17"


def _cache_key(cert: Certificate, photo_field, kind: str) -> str:
    import hashlib
    from dataclasses import asdict

    parts = {k: str(v) for k, v in asdict(cert).items()}
    photo = ""
    if photo_field:
        name = getattr(photo_field, "name", "") or ""
        try:
            stamp = photo_field.storage.get_modified_time(name).timestamp() if name else ""
        except Exception:  # noqa: BLE001 — a missing file just means no stamp
            stamp = ""
        photo = f"{name}@{stamp}"
    raw = f"{DRAWING_VERSION}|{kind}|{sorted(parts.items())}|{photo}"
    return "cert:" + hashlib.sha1(raw.encode()).hexdigest()


def cached_file(cert: Certificate, photo_field, kind: str) -> bytes:
    """``kind`` is "png", "pdf" or "preview": drawn once, then served from
    the certs cache (settings.CACHES)."""
    from django.core.cache import caches

    store = caches["certs"]
    key = _cache_key(cert, photo_field, kind)
    body = store.get(key)
    if body is None:
        body = {"png": render_png, "pdf": render_pdf, "preview": render_preview}[kind](cert, photo_field)
        store.set(key, body)
    return body


def render_pdf(cert: Certificate, photo_field=None) -> bytes:
    """The PNG on a page cut to its own shape — A4 wide, no white border."""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    pw = landscape(A4)[0]
    ph = pw * ART_H / ART_W
    img_buf = io.BytesIO()
    _scene(cert, _load_photo(photo_field)).save(img_buf, "PNG")
    img_buf.seek(0)
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=(pw, ph))
    c.setTitle(f"{cert.headline} — {cert.winner}")
    c.setAuthor("GoodTip")
    c.drawImage(ImageReader(img_buf), 0, 0, width=pw, height=ph)
    c.showPage()
    c.save()
    return out.getvalue()


def competition_cards(org, user=None) -> list[dict]:
    """One card per competition for the certificate lists (client, 17 Nov
    2026: the super admin's look, a card per sport, opening that sport alone).

    For the admin (``user`` None): finished seasons first, each with its
    champion. For a member: the competitions they tip most first, each with
    where they stand and whether a certificate is theirs."""
    from django.db.models import Count

    from tipping.services import leaderboard_for_org

    from .models import Tip

    tips = {}
    if user is not None:
        tips = dict(
            Tip.objects.filter(user=user, org=org).values_list("match__round__series_id")
            .annotate(n=Count("id")).values_list("match__round__series_id", "n")
        )
    cards = []
    for series in competitions_for(org):
        state = season_state(org, series)
        podium = placegetters(org, series) if state.final else []
        card = {
            "series": series, "state": state, "colour": series.colour or accent_for(series),
            "champions": [c.winner for c in podium if c.place == 1],
            "tips": tips.get(series.id, 0),
        }
        if user is not None:
            board = [u for u in leaderboard_for_org(org, series=series) if u.points or u.tips_total]
            me = next((u for u in board if u.id == user.id), None)
            card.update({
                "rank": me.rank if me else None, "of": len(board), "points": me.points if me else 0,
                "won": next((c.place for c in podium if c.user_id == user.id), None),
                "top3": bool(me and me.rank <= 3 and me.points > 0),
            })
        cards.append(card)
    if user is not None:
        cards.sort(key=lambda c: (-c["tips"], c["series"].name.lower()))
    else:
        cards.sort(key=lambda c: (not c["state"].final, c["series"].name.lower()))
    return cards
