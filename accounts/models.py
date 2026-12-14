import secrets
from datetime import timedelta

from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.db.models import Q
from django.utils import timezone

from goodtip.origin import OriginMixin


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError("Email is required")
        email = self.normalize_email(email)
        extra_fields.setdefault("username", email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self._create_user(email, password, **extra_fields)


class User(AbstractUser, OriginMixin):
    email = models.EmailField(unique=True)
    display_name = models.CharField(max_length=100)
    avatar = models.ImageField(upload_to="avatars/", blank=True)
    # Two-step verification on sign-in. On by default because the accounts hold
    # a group's money decisions, and off is a choice someone makes knowingly in
    # settings rather than a default nobody notices. Signup verification is
    # separate and always runs — that one proves the address exists at all.
    two_factor_enabled = models.BooleanField(default=True)
    email_verified_at = models.DateTimeField(null=True, blank=True)

    # WHETHER A TIP CARRIES TO YOUR OTHER ROOMS.
    #
    # Someone in a work comp, a mates' group and a family comp was tipping the
    # same eight games three times over — the picks are identical, only the
    # ladder differs. Carrying them is the obvious fix and the wrong default:
    # a tip is a commitment in each room it lands in, and quietly writing one
    # into a room somebody did not have in mind is not a convenience.
    #
    # So it is asked, once, with the option to stop being asked. ASK is the
    # default and only ever surfaces for people who are in more than one room
    # at all — which is nearly nobody today, and the point is that it stays
    # invisible to them.
    CARRY_ASK = "ask"
    CARRY_ALL = "all"
    CARRY_NONE = "none"
    CARRY_CHOICES = [
        (CARRY_ASK, "Ask me each time"),
        (CARRY_ALL, "Always carry my tips to every group I'm in"),
        (CARRY_NONE, "Only ever tip the group I'm in"),
    ]
    tip_carry_mode = models.CharField(
        max_length=5, choices=CARRY_CHOICES, default=CARRY_ASK,
    )

    # WHEN THE FIRST-VISIT WALKTHROUGH WAS PUT AWAY.
    #
    # Stamped when the member skips it or reaches the end — not when it is
    # rendered. Rendering is not seeing: a page opened and abandoned, or one
    # whose script never ran, would otherwise burn the single chance to
    # explain the app, silently and permanently.
    #
    # A column rather than localStorage because "first visit" ought to mean
    # the person's first visit, not this browser's. Somebody who signs up on
    # a laptop and opens the app on their phone that evening has already had
    # the tour.
    onboarding_seen_at = models.DateTimeField(null=True, blank=True)

    # WHICH PAGES' WALKTHROUGHS HAVE BEEN PUT AWAY, by tour key.
    #
    # The one flag above could only ever answer "has this person had THE
    # tour", which was true while there was exactly one, on the dashboard.
    # Every private page now introduces itself the first time it is opened,
    # so the question became "has this person had the tour FOR THIS PAGE" —
    # a set, not a boolean.
    #
    # A JSON list on the row rather than a table of (user, key) because this
    # is read on every private page render and the user row is already
    # loaded: a set membership test against a column costs nothing, where a
    # second table costs a query per page — and against the server database
    # that is a ~274ms round-trip for a fact that is almost always "yes,
    # already seen, show nothing".
    #
    # Keys are the tour names in accounts/onboarding.py, not URL paths, so a
    # route can be renamed without re-showing a tour somebody has finished.
    onboarding_pages_seen = models.JSONField(default=list, blank=True)

    # WHICH COMPETITIONS' ROUND RECAPS THIS PERSON WANTS ON THE WALL, as Series
    # slugs ("nrl", "nrlw"). Empty means all of them. Set from the chips above
    # the Wall (client, Sep 2026: "lets say im more into NRL, that is the recap
    # i want"). A column rather than a cookie, so it follows them to their phone.
    recap_codes = models.JSONField(default=list, blank=True)

    # THE COMPETITIONS THIS PERSON HAS PINNED, as Series slugs ("epl",
    # "golf-majors-men"), in the order pinned (client, 27 Oct 2026: "pin my
    # favourite sport... I can pin golf, I can pin football"). They sit beside
    # the four defaults above the fixtures. A column, like recap_codes, so a
    # pin follows them to their phone.
    pinned_series = models.JSONField(default=list, blank=True)

    # WHERE THIS PERSON IS STANDING: the organisation, and group inside it,
    # they last picked. Kept on the account, not only in the browser session,
    # so the laptop and the phone are in the same place (client, 14 Dec 2026:
    # the phone opened a different organisation and offered to "add" the
    # Premier League the laptop was tipping). orgs.context keeps the session
    # in step with these; nothing else should write them.
    context_org = models.ForeignKey(
        "orgs.Organisation", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+",
    )
    context_group = models.ForeignKey(
        "orgs.Group", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+",
    )

    # THE WALL ROOMS THIS PERSON HAS STARRED, as Series slugs (client, 9 Nov
    # 2026: "have a way of also having favourites"). Pins put a room at the top
    # of the list (recap_codes); favourites are the ones the Favourites filter
    # shows. Separate, as WhatsApp keeps them.
    wall_favourites = models.JSONField(default=list, blank=True)

    def has_seen_tour(self, key: str) -> bool:
        return key in (self.onboarding_pages_seen or [])

    def mark_tour_seen(self, key: str) -> bool:
        """Record that a page's walkthrough is done. True if this changed anything.

        Idempotent, like the flag it replaces: a bell that has been rung does
        not need ringing twice, and the endpoint behind this is fired by both
        "Skip" and "Got it".
        """
        seen = list(self.onboarding_pages_seen or [])
        if key in seen:
            return False
        seen.append(key)
        self.onboarding_pages_seen = seen
        self.save(update_fields=["onboarding_pages_seen"])
        return True

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["display_name"]

    objects = UserManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["live_id"], condition=Q(live_id__isnull=False),
                name="unique_live_id_user",
            ),
        ]

    def __str__(self):
        return self.display_name or self.email

    @property
    def photo(self) -> str:
        """The profile picture's address, or "" when there is none to show.

        "" too when the row names a file that is not there (client, 14 Dec
        2026: Ian's picture on the public Wall drew as a broken, squashed
        image; staging had his row but not the file). Templates test this
        rather than `avatar`, so a lost file falls back to initials instead of
        a broken icon. One stat per avatar, remembered on the instance.
        """
        cached = getattr(self, "_photo_cache", None)
        if cached is not None:
            return cached
        url = ""
        if self.avatar:
            try:
                if self.avatar.storage.exists(self.avatar.name):
                    url = self.avatar.url
            except Exception:  # noqa: BLE001 — a storage hiccup must not break a page
                url = ""
        self._photo_cache = url
        return url

    @property
    def initials(self) -> str:
        """Two letters for an avatar with no photo: first and last name
        ("Erick Test" -> "ET"), or the first two letters of a one-word name.
        Not the first two letters of the whole name, which gave "ER"."""
        from goodtip.monogram import monogram

        return monogram(self.display_name or (self.email or "?").split("@")[0])


class LoginCode(models.Model):
    """A one-time 6-digit code emailed to prove someone holds the address.

    The code itself is never stored — only a hash — so a database read can't
    be turned into a working sign-in. Six digits is 1,000,000 possibilities,
    which is only safe because of the three limits enforced together here:
    a short lifetime, a hard attempt cap, and single use.
    """

    PURPOSE_LOGIN = "login"
    PURPOSE_SIGNUP = "signup"
    # The Django admin's own gate. Separate from PURPOSE_LOGIN on purpose: a
    # code emailed to get into the member app must not also open the control
    # plane, and issuing burns any earlier unused code for the SAME purpose
    # only — so being asked to verify for /admin/ cannot invalidate a sign-in
    # code the same person is part-way through using.
    PURPOSE_ADMIN = "admin"
    PURPOSE_CHOICES = [
        (PURPOSE_LOGIN, "Sign-in verification"),
        (PURPOSE_SIGNUP, "Email verification at signup"),
        (PURPOSE_ADMIN, "Admin access verification"),
    ]

    TTL = timedelta(minutes=10)
    MAX_ATTEMPTS = 5
    # Long enough that a mistyped digit isn't a lockout, short enough that a
    # stolen code is worthless by the time anyone gets to it.

    # How many digits a code has. Named rather than left as a literal in three
    # places, because three things have to agree on it and used not to: the
    # generator below, the form's "exactly six digits" rule, and the sentence
    # on the verify page that tells the member what to expect. That sentence
    # printed the *form field's* max_length instead and so advertised a
    # 16-digit code. The verify page's auto-submit now needs the number too.
    CODE_LENGTH = 6

    user = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="login_codes"
    )
    code_hash = models.CharField(max_length=255)
    purpose = models.CharField(max_length=10, choices=PURPOSE_CHOICES, default=PURPOSE_LOGIN)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "purpose", "consumed_at"])]

    def __str__(self):
        return f"{self.get_purpose_display()} for {self.user.email}"

    @classmethod
    def issue(cls, user, purpose=PURPOSE_LOGIN) -> tuple["LoginCode", str]:
        """Create a fresh code, returning the row and the plaintext to email.

        Any earlier unused code for the same purpose is burned first, so
        requesting a new one can't leave two valid codes in the wild.
        """
        cls.objects.filter(
            user=user, purpose=purpose, consumed_at__isnull=True
        ).update(consumed_at=timezone.now())
        # secrets, not random — this is a credential.
        code = f"{secrets.randbelow(10 ** cls.CODE_LENGTH):0{cls.CODE_LENGTH}d}"
        row = cls.objects.create(
            user=user,
            code_hash=make_password(code),
            purpose=purpose,
            expires_at=timezone.now() + cls.TTL,
        )
        return row, code

    @property
    def is_usable(self) -> bool:
        return (
            self.consumed_at is None
            and self.attempts < self.MAX_ATTEMPTS
            and timezone.now() < self.expires_at
        )

    def verify(self, code: str) -> bool:
        """Check a submitted code, counting the attempt either way.

        The attempt is recorded before the comparison so a caller that crashes
        mid-check can't be used to get free guesses.
        """
        if not self.is_usable:
            return False
        self.attempts += 1
        self.save(update_fields=["attempts"])
        if not check_password((code or "").strip(), self.code_hash):
            return False
        self.consumed_at = timezone.now()
        self.save(update_fields=["consumed_at"])
        return True


class LaunchSignup(OriginMixin, models.Model):
    """A pre-launch "tell me when it's ready" lead.

    Stored, not mailed: the launch announcement goes out as a single batch
    when sign-ups open, so all we need here is the list.

    CLIENT, 22 SEP 2026: "can you create a simple 'tell me when it's ready'
    form on the home page ... this will really help me at the function
    tomorrow. This way I can direct people there until we are properly ready
    for launch."

    It already existed on /coming-soon/ and nowhere else, which is why it had
    never been used — the address the client gives people is goodtip.com.au,
    and the form was one click off it. The same form is now on the home page
    and both post here.

    ORG TYPE was the field the client added, and it uses the SAME FIVE WORDS as
    catalog.OrganisationType (Community, Business, Education, Charities,
    Informal) rather than a prettier marketing list. A lead becomes an
    organisation later, and if the two vocabularies disagree then the answer
    somebody gave at a function cannot be carried into their account. Stored as
    a plain CharField and not an FK: a lead is not an organisation, and making
    this form depend on the catalog being seeded would be a new way for a lead
    capture to fail at exactly the moment it matters.
    """

    ORG_TYPE_CHOICES = [
        ("business", "Business or workplace"),
        ("community", "Community group or sports club"),
        ("education", "School or university"),
        ("charities", "Charity or not-for-profit"),
        ("informal", "Group of mates"),
    ]

    PLATFORM_CHOICES = [
        ("footytips", "footytips (ESPN)"),
        ("afl", "Official AFL Tipping"),
        ("nrl", "Official NRL Tipping"),
        ("supercoach", "SuperCoach Tips"),
        ("itipfooty", "iTipFooty"),
        ("other", "Another platform"),
        ("none", "We don't run a tipping comp yet"),
        ("na", "Prefer not to say"),
    ]

    name = models.CharField(max_length=120)
    # UNIQUE, and the view upserts on it. A room of people being pointed at one
    # address will produce the same person twice; a duplicate is worse than an
    # overwrite because the launch mail-out then goes to them twice.
    email = models.EmailField(unique=True)
    org_type = models.CharField(max_length=20, choices=ORG_TYPE_CHOICES, blank=True)
    current_platform = models.CharField(
        max_length=20, choices=PLATFORM_CHOICES, blank=True
    )
    # Which page took the lead. The client is about to run a function off one
    # of them, and "did the home page form actually work" is a question worth
    # being able to answer without guessing.
    source_page = models.CharField(max_length=200, blank=True)
    # The campaign that brought them (utm_source, utm_medium, utm_campaign,
    # utm_term, utm_content), carried from a landing page's address so ads
    # can be measured page by page (Ian's brief, 8 Dec 2026).
    utm = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # Set when the launch announcement goes out, so a second batch can skip
    # them. Null means nobody has told this person anything yet.
    notified_at = models.DateTimeField(null=True, blank=True)

    # ---- THE WAITING-LIST ACCOUNT (client, 25 Sep 2026) ----------------------
    # While the product is finished behind the gate, goodtip.com.au is the
    # holding page and nothing else. A person who joined the list still needs
    # somewhere to come back to, so a lead can now hold a small account of its
    # own — deliberately NOT an accounts.User. It cannot sign in to the product,
    # own an organisation or appear in one; it can see its place in the queue and
    # change what it told us. Keeping it a separate table is what makes "waiting
    # list people do not interact with the system" true by construction rather
    # than by a check somebody has to remember to write.
    #
    # The password is hashed with Django's hashers like any other. A code is
    # asked for ONCE, at sign-up, to prove the address is theirs; sign-in is
    # email + password only.
    password_hash = models.CharField(max_length=128, blank=True)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    # What a sign-up form said, held until the code comes back. An address that
    # is already verified must not have its name, answers or password changed by
    # whoever types it into a form next, so the new values wait here and are only
    # applied by the person who can read that inbox.
    pending = models.JSONField(default=dict, blank=True)
    code_hash = models.CharField(max_length=128, blank=True)
    code_expires_at = models.DateTimeField(null=True, blank=True)
    code_sent_at = models.DateTimeField(null=True, blank=True)
    code_attempts = models.PositiveSmallIntegerField(default=0)
    failed_signins = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    last_signin_at = models.DateTimeField(null=True, blank=True)

    CODE_TTL = timedelta(minutes=10)
    CODE_MAX_ATTEMPTS = 5
    RESEND_AFTER = timedelta(seconds=45)
    SIGNIN_MAX_FAILS = 6
    SIGNIN_LOCK = timedelta(minutes=15)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["live_id"], condition=Q(live_id__isnull=False),
                name="unique_live_id_launchsignup",
            ),
        ]

    def __str__(self):
        return f"{self.name} <{self.email}>"

    @property
    def is_verified(self) -> bool:
        return self.email_verified_at is not None

    @property
    def has_account(self) -> bool:
        return bool(self.password_hash) and self.is_verified

    @property
    def is_invited(self) -> bool:
        return self.notified_at is not None

    def position(self) -> int:
        """Place in the queue: 1 for the first person who asked."""
        return (
            LaunchSignup.objects.filter(created_at__lt=self.created_at).count()
            + LaunchSignup.objects.filter(created_at=self.created_at, pk__lte=self.pk).count()
        )

    def set_password(self, raw: str) -> None:
        self.password_hash = make_password(raw)

    def check_password(self, raw: str) -> bool:
        return bool(self.password_hash) and check_password(raw, self.password_hash)

    def issue_code(self) -> str:
        """Make a fresh six-digit code, keep only its hash, return the plain one."""
        code = f"{secrets.randbelow(10**6):06d}"
        now = timezone.now()
        self.code_hash = make_password(code)
        self.code_expires_at = now + self.CODE_TTL
        self.code_sent_at = now
        self.code_attempts = 0
        return code

    def check_code(self, raw: str) -> bool:
        """Consume an attempt and say whether `raw` is the live code."""
        if not self.code_hash or not self.code_expires_at or self.code_expires_at < timezone.now():
            return False
        if self.code_attempts >= self.CODE_MAX_ATTEMPTS:
            return False
        self.code_attempts += 1
        return check_password((raw or "").strip(), self.code_hash)

    @property
    def org_type_label(self) -> str:
        """The chosen label, safe for a blank or a choice since retired."""
        return dict(self.ORG_TYPE_CHOICES).get(self.org_type, "")

    @property
    def platform_label(self) -> str:
        return dict(self.PLATFORM_CHOICES).get(self.current_platform, "")


class WaitlistCampaign(models.Model):
    """The one email that tells the waiting list GoodTip is open.

    A single row, edited in place, rather than a history of campaigns: there is
    exactly one launch and one list, and the person running it wants "the
    email" in front of them, not a table of them. `current()` makes it on first
    use with the drafted wording from accounts.waitlist, so the screen is never
    empty and nobody starts from a blank box.

    THE WORDING IS PLAIN TEXT on purpose. The body is typed by a person into a
    textarea and rendered into a fixed, branded template — paragraphs on blank
    lines, `{first_name}` and `{name}` swapped in per recipient. There is no
    HTML to break, nothing to sanitise, and the email cannot come out looking
    unlike the rest of GoodTip's mail because somebody pasted in a table.

    STATUS is a small machine and only the sender moves it:
        draft      -> being written; nothing will go out
        scheduled  -> `scheduled_for` is set; the jobs timer sends when it passes
        sending    -> started and not finished (a long list is sent in chunks)
        sent       -> nobody left to invite
    Whether an individual has been invited is LaunchSignup.notified_at, which is
    what makes any of it safe to run twice.
    """

    STATUS_DRAFT = "draft"
    STATUS_SCHEDULED = "scheduled"
    STATUS_SENDING = "sending"
    STATUS_SENT = "sent"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_SCHEDULED, "Scheduled"),
        (STATUS_SENDING, "Sending"),
        (STATUS_SENT, "Sent"),
    ]

    subject = models.CharField(max_length=200)
    heading = models.CharField(max_length=120)
    body = models.TextField()
    button_label = models.CharField(max_length=60)
    # The photograph behind the email (client, 24 Oct 2026: "browse the images
    # and choose what will be the image that comes as background"). A static
    # path under img/scenes/, or blank for the old behaviour — one of the
    # invitation's own set, picked at random per send (goodtip.mail.EMAIL_SCENES).
    background = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    scheduled_for = models.DateTimeField(null=True, blank=True)
    # The launch date the list is told about. Separate from `scheduled_for` (when
    # the invitation email goes out): the email might go a day early, or the
    # date might not be settled when the first is. Blank means "no date yet" and
    # the countdown on the members' page stays hidden rather than inventing one.
    launch_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    sent_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )

    def __str__(self):
        return f"Waiting-list invitation ({self.status})"

    @classmethod
    def current(cls) -> "WaitlistCampaign":
        row = cls.objects.order_by("pk").first()
        if row is None:
            from .waitlist import default_campaign_fields

            row = cls.objects.create(**default_campaign_fields())
        return row


class BossInvite(models.Model):
    """One "tell the boss" note, and what became of it.

    The send used to be fire-and-forget: an email left the building and the
    member never learned whether their boss opened it, joined, or ignored it.
    That is the whole point of the feature — you are asking a colleague to start
    something — so the note is now a tracked object with three states the sender
    can watch move.

    Matched to the boss by email address rather than by a token in a link. A
    boss who ignores the link and signs up from the homepage a week later should
    still close the loop, and the address is the only thing both sides agree on.
    """

    STATUS_SENT = "sent"
    STATUS_JOINED = "joined"
    STATUS_COMPLETE = "complete"
    STATUS_CHOICES = [
        (STATUS_SENT, "Note sent"),
        (STATUS_JOINED, "Boss signed up"),
        (STATUS_COMPLETE, "Group created"),
    ]

    sender = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="boss_invites",
    )
    boss_name = models.CharField(max_length=80, blank=True)
    boss_email = models.EmailField()
    # Stored so the sender can see exactly what was sent on their behalf —
    # a note written in your name that you cannot read is a strange thing to ask
    # someone to trust.
    subject = models.CharField(max_length=200, blank=True)
    body_preview = models.TextField(blank=True)

    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_SENT)
    sent_at = models.DateTimeField(default=timezone.now)
    joined_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    boss_user = models.ForeignKey(
        "accounts.User", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="boss_invites_received",
    )
    org = models.ForeignKey(
        "orgs.Organisation", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="from_boss_invites",
    )

    class Meta:
        ordering = ["-sent_at"]
        indexes = [models.Index(fields=["boss_email", "status"])]

    def __str__(self):
        return f"{self.sender} → {self.boss_email} ({self.status})"

    @property
    def step(self) -> int:
        """1-3, for the progress rail."""
        return {self.STATUS_SENT: 1, self.STATUS_JOINED: 2, self.STATUS_COMPLETE: 3}[self.status]
