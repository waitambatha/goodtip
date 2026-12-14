from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.functional import cached_property


class Team(models.Model):
    name = models.CharField(max_length=100)
    slug = models.CharField(max_length=100)
    series = models.ForeignKey("catalog.Series", on_delete=models.PROTECT, related_name="teams")
    external_id = models.CharField(max_length=100, blank=True)
    # Real club logo. Uploaded files win; otherwise the crest template tag
    # falls back to a bundled static file (static/img/teams/<slug>.png) and
    # finally to the generated monogram badge.
    logo = models.ImageField(upload_to="team_logos/", blank=True, null=True)
    # The badge the feed publishes (ESPN's, for the sports added 27 Oct 2026),
    # used when nothing has been uploaded — clubs from twenty leagues would
    # otherwise all be monograms.
    logo_url = models.URLField(max_length=300, blank=True)

    class Meta:
        unique_together = ("slug", "series")
        ordering = ["series", "name"]

    def __str__(self):
        return f"{self.name} [{self.series}]"


class Round(models.Model):
    STATUS_CHOICES = [
        ("upcoming", "Upcoming"),
        ("open", "Open"),
        ("locked", "Locked"),
        ("complete", "Complete"),
    ]

    # Match type drives the score weighting (Ambrose Hierarchy brief, slide 6):
    # regular rounds are the baseline; finals raise the stakes; State of Origin is
    # the prestige event worth the most.
    STAGE_REGULAR = "regular"
    STAGE_FINALS = "finals"
    STAGE_ORIGIN = "origin"
    STAGE_CHOICES = [
        (STAGE_REGULAR, "Regular round"),
        (STAGE_FINALS, "Finals"),
        (STAGE_ORIGIN, "State of Origin"),
    ]
    POINTS_PER_STAGE = {
        STAGE_REGULAR: 1,
        STAGE_FINALS: 2,
        STAGE_ORIGIN: 4,
    }
    # What a DRAWN match pays, per stage (Scoring & Tiebreaker Addendum rev 3,
    # §1). A draw is worth nothing in a regular round or a final; State of
    # Origin alone pays half, because the addendum scores it "4 pts / 2 pts
    # draw".
    #
    # Finals draws are listed in the addendum as unspecified — both codes
    # resolve finals with extra time or golden point rather than ending level,
    # so the case is expected never to arise. Nothing is paid until somebody
    # confirms otherwise, which is the correction-safe direction: awarding
    # points that a ruling later removes is far worse than awarding them late.
    DRAW_POINTS_PER_STAGE = {
        STAGE_REGULAR: 0,
        STAGE_FINALS: 0,
        STAGE_ORIGIN: 2,
    }

    org = models.ForeignKey("orgs.Organisation", on_delete=models.CASCADE, related_name="rounds")
    round_number = models.IntegerField()
    # The competition this round is tipped under (deck: fixtures keyed to a
    # competition_id). The series says whether it's the men's/women's/Origin slate.
    competition = models.ForeignKey(
        "catalog.Competition", on_delete=models.PROTECT, related_name="rounds", null=True, blank=True
    )
    series = models.ForeignKey("catalog.Series", on_delete=models.PROTECT, related_name="rounds")
    stage = models.CharField(max_length=10, choices=STAGE_CHOICES, default=STAGE_REGULAR)
    lockout_at = models.DateTimeField()
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="upcoming")
    # Set when the "how your tips went" emails go out for this round, so the
    # scheduled job can't mail everyone twice.
    results_email_sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-round_number"]
        unique_together = ("org", "round_number", "series")

    def __str__(self):
        return f"Round {self.round_number} [{self.series}] — {self.org.name}"

    @cached_property
    def label(self) -> str:
        """What a member calls this round: "Round 12", "Finals Week 1",
        "Origin Game 2".

        The feeds number finals on past the regular season (NRL 2026's first
        final is round 28), and "Round 28" reads as a round nobody has heard
        of. The week is counted from this league's own finals rounds, so it
        needs no season shape hardcoded and costs a query only for a final.
        """
        if self.stage == self.STAGE_ORIGIN:
            return f"Origin Game {self.round_number}"
        if self.stage == self.STAGE_FINALS:
            week = Round.objects.filter(
                org_id=self.org_id, series_id=self.series_id,
                stage=self.STAGE_FINALS, round_number__lte=self.round_number,
            ).count()
            return f"Finals Week {week or 1}"
        return f"Round {self.round_number}"

    @property
    def points_per_correct(self) -> int:
        """Points awarded for each correct tip in this round (1 / 2 / 4)."""
        return self.POINTS_PER_STAGE.get(self.stage, 1)

    @property
    def points_per_draw(self) -> int:
        """Points every tipper gets when a match in this round is drawn.

        Nobody picked correctly — there is no winner to have picked — so this
        is not a reward for being right. It is the addendum's rule that an
        Origin draw still pays half, on the reasoning that three games a series
        are too scarce to have one of them count for nothing.
        """
        return self.DRAW_POINTS_PER_STAGE.get(self.stage, 0)

    @property
    def is_locked(self) -> bool:
        return self.status in ("locked", "complete") or timezone.now() >= self.lockout_at

    @property
    def has_open_matches(self) -> bool:
        """Any fixture in this round that has not kicked off yet.

        The distinction that matters once tipping is per-match: `is_locked` asks
        whether the round's first game has started, which says nothing about
        whether there is still something to tip. A Thursday-night opener locks
        the round while Saturday and Sunday are wide open.
        """
        if self.status == "complete":
            return False
        return self.matches.filter(kickoff_at__gt=timezone.now()).exists()

    @property
    def effective_status(self) -> str:
        if self.status == "complete":
            return "complete"
        if self.is_locked:
            return "locked"
        if self.status == "upcoming" and timezone.now() < self.lockout_at:
            return "open"
        return self.status


class Match(models.Model):
    RESULT_CHOICES = [("home", "Home"), ("away", "Away"), ("draw", "Draw")]

    # Live state, refreshed by the data_sync live poller. Kept separate from
    # ``result``: result is the graded outcome that scores tips and must not
    # move once set, while these fields churn every few minutes during play.
    STATUS_SCHEDULED = "scheduled"
    STATUS_LIVE = "live"
    STATUS_COMPLETE = "complete"
    STATUS_POSTPONED = "postponed"
    STATUS_CHOICES = [
        (STATUS_SCHEDULED, "Scheduled"),
        (STATUS_LIVE, "In play"),
        (STATUS_COMPLETE, "Complete"),
        (STATUS_POSTPONED, "Postponed"),
    ]

    round = models.ForeignKey(Round, on_delete=models.CASCADE, related_name="matches")
    home_team = models.ForeignKey(Team, on_delete=models.PROTECT, related_name="home_matches")
    away_team = models.ForeignKey(Team, on_delete=models.PROTECT, related_name="away_matches")
    kickoff_at = models.DateTimeField()
    venue = models.CharField(max_length=200, blank=True)
    # Split out so "where is this being played" can be shown as a place, not
    # just a ground name that only locals recognise.
    venue_city = models.CharField(max_length=100, blank=True)
    result = models.CharField(max_length=10, choices=RESULT_CHOICES, null=True, blank=True)
    home_score = models.IntegerField(null=True, blank=True)
    away_score = models.IntegerField(null=True, blank=True)
    external_id = models.CharField(max_length=100, blank=True)

    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=STATUS_SCHEDULED)
    # Free text from the feed: "Q3", "Half Time", "2nd Half", "Full Time".
    period = models.CharField(max_length=32, blank=True)
    # Clock within the period as the feed words it: "12:45", "66'".
    clock = models.CharField(max_length=16, blank=True)
    # 0–100. Squiggle reports this directly; other feeds can derive it.
    progress = models.PositiveSmallIntegerField(default=0)
    live_updated_at = models.DateTimeField(null=True, blank=True)
    # When this fixture first reached GoodTip. A game that arrived AFTER it
    # kicked off — a competition added part-way through a season — was never
    # tippable by anyone, so it gets no missed-tip default (see
    # tipping.services._fill_missed_tips). Null on rows from before 27 Oct
    # 2026, which keep the old behaviour.
    created_at = models.DateTimeField(auto_now_add=True, null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["round", "external_id"], condition=~models.Q(external_id=""),
                name="uniq_match_external_per_round",
            ),
        ]
        ordering = ["kickoff_at"]
        # Django pluralises by adding an "s", which makes this table "Matchs"
        # wherever the admin names it — the rail, the hub card, the breadcrumb
        # and the delete confirmation.
        verbose_name_plural = "matches"
        indexes = [
            # The live poller and the My Tips filters both slice on these.
            models.Index(fields=["status", "kickoff_at"]),
        ]

    def __str__(self):
        return f"{self.home_team.name} v {self.away_team.name}"

    @property
    def is_locked(self) -> bool:
        return timezone.now() >= self.kickoff_at

    #: Slack before a fixture counts as having arrived late: a draw that lands
    #: a few minutes before or after the first bounce (a slow sync) was still
    #: in front of members in time to matter.
    LATE_ARRIVAL_GRACE = timedelta(hours=1)

    @property
    def arrived_after_kickoff(self) -> bool:
        """Never tippable: it reached GoodTip well after the game had started."""
        return bool(self.created_at and self.created_at > self.kickoff_at + self.LATE_ARRIVAL_GRACE)

    @property
    def is_open(self) -> bool:
        """Still tippable. The positive form of is_locked, for templates.

        Django templates have no `not`, so a card that wanted "editable while
        unlocked" was reaching for `is_locked|yesno:",True"` — correct, and
        unreadable. The negation belongs here where it can be named.
        """
        return not self.is_locked

    @property
    def has_result(self) -> bool:
        return self.result is not None

    # Longest a match is presumed to still be in progress once it has started,
    # for fixtures the live poller has never reached. Covers a long AFL game
    # plus a delay; past it, an ungraded match is over rather than in play.
    ASSUMED_MAX_DURATION = timedelta(hours=4)

    # How long a match flagged in-play may go without the feed changing
    # anything about it before we stop believing the flag.
    #
    # ``live_updated_at`` is stamped only when a value actually MOVED (see
    # data_sync.services.sync_live), so this measures "the feed has had nothing
    # new to say", not "the poller has not run". During play that is a matter
    # of a poll or two: the NRL feed's game clock changes every tick, and AFL
    # scores and periods move often enough. The longest legitimate silence is a
    # main break, so the threshold sits well clear of one.
    LIVE_STALE_AFTER = timedelta(minutes=45)

    @property
    def live_has_lapsed(self) -> bool:
        """True when a match still flagged in-play cannot still be in play.

        CLIENT, 19 SEP 2026: "it still says it going ... I've seen it stuck on
        75 minutes". Correct, and nothing in the app disbelieved it. ``status``
        is whatever the feed last said, and the feed stops saying anything the
        moment it drops a finished fixture from its live list — or the moment
        a scrape fails, or the poller is not running. There was no rule that a
        game cannot still be at 75 minutes three hours later, so the badge sat
        there pulsing for the rest of the night.

        Two ways to know better, neither of which needs the feed's help:

          * nothing has moved for ``LIVE_STALE_AFTER``. A live game is a stream
            of small changes; silence that long means the stream has stopped.
          * it kicked off longer ago than any match runs. A backstop for a row
            that was flagged live and never stamped at all.

        Only ever turns a match OFF live. A match the feed is still reporting
        on is never second-guessed.
        """
        now = timezone.now()
        if now - self.kickoff_at > self.ASSUMED_MAX_DURATION:
            return True
        last = self.live_updated_at
        return last is not None and now - last > self.LIVE_STALE_AFTER

    @property
    def tip_choices(self):
        """(value, label) for every side that can be tipped here, in order —
        a draw only where the sport counts one (Sport.draw_tips)."""
        out = [("home", self.home_team.name)]
        if self.round.series.sport.draw_tips:
            out.append(("draw", "Draw"))
        out.append(("away", self.away_team.name))
        return out

    @property
    def phase(self) -> str:
        """Which bucket this match belongs in: upcoming / live / complete.

        Derived rather than read straight off ``status`` so the My Tips filters
        still sort correctly for matches the live poller has never touched.
        Two cases it has to get right without any feed data: a fixture that
        kicked off minutes ago is live, and one that kicked off last month is
        finished — not still running.

        A third, added Sep 2026: a fixture the feed flagged live and then went
        quiet on. See ``live_has_lapsed``. Deriving it here rather than only
        sweeping the database means every stuck row in the app reads correctly
        from the next page load, with no job having to run first.
        """
        if self.status == self.STATUS_COMPLETE or self.result is not None:
            return "complete"
        if self.status == self.STATUS_POSTPONED:
            return "upcoming"
        if self.status == self.STATUS_LIVE:
            return "complete" if self.live_has_lapsed else "live"
        if not self.is_locked:
            return "upcoming"
        started_ago = timezone.now() - self.kickoff_at
        return "live" if started_ago <= self.ASSUMED_MAX_DURATION else "complete"

    @property
    def is_live(self) -> bool:
        return self.phase == "live"

    @property
    def live_label(self) -> str:
        """The betting-board style clock: "Q3 12:45", "66'", "Half Time"."""
        if not self.is_live:
            # A frozen clock is the whole complaint. Nothing that is not
            # actually in play gets to print a minute.
            return ""
        parts = [p for p in (self.period, self.clock) if p]
        if parts:
            return " ".join(parts)
        return "In play"

    @property
    def done_label(self) -> str:
        """What the badge on a finished match says, beside its score.

        A graded match wears the feed's own word for it ("Full Time"). One that
        is finished only because the clock ran out on its live flag has not
        been graded, and the score beside it was read mid-game — so it says
        exactly that rather than stamping "Final" on a number that may not be
        the final one.
        """
        if self.result is not None:
            return self.period or "Final"
        return "Awaiting final score"

    @property
    def score_line(self) -> str:
        if self.home_score is None or self.away_score is None:
            return ""
        return f"{self.home_score}–{self.away_score}"

    @property
    def venue_label(self) -> str:
        # ESPN's venue name often already ends in its city ("Manuka Oval,
        # Canberra"); adding the city again read "Canberra, Canberra".
        if self.venue and self.venue_city:
            last = self.venue.rsplit(",", 1)[-1].strip().lower()
            if last == self.venue_city.strip().lower():
                return self.venue
            return f"{self.venue}, {self.venue_city}"
        return self.venue or self.venue_city or ""


class Tip(models.Model):
    # "draw" only where the sport allows it (Sport.draw_tips — football,
    # cricket); submit_tip refuses it everywhere else.
    SELECTION_CHOICES = [("home", "Home"), ("away", "Away"), ("draw", "Draw")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tips")
    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name="tips")
    org = models.ForeignKey("orgs.Organisation", on_delete=models.CASCADE, related_name="tips")
    # Which context this tip was made in. NULL means the organisation itself.
    #
    # A tip belongs to where it was made: tip from inside Marketing and it
    # scores on Marketing's ladder, tip from the organisation and it scores on
    # the organisation's. The same fixture can therefore carry two tips from
    # one person, and each screen shows only its own — going back to the
    # organisation shows what you tipped there, not what you tipped in the
    # group. The fixtures themselves are shared: a group reuses its
    # organisation's rounds and matches rather than duplicating them.
    group = models.ForeignKey(
        "orgs.Group", on_delete=models.CASCADE,
        related_name="tips", null=True, blank=True,
    )
    selection = models.CharField(max_length=10, choices=SELECTION_CHOICES)
    submitted_at = models.DateTimeField(auto_now=True)
    # Filled in by the system because the member did not tip before lock —
    # the away side, per the addendum's missed-tip default (§2). Flagged
    # rather than written silently: a score you did not choose has to be
    # distinguishable from one you did, both on screen and in any dispute
    # about how somebody's total was arrived at.
    is_auto = models.BooleanField(default=False)
    is_correct = models.BooleanField(null=True, blank=True)
    # Weighted score this tip earned once graded: round.points_per_correct if
    # correct, else 0. Stored so the leaderboard can Sum() instead of Count().
    points_awarded = models.PositiveIntegerField(default=0)

    class Meta:
        # Two constraints rather than one unique_together, because `group` is
        # nullable and Postgres treats every NULL as distinct from every other.
        # A single unique_together over (user, match, org, group) would enforce
        # nothing at all for organisation-level tips — the exact case that used
        # to be covered — and would do it silently.
        constraints = [
            models.UniqueConstraint(
                fields=["user", "match", "org", "group"],
                condition=models.Q(group__isnull=False),
                name="uniq_tip_per_group",
            ),
            models.UniqueConstraint(
                fields=["user", "match", "org"],
                condition=models.Q(group__isnull=True),
                name="uniq_tip_per_org",
            ),
        ]

    def __str__(self):
        return f"{self.user} → {self.selection} for {self.match}"

    @property
    def pick_name(self) -> str:
        """What was picked, in words: the team, or "Draw"."""
        if self.selection == "draw":
            return "Draw"
        m = self.match
        return m.home_team.name if self.selection == "home" else m.away_team.name

    @property
    def pick_text(self) -> str:
        """The pick as a sentence — "Swans to beat Cats", or "a draw, Arsenal v
        Chelsea" where the sport lets a draw be tipped."""
        m = self.match
        if self.selection == "draw":
            return f"a draw, {m.home_team.name} v {m.away_team.name}"
        mine, other = ((m.home_team, m.away_team) if self.selection == "home"
                       else (m.away_team, m.home_team))
        return f"{mine.name} to beat {other.name}"


class LadderEntry(models.Model):
    """One team's position on the competition ladder.

    Keyed to (series, season) rather than to an organisation. A ladder is a fact
    about the competition — Fremantle are top of the AFL whichever league you
    tip in — so unlike Round and Match it is stored once and read by everyone.
    That also means the sync fetches it once per competition per season instead
    of once per league.

    DERIVED, not fetched. Rank, points and percentage are computed from our own
    completed Match rows by ``data_sync.ladder``, under per-code rules (4 points
    a win and percentage in the AFL; 2 points a win, 2 for a bye and
    for-and-against in the NRL).

    It used to be fetched, and the comment here used to argue that recomputing
    locally would be a second implementation for no gain. That was wrong twice
    over: it made standings the only thing in the app that needed a third-party
    API, and the NRL had no ladder at all because nobody served one we could
    read. The arithmetic is a dozen lines and the results are already ours.

    Rebuilt wholesale, so a corrected score fixes the table on the next pass
    with no incremental-update state to drift.
    """

    series = models.ForeignKey("catalog.Series", on_delete=models.CASCADE, related_name="ladder_entries")
    season = models.ForeignKey("catalog.Season", on_delete=models.CASCADE, related_name="ladder_entries")
    team = models.ForeignKey("tipping.Team", on_delete=models.CASCADE, related_name="ladder_entries")

    rank = models.PositiveIntegerField()
    played = models.PositiveIntegerField(default=0)
    wins = models.PositiveIntegerField(default=0)
    losses = models.PositiveIntegerField(default=0)
    draws = models.PositiveIntegerField(default=0)
    # Byes are inferred from absence (a settled round with no fixture for this
    # team), and are worth 2 competition points in the NRL and none in the AFL.
    # Stored rather than folded into `points` so the inference is visible: if a
    # table looks wrong, this is the first column to check.
    byes = models.PositiveIntegerField(default=0)
    points = models.IntegerField(default=0)
    # AFL percentage is points-for/against x100 and runs well over 100, so this
    # is not a 0-100 value.
    percentage = models.FloatField(default=0)
    points_for = models.IntegerField(default=0)
    points_against = models.IntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["series", "rank"]
        unique_together = ("series", "season", "team")
        verbose_name_plural = "ladder entries"

    def __str__(self):
        return f"{self.rank}. {self.team.name} ({self.series} {self.season})"

    @property
    def played_check(self) -> int:
        """Wins+losses+draws. Should equal `played` on a derived table."""
        return self.wins + self.losses + self.draws


class LadderAdjustment(models.Model):
    """A points adjustment the results cannot account for.

    Salary-cap penalties, forfeits and administrative deductions are decisions
    by the governing body. They change the ladder without changing any score,
    so a table derived purely from results will read high for a penalised club
    until one of these is entered.

    Rare — a handful of times a decade — which is exactly why it is a manual
    row rather than something to scrape. Entering it takes a minute; building a
    collector for a tribunal ruling does not end.
    """

    series = models.ForeignKey("catalog.Series", on_delete=models.CASCADE, related_name="ladder_adjustments")
    season = models.ForeignKey("catalog.Season", on_delete=models.CASCADE, related_name="ladder_adjustments")
    team = models.ForeignKey("tipping.Team", on_delete=models.CASCADE, related_name="ladder_adjustments")
    # Negative for a deduction, which is what these almost always are.
    points = models.IntegerField(help_text="Negative to deduct, e.g. -12 for a salary-cap penalty.")
    reason = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["series", "team"]

    def __str__(self):
        return f"{self.team.name} {self.points:+d} ({self.reason})"


class ChampionPhoto(models.Model):
    """The champion's own photo on their certificate (client, 3 Oct 2026,
    extended 12 Oct 2026 to appear on the certificate itself rather than just
    beside it). By default the champion's profile photo is used; this is the
    one the org side chose instead — "if they want to change, they can enter
    their nice image". One per champion, per competition, per organisation."""

    org = models.ForeignKey("orgs.Organisation", on_delete=models.CASCADE, related_name="champion_photos")
    series = models.ForeignKey("catalog.Series", on_delete=models.CASCADE, related_name="+")
    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="champion_photos")
    image = models.ImageField(upload_to="certificate_photos/")
    uploaded_by = models.ForeignKey(
        "accounts.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("org", "series", "user")

    def __str__(self):
        return f"{self.user} · {self.series} · {self.org}"


class MatchStory(models.Model):
    """FINAL WHISTLE — GoodTip's AI write-up of one real game (client, 11 Nov
    2026: "the AI produces data for one ... like a tank that has water, it's
    just for the tap to be opened").

    One per real game, for every competition GoodTip follows, whether or not
    any organisation tips it: keyed on matchreader.HistoricalMatch, the
    library's one-row-per-game table. Written when the game is final (the
    jobs loop, generate_match_stories). Every organisation's and group's Wall
    shows the stories of the competitions it has, the moment it opens them;
    the conversation under a story belongs to each room on its own
    (orgs.WallPost.story).
    """
    game = models.OneToOneField("matchreader.HistoricalMatch", on_delete=models.CASCADE, related_name="story")
    # The facts: [{"minute","kind","player","side"}], [{"label","home","away","home_share"}], ...
    events = models.JSONField(default=list, blank=True)
    stats = models.JSONField(default=list, blank=True)
    leaders = models.JSONField(default=list, blank=True)
    raw = models.JSONField(default=dict, blank=True)
    periods = models.JSONField(default=dict, blank=True)
    venue = models.CharField(max_length=200, blank=True)
    attendance = models.PositiveIntegerField(null=True, blank=True)
    # Free photos of the two clubs (Wikimedia Commons), each with its credit.
    photos = models.JSONField(default=list, blank=True)
    # The write-up.
    headline = models.TextField(blank=True)
    sections = models.JSONField(default=list, blank=True)     # [[title, text], ...]
    question = models.TextField(blank=True)
    # When it goes up on the Walls: shortly after the final whistle.
    published_at = models.DateTimeField(db_index=True)
    written_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-published_at"]

    def __str__(self):
        return f"Match Recap: {self.game}"

    @property
    def title(self) -> str:
        """The result in one line — the story's headline, without the goal list
        the paragraphs below already tell."""
        first = (self.headline or "").split(". ")[0].rstrip(".")
        return first + "." if first else ""

    @property
    def paragraphs(self) -> list[str]:
        """The write-up as an article (client, 11 Nov 2026: "a paragraph type
        of view of the data, under the images, a well-spaced paragraph"). The
        same facts as the sections, joined into short paragraphs that read."""
        sec = {t: x for t, x in (self.sections or [])}
        why = next((x for t, x in (self.sections or []) if t.startswith("Why ")), "")
        out = []
        first = sec.get("First half", "")
        second = sec.get("Second half", "")
        quarters = sec.get("By quarter", "")
        if quarters:
            out.append(f"Quarter by quarter it went {quarters.rstrip('.')}. {first} {second}".strip())
        elif first or second:
            out.append(f"{first} {second}".strip())
        else:
            rest = (self.headline or "")[len(self.title):].strip()
            if rest:
                out.append(rest)
        attack, defence = sec.get("Attack", ""), sec.get("Defence", "")
        if attack or defence:
            d = defence
            if d and not d[0].isupper():
                d = d[0].upper() + d[1:]
            out.append(" ".join(x for x in (attack, f"At the back, {d}" if d else "") if x))
        stars = sec.get("Stand-outs", "")
        tail = " ".join(x for x in (why, f"Stand-outs: {stars}" if stars else "") if x)
        if tail:
            out.append(tail)
        where = sec.get("Where", "")
        if where:
            out.append(f"Played at {where[0].lower() + where[1:] if where[:3] == 'The' else where}")
        return [p for p in out if p]


class TipDraft(models.Model):
    """A pick made on the dashboard and not confirmed yet (client, 13 Nov 2026:
    "if I log out or go to another page ... the selections remain").

    Written the moment a side is pressed, so thirty picks left unconfirmed are
    still selected on the next visit — from another page, after a logout or on
    another device — and all that is left is to confirm them. A draft is never
    a tip: nothing is scored from it, and confirming (or taking the pick back
    to what is saved) deletes it.

    `selection` is "home", "away", "draw" or "none" — "none" being a confirmed
    tip the member has un-picked but not yet confirmed taking back.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="tip_drafts")
    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name="drafts")
    group = models.ForeignKey("orgs.Group", on_delete=models.CASCADE, null=True, blank=True,
                              related_name="+")
    selection = models.CharField(max_length=5)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["user", "match"])]

    def __str__(self):
        return f"{self.user_id} draft {self.match_id}={self.selection}"


class CertificateDelivery(models.Model):
    """Every time a certificate was emailed to its winner (client, 17 Nov 2026:
    "once a season ends and I am the winner it should be sent to me ... the
    admin ... should see the system auto sent the certificate to this email
    and it was successful", and can send it again by hand).

    One row per attempt, so a failure followed by a resend reads as exactly
    that. The automatic job skips a certificate that already has a sent row;
    the admin's "Send to winner" always tries again."""

    TRIGGER_AUTO = "auto"
    TRIGGER_MANUAL = "manual"
    TRIGGER_CHOICES = [(TRIGGER_AUTO, "Automatic, at season end"), (TRIGGER_MANUAL, "Sent by an admin")]
    STATUS_SENT = "sent"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = [(STATUS_SENT, "Sent"), (STATUS_FAILED, "Failed")]

    org = models.ForeignKey("orgs.Organisation", on_delete=models.CASCADE, related_name="certificate_deliveries")
    series = models.ForeignKey("catalog.Series", on_delete=models.CASCADE, related_name="+")
    group = models.ForeignKey("orgs.Group", on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="certificate_deliveries")
    year = models.PositiveIntegerField()
    place = models.PositiveSmallIntegerField()
    email = models.EmailField()
    trigger = models.CharField(max_length=10, choices=TRIGGER_CHOICES)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES)
    error = models.CharField(max_length=300, blank=True)
    sent_by = models.ForeignKey("accounts.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["org", "series", "year"])]

    def __str__(self):
        return f"{self.user} · {self.series} {self.year} #{self.place} · {self.status}"
