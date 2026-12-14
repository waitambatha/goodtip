import secrets
import uuid
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from goodtip.origin import OriginMixin


class Organisation(OriginMixin, models.Model):
    name = models.CharField(max_length=200)
    # The org's own logo. Search is where this earns its place: names collide
    # ("Acme Footy Tips" exists three times across three states), and a member
    # hunting for their workplace recognises the mark long before they can pick
    # the right row out of a list of near-identical names. Optional — a group
    # that has no logo falls back to its initials rather than being blocked.
    logo = models.ImageField(upload_to="org_logos/", blank=True)
    # Org-structure note (§1, §3): a standalone org IS a parent org with zero
    # children — no separate object type, no hierarchy question at creation.
    # A child sits under exactly one parent (FK enforces that); a parent can
    # have unlimited children. Two levels only for now — the permission model
    # (§6) defines just parent and child admins — enforced in clean().
    # PROTECT: a parent with live children can't be silently deleted; support
    # must move or remove the children first.
    parent = models.ForeignKey(
        "self", on_delete=models.PROTECT,
        related_name="children", null=True, blank=True,
    )
    # Self-selected at sign-up (categories doc, 7 Jul 2026): one of the five
    # organisation types — Community, Business, Education, Charities, Informal.
    # Drives the Good List's type filter. Lookup FKs keep the DB normalised.
    organisation_type = models.ForeignKey(
        "catalog.OrganisationType", on_delete=models.PROTECT,
        related_name="organisations", null=True, blank=True,
    )
    # Sub-categories within the type (Business → Finance, Community → Sports
    # Club…). M2M because an Education org running both a primary and a
    # secondary school selects both and must surface under BOTH Good List
    # filters (categories doc build note). Charities/Informal orgs have none.
    sub_categories = models.ManyToManyField(
        "catalog.SubCategory", related_name="organisations", blank=True,
    )
    # Informal groups have no sub-category list — they self-describe ("Book
    # Club", "Cycling Crew") and that label shows next to their name on the
    # Good List.
    informal_label = models.CharField(max_length=60, blank=True)
    # Confirmed GoodTip partner charity (categories doc: Charity Partner
    # Workflow). NEVER self-declared — set only by GoodTip staff in admin.
    # True lets a Charities-type org lock fundraising to itself (no vote);
    # false routes it through the standard vote plus a partner CTA.
    is_charity_partner = models.BooleanField(default=False)
    # Location is optional — for orgs that operate nationally — and powers the
    # Good List's state/territory filter.
    # The organisation's home country, and the default every group inherits
    # unless it names its own. Nullable because 30 organisations existed
    # before the field did and a country cannot be invented for them.
    country = models.ForeignKey(
        "catalog.Country", on_delete=models.SET_NULL,
        related_name="organisations", null=True, blank=True,
    )
    state = models.ForeignKey(
        "catalog.State", on_delete=models.SET_NULL,
        related_name="organisations", null=True, blank=True,
    )
    # --- Public Good List consent (spec §4) ---
    # The manager opts in to public display of THIS group's name + total.
    # Default OFF; opt-in only; revocable. Never gates the private in-app board.
    is_public_listed = models.BooleanField(default=False)
    public_consent_at = models.DateTimeField(null=True, blank=True)
    public_consent_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        related_name="public_consents_given", null=True, blank=True,
    )
    # §5.5 — consent given at signup is consent at zero. Once the group has a
    # real total, we re-ask; this records that the re-confirm has been handled.
    public_consent_reconfirmed = models.BooleanField(default=False)
    # A league joins one or more Competitions (the deck's "what orgs join & tip
    # on" level), e.g. "NRL (2026)". Each Competition bundles its men's, women's
    # and representative Series into one leaderboard.
    competitions = models.ManyToManyField("catalog.Competition", related_name="organisations", blank=True)
    season = models.ForeignKey("catalog.Season", on_delete=models.PROTECT, related_name="organisations")
    charity = models.ForeignKey(
        "catalog.Charity",
        on_delete=models.PROTECT,
        related_name="organisations",
        null=True,
    )
    team_size = models.PositiveIntegerField(null=True, blank=True)
    finals_only = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    # Groups are off until an organisation asks for them. Five people in an
    # office do not need departments, and a nav item for a feature you have no
    # use for is clutter that has to be explained. Switched on from the org's
    # own page whenever it stops being true — which for most groups is never,
    # and for some is three years in.
    groups_enabled = models.BooleanField(default=False)

    # The two department columns that used to sit here — what kind of
    # department this was, and the free-text label for when the picker had no
    # word for it — moved to Group, which is now the thing that has a kind.

    # A department raised by an ordinary member is a REQUEST until an admin of
    # the parent says yes. Admins of the parent skip the queue, because asking
    # someone to approve their own request is theatre.
    #
    # Default is APPROVED and that is deliberate: every top-level org, and
    # every department that already exists, is approved by definition. Only
    # the member-initiated path sets PENDING, so this column can be added to a
    # live table without a data migration deciding anything on anyone's behalf.
    APPROVAL_APPROVED = "approved"
    APPROVAL_PENDING = "pending"
    APPROVAL_CHOICES = [
        (APPROVAL_APPROVED, "Approved"),
        (APPROVAL_PENDING, "Pending approval"),
    ]
    approval_status = models.CharField(
        max_length=10, choices=APPROVAL_CHOICES, default=APPROVAL_APPROVED,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        related_name="organisations_created", null=True, blank=True,
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        related_name="departments_approved", null=True, blank=True,
    )

    # --- Terms and Privacy, as agreed at creation ---
    # WHO AGREED, WHEN, AND TO WHICH VERSION. The wizard's last step carries a
    # required checkbox (OrgCreateForm.terms_accepted); this is where the fact
    # of it lands, because "they ticked a box in 2026" is only worth anything
    # if the wording they ticked it against can still be identified.
    #
    # Nullable because every organisation created before the checkbox existed
    # has no answer, and inventing one for them would be a worse record than
    # none. A blank here means "not asked", not "refused".
    terms_accepted_at = models.DateTimeField(null=True, blank=True)
    terms_accepted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        related_name="orgs_terms_accepted", null=True, blank=True,
    )
    # The dated edition of the Terms in force when they agreed. See
    # goodtip.legal.TERMS_VERSION.
    terms_version = models.CharField(max_length=20, blank=True)

    # --- Work-domain verification ---
    # The domain this organisation was proved against, e.g. "acme.com.au", and
    # the role the person who proved it said they hold. Proof is a code emailed
    # to an address AT that domain: holding the mailbox is the evidence, so the
    # role is a self-declared label for context, never a permission.
    domain = models.CharField(max_length=253, blank=True)
    domain_verified_at = models.DateTimeField(null=True, blank=True)
    contact_role = models.CharField(max_length=120, blank=True)

    @property
    def is_domain_verified(self) -> bool:
        return bool(self.domain and self.domain_verified_at)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["live_id"], condition=Q(live_id__isnull=False),
                name="unique_live_id_organisation",
            ),
        ]

    @property
    def logo_src(self) -> str:
        """The logo's address, or "" when there is no file to show (the row can
        name one the disk does not have — see accounts.User.photo)."""
        cached = getattr(self, "_logo_cache", None)
        if cached is not None:
            return cached
        url = ""
        if self.logo:
            try:
                if self.logo.storage.exists(self.logo.name):
                    url = self.logo.url
            except Exception:  # noqa: BLE001
                url = ""
        self._logo_cache = url
        return url

    @property
    def initials(self) -> str:
        """Badge letters when there is no logo. See goodtip.monogram."""
        from goodtip.monogram import monogram

        return monogram(self.name)

    def __str__(self):
        return f"{self.name} ({self.season})"

    def clean(self):
        super().clean()
        if self.parent_id:
            if self.parent_id == self.pk:
                raise ValidationError({"parent": "An organisation cannot be its own parent."})
            if self.parent.parent_id:
                raise ValidationError({
                    "parent": "Child organisations can only sit under a top-level organisation."
                })
            if self.pk and self.children.exists():
                raise ValidationError({
                    "parent": "This organisation has child organisations of its own, "
                              "so it cannot become a child."
                })

    # --- Hierarchy helpers (org-structure note §3, §7) ---

    @property
    def is_child(self) -> bool:
        return self.parent_id is not None

    @property
    def root(self) -> "Organisation":
        """The top of this org's family: its parent, or itself if top-level."""
        return self.parent if self.parent_id else self

    def family(self):
        """Every org in this org's family: the root plus all its children.

        Viewed from a child, the family is still the WHOLE tree (§7: a member
        of a child org sees the national roll-up across the parent and all
        its siblings, not just their own branch).
        """
        root = self.root
        return Organisation.objects.filter(models.Q(pk=root.pk) | models.Q(parent=root))

    def family_ids(self) -> list[int]:
        return list(self.family().values_list("id", flat=True))

    # --- Approval ---

    @property
    def is_pending_approval(self) -> bool:
        return self.approval_status == self.APPROVAL_PENDING


    def approve(self, by_user=None):
        """Let a pending department into the org.

        Idempotent on purpose: two admins clicking Approve on the same request
        within a few seconds of each other is normal, and the second click
        should be a no-op rather than an error page or a second notification.
        """
        if self.approval_status == self.APPROVAL_APPROVED:
            return False
        self.approval_status = self.APPROVAL_APPROVED
        self.approved_at = timezone.now()
        self.approved_by = by_user
        self.save(update_fields=["approval_status", "approved_at", "approved_by"])
        return True

    # `group__isnull=True` on both: since groups can hold their own election,
    # `charity_votes` contains ballots that are none of the organisation's
    # business to report as its own. Without the filter, one department
    # opening a vote made the whole company's dashboard announce an election
    # nobody else could see options for.
    @property
    def active_charity_vote(self):
        """The open ORGANISATION-wide charity vote, or None."""
        return self.charity_votes.filter(status="open", group__isnull=True).first()

    @property
    def pending_election(self):
        """A draft or scheduled (not yet open) org-wide election, or None."""
        return self.charity_votes.filter(
            status__in=("draft", "scheduled"), group__isnull=True,
        ).first()

    @property
    def charity_display(self) -> str:
        """Charity name, or a placeholder while a vote decides it."""
        if self.charity_id:
            return self.charity.name
        if self.active_charity_vote:
            return "Charity vote in progress"
        return "—"

    @property
    def charity_name(self) -> str:
        """Backwards-compatible accessor for templates/code expecting a name."""
        return self.charity.name if self.charity_id else ""

    @property
    def charity_url(self) -> str:
        """Backwards-compatible accessor for templates/code expecting a URL."""
        return self.charity.website if self.charity_id else ""

    @property
    def category_label(self) -> str:
        """What shows next to the org's name on the Good List: the informal
        self-description for Informal groups, otherwise its sub-categories
        ("Primary School + Secondary School"), otherwise the bare type name.
        """
        if self.organisation_type_id and self.organisation_type.is_informal:
            return self.informal_label
        subs = " + ".join(s.name for s in self.sub_categories.all())
        if subs:
            return subs
        return self.organisation_type.name if self.organisation_type_id else ""

    @property
    def competition_label(self) -> str:
        """Human-readable list of the org's competitions, e.g. 'AFL' or 'AFL + NRL'."""
        return " + ".join(c.name for c in self.competitions.all()) or "—"

    # Backwards-compatible alias — older templates/exports call sport_label.
    @property
    def sport_label(self) -> str:
        return self.competition_label

    @property
    def available_series(self):
        """Series tipped in this org, drawn from its competitions (e.g. joining
        NRL exposes NRL, NRLW and State of Origin)."""
        from catalog.models import Series

        return Series.objects.filter(competitions__organisations=self).distinct()

    def set_public_consent(self, *, granted: bool, by_user=None):
        """Opt this group in/out of public naming on the Good List (spec §4).

        Records who consented and when. Revoking pulls the group from the public
        board immediately but never touches its private in-app standing.
        """
        self.is_public_listed = granted
        if granted:
            self.public_consent_at = timezone.now()
            self.public_consent_by = by_user
            # An explicit choice with a total in hand also settles the §5.5 re-ask.
            self.public_consent_reconfirmed = True
        self.save(update_fields=[
            "is_public_listed", "public_consent_at",
            "public_consent_by", "public_consent_reconfirmed",
        ])


class OrgMember(OriginMixin, models.Model):
    # Per the customer-journey deck: a member's base role can be manager,
    # captain, both, or participant. League Owner is a separate permission flag.
    ROLE_MANAGER = "manager"
    ROLE_CAPTAIN = "captain"
    ROLE_BOTH = "both"
    ROLE_PARTICIPANT = "participant"
    ROLE_CHOICES = [
        (ROLE_MANAGER, "Team Manager"),
        (ROLE_CAPTAIN, "Captain"),
        (ROLE_BOTH, "Manager & Captain"),
        (ROLE_PARTICIPANT, "Participant"),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    org = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="members")
    role = models.CharField(max_length=12, choices=ROLE_CHOICES, default=ROLE_PARTICIPANT)
    is_league_owner = models.BooleanField(default=False)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="invitees_referred",
    )
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "org")
        ordering = ["joined_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["live_id"], condition=Q(live_id__isnull=False),
                name="unique_live_id_orgmember",
            ),
        ]

    def __str__(self):
        return f"{self.user} @ {self.org} ({self.role})"

    @property
    def is_manager(self) -> bool:
        return self.role in (self.ROLE_MANAGER, self.ROLE_BOTH)

    @property
    def is_captain(self) -> bool:
        return self.role in (self.ROLE_CAPTAIN, self.ROLE_BOTH)

    @property
    def can_manage(self) -> bool:
        """Who can configure the league, invite, and run the charity vote."""
        return self.is_manager or self.is_league_owner

    @property
    def role_labels(self) -> list[str]:
        """Short badges for display, e.g. ['Owner', 'Manager', 'Captain']."""
        labels = []
        if self.is_league_owner:
            labels.append("Owner")
        if self.is_manager:
            labels.append("Manager")
        if self.is_captain:
            labels.append("Captain")
        if not labels:
            labels.append("Participant")
        return labels


class Group(OriginMixin, models.Model):
    """A sub-unit inside one organisation — Marketing, IT, Sales.

    WHY THIS IS NOT A CHILD ORGANISATION
    ------------------------------------
    It used to be. A "department" was an Organisation row with `parent` set,
    which meant it carried a season, its own competitions, its own charity, its
    own domain verification and its own copy of every round and fixture. Those
    copies are not free: rounds and matches are stored per organisation, so each
    department duplicated roughly 44 rounds and 360 matches, and the six that
    existed had accumulated 22,873 sync-run records between them. Creating
    "Marketing" also meant walking a five-step wizard that asked a department of
    a company to pick a charity and prove it owned a domain.

    A group owns none of that. Competitions, rules and season belong to the
    organisation and are inherited, which is not a convention here but a fact
    of the schema: there is nowhere on this model to put them. What a group has
    is a name, its members, its own ladder — and, since Aug 2026, its own cause.

    WHY CHARITY BECAME THE EXCEPTION
    --------------------------------
    Groups were modelled as departments of one employer, and a department has
    no business backing a different charity from the company. That turned out
    to be too narrow. A franchise — the client's example was McDonald's, which
    has several restaurants in one city — is one organisation whose groups are
    separate businesses with their own staff and their own local causes. The
    Sydney CBD store wanting Ronald McDonald House while head office backs
    Beyond Blue is not a conflict to resolve; it is the point.

    So a group may hold its own `charity`, chosen by its own members in its own
    election, from the charities its organisation has made available. Blank is
    the ordinary state and means "whatever the organisation backs" — see
    `effective_charity`, which is what every screen should read.

    Groups are optional and off by default (`Organisation.groups_enabled`) —
    five people in an office do not need to be sorted into departments, and the
    feature only starts paying for itself somewhere in the hundreds.
    """

    APPROVAL_APPROVED = "approved"
    APPROVAL_PENDING = "pending"
    APPROVAL_CHOICES = [
        (APPROVAL_APPROVED, "Approved"),
        (APPROVAL_PENDING, "Pending approval"),
    ]

    org = models.ForeignKey(
        Organisation, on_delete=models.CASCADE, related_name="groups",
    )
    name = models.CharField(max_length=80)
    # The picked kind, when they chose from the list, so groups stay comparable
    # across organisations. `label` holds whatever they typed when they didn't:
    # a dropdown that refuses "The Cave" just produces a group called "Other".
    #
    # Points at GroupType because that table already holds exactly this
    # list. It wants renaming, but `catalog.OrganisationType` is taken — by the
    # ORGANISATION type (Business, Community, Education…), which is itself
    # misnamed under the new vocabulary. Both renames belong with the copy
    # sweep, in one pass, rather than half-done here.
    kind = models.ForeignKey(
        "catalog.GroupType", on_delete=models.SET_NULL,
        related_name="groups", null=True, blank=True,
    )
    label = models.CharField(max_length=80, blank=True)

    # WHERE THIS GROUP ACTUALLY IS. The reason country is asked here rather
    # than only on the organisation: a business with offices in Sydney,
    # Melbourne and Port Moresby is one organisation and three very different
    # answers. Blank falls back to the organisation's own country — see
    # effective_country — so a group that has not been asked is never counted
    # as nowhere.
    country = models.ForeignKey(
        "catalog.Country", on_delete=models.SET_NULL,
        related_name="groups", null=True, blank=True,
    )

    # THIS GROUP'S OWN CAUSE. Blank means it backs whatever the organisation
    # backs, which is true of most groups and of every group that predates
    # this field. PROTECT rather than SET_NULL: a charity a group actively
    # raises for must not be deletable out from under it in one admin click.
    charity = models.ForeignKey(
        "catalog.Charity", on_delete=models.PROTECT,
        related_name="backing_groups", null=True, blank=True,
    )

    # A group raised by an ordinary member is a request until an admin says yes.
    # An admin creating one skips the queue, because asking someone to approve
    # their own request is theatre.
    approval_status = models.CharField(
        max_length=10, choices=APPROVAL_CHOICES, default=APPROVAL_APPROVED,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        related_name="groups_created", null=True, blank=True,
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        related_name="groups_approved", null=True, blank=True,
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["name"]
        # Two teams called Marketing in one company is a mistake, not a choice.
        constraints = [
            models.UniqueConstraint(
                fields=["org", "name"], name="uniq_group_name_per_org",
            ),
            models.UniqueConstraint(
                fields=["live_id"], condition=Q(live_id__isnull=False),
                name="unique_live_id_group",
            ),
        ]

    @property
    def initials(self) -> str:
        """Badge letters when there is no logo. See goodtip.monogram."""
        from goodtip.monogram import monogram

        return monogram(self.name)

    def __str__(self):
        return f"{self.name} ({self.org.name})"

    @property
    def effective_charity(self):
        """The charity this group's members actually raise for.

        Its own if it has voted one, otherwise the organisation's. Every
        screen that names a member's cause should read this rather than
        `org.charity`, or a group that chose its own will keep being told it
        backs head office's.
        """
        return self.charity or self.org.charity

    @property
    def charity_is_own(self) -> bool:
        """True when this group picked its cause rather than inheriting it.

        The UI says "chosen by your group" vs "your organisation's charity",
        and those are different enough that members ask about the difference.
        """
        return self.charity_id is not None

    @property
    def open_charity_vote(self):
        return self.charity_votes.filter(status=CharityVote.STATUS_OPEN).first()

    @property
    def pending_charity_vote(self):
        return self.charity_votes.filter(
            status__in=(CharityVote.STATUS_DRAFT, CharityVote.STATUS_SCHEDULED)
        ).first()

    def clean(self):
        super().clean()
        # Groups hang off a real organisation, never off another organisation's
        # child. Two levels was already the rule for orgs; this keeps it true.
        if self.org_id and self.org.parent_id:
            raise ValidationError({
                "org": "Groups belong to a top-level organisation."
            })

    @property
    def is_pending_approval(self) -> bool:
        return self.approval_status == self.APPROVAL_PENDING

    @property
    def kind_label(self) -> str:
        """What to show beside the name: the picked kind, or what they typed."""
        if self.kind_id:
            return self.kind.name
        return self.label

    @property
    def effective_country(self):
        """This group's country, or the organisation's if it has none.

        The fallback is what stops group-level country leaving most of the
        platform uncounted: groups are opt-in and off for the majority of
        organisations, so a group-only field would have meant no country at
        all for nearly every member. One rule, stated once, so a caller cannot
        read `group.country` directly and quietly get None for a group whose
        organisation answered perfectly well.
        """
        return self.country or self.org.country

    @property
    def segment(self) -> str:
        """Australia, New Zealand or Global — derived, never asked."""
        country = self.effective_country
        return country.segment if country else ""


class GroupMember(OriginMixin, models.Model):
    """Someone's place in a group.

    Separate from OrgMember rather than a column on it, because being in a
    group is not a property of being in the organisation: a member can be in
    several groups, or none, and joining one must not disturb their standing in
    the organisation itself.
    """

    group = models.ForeignKey(
        Group, on_delete=models.CASCADE, related_name="memberships",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="group_memberships",
    )
    # Whoever creates a group runs it once it is approved.
    is_admin = models.BooleanField(default=False)
    joined_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["joined_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["group", "user"], name="uniq_group_member",
            ),
            models.UniqueConstraint(
                fields=["live_id"], condition=Q(live_id__isnull=False),
                name="unique_live_id_groupmember",
            ),
        ]

    def __str__(self):
        return f"{self.user} in {self.group}"


class OrgDraft(models.Model):
    """A part-finished trip through the create-a-group wizard.

    Creating a group asks for a fair bit — who you are, which codes you tip,
    and which charity — and people put that down mid-way to go and ask someone.
    Keeping it in the session meant a logout or a different browser threw the
    lot away and they started at step one. This is a row, so it survives both.

    The shape of `data` is deliberately just the raw form field values, keyed by
    field name, exactly as OrgCreateForm expects them. Nothing here interprets
    them — the one form still owns every validation rule, and the wizard only
    decides which of its errors to show on which step.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="org_draft",
    )
    data = models.JSONField(default=dict, blank=True)
    step = models.PositiveSmallIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Draft group for {self.user} (step {self.step})"

    @property
    def is_started(self) -> bool:
        """Whether there's anything worth offering to resume."""
        return bool(self.data.get("name"))


class MembershipRequest(models.Model):
    """A user asking to join an org they found by searching (org-structure
    note §2, amended by the client: a search-and-join is not instant — the
    org's admin approves or declines each request. Invite-link joins bypass
    this queue because the signed token IS the admin's authorisation.)

    Declined users may ask again — only one *pending* request per user/org
    is enforced, so the history of past decisions is kept.
    """

    STATUS_PENDING = "pending"
    STATUS_APPROVED = "approved"
    STATUS_DECLINED = "declined"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_APPROVED, "Approved"),
        (STATUS_DECLINED, "Declined"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="membership_requests",
    )
    org = models.ForeignKey(
        Organisation, on_delete=models.CASCADE, related_name="membership_requests",
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="membership_requests_decided",
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "org"],
                condition=models.Q(status="pending"),
                name="one_pending_membership_request_per_user_org",
            ),
        ]

    def __str__(self):
        return f"{self.user} → {self.org.name} ({self.status})"

    @property
    def is_pending(self) -> bool:
        return self.status == self.STATUS_PENDING


class CharityVote(models.Model):
    """A charity election.

    Lifecycle: draft (created with the comp, waiting for the admin to set it
    up) → scheduled (admin picked a date, or "now") → open (members voting,
    notified by email + in-app) → closed (winner locked in).
    Legacy votes created before scheduling existed go straight to "open".

    With one detour: a vote whose top count is shared goes open → TIED →
    closed, and only a captain's call gets it out of "tied". See the comment
    on that status below.
    """

    STATUS_DRAFT = "draft"
    STATUS_SCHEDULED = "scheduled"
    STATUS_OPEN = "open"
    # Counted, and the top is shared. The vote is over — nobody may cast or
    # change a ballot — but there is no winner yet, so the charity is NOT set
    # and the result is not announced.
    #
    # This exists because the alternative was a silent lie. Closing used to
    # take `.order_by("-n").first()`, which on a tie hands back whichever row
    # the database happened to return first: a winner presented as the group's
    # decision that was really an accident of query planning. Ties are not
    # rare in a twelve-person office picking between two charities — they are
    # the expected outcome of an even split.
    STATUS_TIED = "tied"
    STATUS_CLOSED = "closed"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_SCHEDULED, "Scheduled"),
        (STATUS_OPEN, "Open"),
        (STATUS_TIED, "Tied — awaiting captain's call"),
        (STATUS_CLOSED, "Closed"),
    ]

    org = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="charity_votes")
    # WHICH ROOM IS VOTING. NULL is an organisation-wide election, which is
    # every vote that existed before groups could hold a cause of their own.
    # Set means this ballot belongs to one group and decides only that group's
    # charity.
    #
    # `org` stays populated either way — a group vote is still that org's
    # business, and the review screens list both — which means every
    # org-level lookup MUST filter `group__isnull=True` or a group's private
    # election starts answering for the whole organisation. The two helpers on
    # Organisation do exactly that; new callers should use them.
    group = models.ForeignKey(
        "Group", on_delete=models.CASCADE, related_name="charity_votes",
        null=True, blank=True,
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="open")
    opened_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    # When the admin schedules the election rather than starting it now.
    scheduled_open_at = models.DateTimeField(null=True, blank=True)
    # Optional end time — the vote auto-closes when this passes. The admin
    # can always close manually before (or instead of) this.
    scheduled_close_at = models.DateTimeField(null=True, blank=True)
    # The admin's note to members — lands in the email and the in-app popup.
    admin_message = models.TextField(blank=True)
    winning_charity = models.ForeignKey(
        "catalog.Charity",
        on_delete=models.PROTECT,
        related_name="won_charity_votes",
        null=True,
        blank=True,
    )
    # WHO BROKE THE TIE, and when. A charity chosen by one person rather than
    # by the count is a different kind of decision, and the result screen has
    # to be able to say so — "Captain's call by Sam" is honest where a bare
    # winner would imply the group picked it.
    tie_broken_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="charity_ties_broken",
        null=True,
        blank=True,
    )
    tie_broken_at = models.DateTimeField(null=True, blank=True)
    # Stamps for the outbound emails, so a cron that runs every ten minutes
    # can't send the same reminder six times. Set once, then checked.
    reminder_day_sent_at = models.DateTimeField(null=True, blank=True)
    reminder_hour_sent_at = models.DateTimeField(null=True, blank=True)
    result_email_sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-opened_at"]

    def __str__(self):
        where = f"{self.org.name} / {self.group.name}" if self.group_id else self.org.name
        return f"Charity vote for {where} ({self.status})"

    @property
    def is_group_vote(self) -> bool:
        return self.group_id is not None

    @property
    def room_label(self) -> str:
        """What to call the electorate on screen."""
        return self.group.name if self.group_id else self.org.name

    @property
    def is_open(self) -> bool:
        return self.status == self.STATUS_OPEN

    @property
    def is_pending_setup(self) -> bool:
        return self.status in (self.STATUS_DRAFT, self.STATUS_SCHEDULED)

    @property
    def is_tied(self) -> bool:
        return self.status == self.STATUS_TIED

    @property
    def is_decided(self) -> bool:
        """Counted AND resolved. A tied vote is counted but not decided, and
        the difference is the whole point of the tied status."""
        return self.status == self.STATUS_CLOSED

    def tied_options(self):
        """The options sharing the top count, best-first by name.

        Returns [] unless the vote is actually tied, so a caller cannot
        accidentally offer a captain's call on a vote that has a winner.
        """
        if not self.is_tied:
            return []
        from django.db.models import Count

        tally = list(
            self.options.select_related("charity")
            .annotate(n=Count("ballots"))
            .order_by("-n", "charity__name")
        )
        if not tally:
            return []
        top = tally[0].n
        return [o for o in tally if o.n == top]

    def resolve_by(self):
        """Who may break this tie: captains, managers and the league owner.

        Captains first, because it is their call. Managers and the owner are
        included so a group that never assigned a captain — most of them —
        cannot deadlock with no way forward.
        """
        eligible = self.org.members.filter(
            models.Q(role__in=[
                OrgMember.ROLE_CAPTAIN, OrgMember.ROLE_BOTH, OrgMember.ROLE_MANAGER,
            ])
            | models.Q(is_league_owner=True)
        ).select_related("user")
        if self.group_id:
            # A group's tie is the group's to break. Restricting to people who
            # are actually in it stops a manager two departments away deciding
            # a cause they have no stake in — but org admins stay eligible via
            # is_league_owner above, so a group with no captain of its own
            # still has someone who can unstick it.
            inside = set(
                self.group.memberships.values_list("user_id", flat=True)
            )
            eligible = eligible.filter(
                models.Q(user_id__in=inside) | models.Q(is_league_owner=True)
            )
        return eligible


class CharityVoteOption(models.Model):
    vote = models.ForeignKey(CharityVote, on_delete=models.CASCADE, related_name="options")
    charity = models.ForeignKey("catalog.Charity", on_delete=models.PROTECT, related_name="vote_options")

    class Meta:
        unique_together = ("vote", "charity")
        ordering = ["charity__name"]

    def __str__(self):
        return f"{self.charity.name} (vote #{self.vote_id})"


class CharityVoteBallot(models.Model):
    vote = models.ForeignKey(CharityVote, on_delete=models.CASCADE, related_name="ballots")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="charity_ballots")
    option = models.ForeignKey(CharityVoteOption, on_delete=models.CASCADE, related_name="ballots")
    cast_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("vote", "user")

    def __str__(self):
        return f"{self.user} → {self.option.charity.name}"


class OrgCharitySelection(models.Model):
    """Append-only history of which charity an org backed, and from when.

    ``Organisation.charity`` holds the *current* choice as a convenience cache;
    this table is the historical record. Because a league can change its charity
    over time — a different cause next season, or a re-run vote — donations and
    reports can always be traced to the charity that was active at the time
    rather than whatever the org points at now.
    """

    SOURCE_INITIAL = "initial"
    SOURCE_VOTE = "vote"
    SOURCE_MANUAL = "manual"
    SOURCE_SELF = "self"
    SOURCE_CHOICES = [
        (SOURCE_INITIAL, "Set at league creation"),
        (SOURCE_VOTE, "Won the charity vote"),
        (SOURCE_MANUAL, "Changed manually"),
        # Charity Partner Workflow (categories doc): a confirmed partner
        # charity locked fundraising to itself — no participant vote.
        (SOURCE_SELF, "Locked to own charity"),
    ]

    org = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="charity_selections")
    # WHICH ROOM CHOSE IT. NULL is the organisation's own choice — every row
    # written before groups could back a cause of their own. Set means this
    # line of the timeline belongs to one group, so a franchise that changes
    # its local cause does not appear to have changed head office's.
    group = models.ForeignKey(
        "Group", on_delete=models.CASCADE, related_name="charity_selections",
        null=True, blank=True,
    )
    # Denormalised from org.season so the timeline is queryable by season directly.
    season = models.ForeignKey("catalog.Season", on_delete=models.PROTECT, related_name="charity_selections")
    charity = models.ForeignKey("catalog.Charity", on_delete=models.PROTECT, related_name="selections")
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES, default=SOURCE_MANUAL)
    effective_from = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-effective_from", "-id"]

    def __str__(self):
        where = f"{self.org.name}/{self.group.name}" if self.group_id else self.org.name
        return f"{where} → {self.charity.name} ({self.season}, {self.source})"


class Notification(models.Model):
    """An in-app notification — the popup + bell-panel side of what email
    delivers. Kept after dismissal so the panel doubles as a small feed of
    what the admin has said.
    """

    KIND_ELECTION_OPEN = "election_open"
    KIND_ELECTION_RESULT = "election_result"
    KIND_ELECTION_SCHEDULED = "election_sched"
    # Not a result — a job. The captain has to do something before there is
    # a result at all, so it must not be filed under "election result".
    KIND_ELECTION_TIED = "election_tied"
    KIND_ADMIN_NOTE = "admin_note"
    KIND_WALL_REPLY = "wall_reply"
    KIND_WALL_POST = "wall_post"
    # A message thread moved — see orgs.notifications.notify_new_message.
    # Distinct from ADMIN_NOTE, which is a one-way announcement: this is a
    # conversation you are in, and the bell has to be able to say which of the
    # two it is before you open it.
    KIND_MESSAGE = "message"
    # Joining is a conversation with an admin, not an instant action, so each
    # step of it reports back here — otherwise the wait after "Ask to join"
    # looks like nothing happened.
    KIND_JOIN_REQUESTED = "join_requested"
    KIND_JOIN_REVIEW = "join_review"
    KIND_JOIN_APPROVED = "join_approved"
    KIND_JOIN_DECLINED = "join_declined"
    KIND_CHOICES = [
        (KIND_ELECTION_OPEN, "Charity election open"),
        (KIND_ELECTION_RESULT, "Charity election result"),
        (KIND_ELECTION_SCHEDULED, "Charity election scheduled"),
        (KIND_ELECTION_TIED, "Charity election tied"),
        (KIND_ADMIN_NOTE, "Note from your admin"),
        (KIND_WALL_REPLY, "Reply to your post"),
        (KIND_WALL_POST, "New post on your Wall"),
        (KIND_MESSAGE, "New message"),
        (KIND_JOIN_REQUESTED, "Join request sent"),
        (KIND_JOIN_REVIEW, "Join request to review"),
        (KIND_JOIN_APPROVED, "Join request approved"),
        (KIND_JOIN_DECLINED, "Join request declined"),
    ]

    # Bell-panel icon + accent per kind, so the panel scans at a glance.
    ICONS = {
        KIND_ELECTION_OPEN: "ic-vote",
        KIND_ELECTION_RESULT: "ic-vote",
        KIND_ELECTION_SCHEDULED: "ic-calendar",
        KIND_ELECTION_TIED: "ic-vote",
        KIND_ADMIN_NOTE: "ic-msg",
        KIND_WALL_REPLY: "ic-msg",
        KIND_WALL_POST: "ic-flame",
        KIND_MESSAGE: "ic-mail",
        KIND_JOIN_REQUESTED: "ic-clock",
        KIND_JOIN_REVIEW: "ic-people",
        KIND_JOIN_APPROVED: "ic-check",
        KIND_JOIN_DECLINED: "ic-msg",
    }

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    org = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="notifications", null=True, blank=True)
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default=KIND_ADMIN_NOTE)
    title = models.CharField(max_length=200)
    message = models.TextField(blank=True)
    link_url = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)
    # Dismissed = the popup was cleared; the row stays visible in the panel.
    dismissed_at = models.DateTimeField(null=True, blank=True)
    # ANNOUNCED = this one has had its turn at the bell, and will not get
    # another. Its own field rather than reusing read_at or dismissed_at,
    # because it is a third, genuinely different question:
    #
    #   read_at       did they look at it
    #   dismissed_at  did they push it away
    #   announced_at  has the interface already said it out loud
    #
    # The ticker used to loop the undismissed ones forever, so anything you
    # opened but never explicitly closed came round again on the next page
    # load — the client's report was "he keeps getting the notification pop-up
    # on things he already opened". Marking a turn as taken is what stops it,
    # and it must not imply the other two: a notification that popped while
    # you were looking elsewhere is still unread, and the bell's count is the
    # thing that has to go on saying so.
    announced_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_kind_display()} → {self.user}"

    @property
    def is_unread(self) -> bool:
        return self.read_at is None

    @property
    def icon(self) -> str:
        return self.ICONS.get(self.kind, "ic-msg")


class WallPost(models.Model):
    """A post on a group's Wall — the members-only in-app feed.

    Private to the org by default: every read and write goes through a
    membership check. The ONE exception is is_public, which the author sets
    themselves on the composer ("also show this on the public wall"). A post
    reaches the public /wall/ page only when the author opted that post in
    AND the group's manager opted the group into public listing — two
    separate consents, either of which revokes it (see public_feed()).

    kind="recap" is the Group Recap card (docs/ai-group-recap-spec.md §2: one
    per round, pinned at the top of the feed, author=None). Its leaderboard
    and conversation starters hang off the RoundRecap row below.
    """

    KIND_MEMBER = "member"
    KIND_SYSTEM = "system"
    KIND_RECAP = "recap"
    KIND_GAME = "game"
    KIND_CHOICES = [
        (KIND_MEMBER, "Member post"),
        (KIND_SYSTEM, "GoodTip update"),
        (KIND_GAME, "Game recap"),
        (KIND_RECAP, "AI Group Recap"),
    ]

    org = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="wall_posts")
    # Which wall this is on. NULL is the organisation's own, the same way it
    # means the organisation on Tip — one rule for "where was this made", not
    # two.
    #
    # A group's wall is private to that group. Its posts never reach the
    # organisation's feed and can never be shared publicly: the public wall is
    # a shop window for the organisation, and a sub-team's chatter is not the
    # organisation speaking. That is enforced in the view rather than left to
    # the composer to remember.
    group = models.ForeignKey(
        "Group", on_delete=models.CASCADE,
        related_name="wall_posts", null=True, blank=True,
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        null=True, blank=True, related_name="wall_posts",
    )
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default=KIND_MEMBER)
    body = models.TextField(max_length=500)
    # Optional: the author's own pick this post talks up — renders as a
    # "★ Pies to win" chip so reacting to the games you tipped is one tap.
    tip = models.ForeignKey(
        "tipping.Tip", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="wall_posts",
    )
    # WHICH COMPETITION'S ROOM this was said in (Sep 2026: the Wall became
    # rooms by competition, laid out like Messages — "I click NRL, then I find
    # NRL where I can chat and see the group recap"). NULL is the
    # all-competitions room, which is where every post written before the rooms
    # existed now lives. A recap's room is its round's series, not this field.
    series = models.ForeignKey(
        "catalog.Series", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="wall_posts",
    )
    # A PICTURE WITH THE POST (client, 9 Nov 2026: "image icons ... in the chat
    # box, just like WhatsApp"). Shown first, with the words under it as a
    # caption. Member posts only; checked for type and size on the way in.
    image = models.ImageField(upload_to="wall/%Y/%m/", blank=True)
    # A FINAL WHISTLE STORY'S CONVERSATION IN THIS ROOM (11 Nov 2026). The story
    # is written once for everyone (tipping.MatchStory); this row exists only
    # once somebody here replies or reacts, and carries that room's thread.
    story = models.ForeignKey("tipping.MatchStory", on_delete=models.CASCADE,
                              null=True, blank=True, related_name="wall_anchors")
    created_at = models.DateTimeField(auto_now_add=True)
    # Stamped the first time its author changes it. Only ever a member post:
    # a recap or a system card has no author to edit it, which is what makes
    # it worth trusting as the record of a round.
    edited_at = models.DateTimeField(null=True, blank=True)
    # Admin hide (recap spec §11): gone from the feed, data kept.
    is_hidden = models.BooleanField(default=False)
    # Author's own choice, per post, default off — never inherited from a
    # previous post and never set on their behalf.
    is_public = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["org", "-created_at"]),
            models.Index(fields=["group", "-created_at"]),
            models.Index(fields=["is_public", "-created_at"]),
        ]

    def __str__(self):
        who = self.author or "GoodTip"
        return f"{who} on {self.org.name} wall ({self.kind})"

    @classmethod
    def public_feed(cls):
        """Every post cleared for the world: the author opted this post in and
        the group is publicly listed. Both consents are live — revoking either
        pulls the post off the public page on the next request.

        System and recap cards stay out of it: they carry a group's internal
        numbers (ladder moves, donation totals) that nobody consented to
        publish.
        """
        return (
            cls.objects.filter(
                is_public=True,
                is_hidden=False,
                kind=cls.KIND_MEMBER,
                org__is_public_listed=True,
                author__isnull=False,
            )
            .select_related(
                "author", "org", "org__organisation_type", "org__season",
                "tip__match__home_team", "tip__match__away_team",
            )
            # The card prints the group's category and competitions, so pull
            # them in one go rather than per post.
            .prefetch_related("org__sub_categories", "org__competitions")
            .annotate(reaction_total=models.Count("reactions", distinct=True))
        )


class RoundRecap(models.Model):
    """One Group Recap per (org, round) — docs/ai-group-recap-spec.md.

    The row is the idempotency lock: generation skips any pair that already
    has one, so a recap is never silently rewritten (§3 — if an admin
    corrects a result, flag needs_review instead of regenerating).

    The leaderboard and talking points are snapshotted here rather than
    recomputed on render, so the card keeps describing the round it was
    written about. A ladder that quietly updates underneath a two-week-old
    recap contradicts the sentence sitting above it.
    """

    org = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="round_recaps")
    # Whose round this is a recap of. NULL is the organisation's own, matching
    # Tip and WallPost — a group's recap reads a group's tips and lands on a
    # group's wall.
    group = models.ForeignKey(
        "Group", on_delete=models.CASCADE,
        related_name="round_recaps", null=True, blank=True,
    )
    round = models.ForeignKey("tipping.Round", on_delete=models.CASCADE, related_name="recaps")
    post = models.OneToOneField(
        WallPost, on_delete=models.SET_NULL, null=True, blank=True, related_name="recap",
    )
    # True when the round was too thin for the writer to find two sentences in
    # and the plain factual line went up instead (§10).
    fallback_used = models.BooleanField(default=False)
    # Which version of orgs.recaps wrote this card (RECAP_ENGINE).
    model_used = models.CharField(max_length=60, blank=True)
    # Season table as it stood at this round: [{name, rank, season_points,
    # round_points, moved, tipped_this_round}, ...]
    leaderboard = models.JSONField(default=list, blank=True)
    # Openers for the thread underneath. Offered to members to send, never
    # posted by anyone: nothing on the Wall speaks in a member's voice.
    talking_points = models.JSONField(default=list, blank=True)
    # Set when a result correction touches this round after the recap posted
    # (§3): surfaced to the admin rather than silently regenerated.
    needs_review = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


    # The match-day photograph a recap wears (client, 9 Nov 2026). The site's
    # own pictures of the ground and the ball, never a team's or a player's,
    # so there is no question of whose image it is. Varied by round number so
    # a run of recaps does not repeat one picture.
    SCENES = {
        "afl": ["afl-ball-grass.jpg", "afl-goal-posts.jpg", "afl-ground.jpg", "mcg-match.jpg", "afl-posts-mcg.jpg", "afl-ball.jpg"],
        "nrl": ["nrl-ball-grass.jpg", "nrl-goal-posts.jpg", "nrl-ground-dusk.jpg", "nrl-posts-sunset.jpg", "nrl-scoreboard.jpg", "nrl-players-fans.jpg"],
        None: ["stadium-lights-grass.jpg", "stadium-panorama.jpg", "mcg-stadium.jpg", "aussie-crowd-flag.jpg"],
    }
    SCENE_FAMILY = {"afl": "afl", "aflw": "afl", "nrl": "nrl", "nrlw": "nrl", "state-of-origin": "nrl"}

    @property
    def scene(self) -> str:
        pool = self.SCENES[self.SCENE_FAMILY.get(self.round.series.slug)]
        return "img/scenes/" + pool[((self.round.round_number or 0) + (self.pk or 0)) % len(pool)]
    class Meta:
        # Two constraints, not one unique_together, for the same reason as Tip:
        # `group` is nullable and Postgres treats every NULL as distinct, so a
        # single unique_together over (org, round, group) would enforce nothing
        # for the organisation's own recap — the exact case that was covered
        # before — and a second generate_recaps run would post a duplicate card
        # to the Wall rather than being turned away.
        constraints = [
            models.UniqueConstraint(
                fields=["org", "round", "group"],
                condition=models.Q(group__isnull=False),
                name="uniq_recap_per_group_round",
            ),
            models.UniqueConstraint(
                fields=["org", "round"],
                condition=models.Q(group__isnull=True),
                name="uniq_recap_per_org_round",
            ),
        ]

    def __str__(self):
        where = self.group.name if self.group_id else self.org.name
        return f"Recap R{self.round.round_number} — {where}"


class WallReply(models.Model):
    """A reply under a wall post.

    Two ways in, with different trust:

    * A signed-in member of the post's org — posts straight into the thread,
      exactly like the post itself.
    * A visitor on the public /wall/ page — leaves a name and an email and the
      reply is held (is_approved=False) until a staffer clears it in the admin.
      Nothing an anonymous visitor types appears on a public marketing page
      before a human has read it.

    Guest email is contact detail for moderation, never rendered anywhere.
    """

    post = models.ForeignKey(WallPost, on_delete=models.CASCADE, related_name="replies")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        null=True, blank=True, related_name="wall_replies",
    )
    guest_name = models.CharField(max_length=80, blank=True)
    guest_email = models.EmailField(blank=True)
    # Which reply in the thread this one answers, when it answers one in
    # particular. Same idea and same reasoning as Message.reply_to: under a
    # post with a dozen replies, "nah he's cooked" is only an answer if you can
    # see what it is an answer to.
    #
    # Only ever another reply on the SAME post — enforced in the view, because
    # a self-FK cannot express it. Replying to the post itself is the default
    # and is represented by NULL, not by pointing at something.
    reply_to = models.ForeignKey(
        "self", on_delete=models.SET_NULL,
        related_name="replies", null=True, blank=True,
    )
    body = models.TextField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)
    # Stamped the first time the author changes it. Same reasoning as
    # Message.edited_at: a reply that can be rewritten under the answer to it
    # has to say that it was.
    edited_at = models.DateTimeField(null=True, blank=True)
    # Members are approved on arrival; guests wait for a staff review.
    is_approved = models.BooleanField(default=True)
    is_hidden = models.BooleanField(default=False)
    # Kept for rate-limiting and abuse follow-up on guest replies only.
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["post", "created_at"])]
        verbose_name_plural = "wall replies"

    def __str__(self):
        return f"{self.display_name} on #{self.post_id}"

    @property
    def is_guest(self) -> bool:
        return self.author_id is None

    @property
    def display_name(self) -> str:
        if self.author_id:
            return self.author.display_name
        return self.guest_name or "Guest"

    @property
    def initials(self) -> str:
        from goodtip.monogram import monogram

        return monogram(self.display_name)

    @property
    def quote(self) -> str:
        """One line of this reply, for the block that quotes it.

        Same shape and same job as Message.quote, so the reply control on the
        Wall and the one in a message thread show the reader the same thing.
        """
        text = (self.body or "").strip()
        return text[:120] + ("\u2026" if len(text) > 120 else "")


class WallReaction(models.Model):
    """One member's emoji reaction to one wall post. Toggled, not stacked —
    a member can add each emoji to a post once.
    """

    EMOJI_CHOICES = [
        ("fire", "🔥"),
        ("laugh", "😂"),
        ("heart", "❤️"),
        ("clap", "👏"),
        ("eyes", "👀"),
    ]

    post = models.ForeignKey(WallPost, on_delete=models.CASCADE, related_name="reactions")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="wall_reactions")
    emoji = models.CharField(max_length=8, choices=EMOJI_CHOICES)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("post", "user", "emoji")

    def __str__(self):
        return f"{self.user} {self.get_emoji_display()} on #{self.post_id}"


class WorkEmailVerification(models.Model):
    """Proof that whoever is creating an organisation actually works there.

    The claim is "I am at acme.com.au". The evidence is a six-digit code sent
    to an address at that domain: if you can read mail there, you are inside
    the organisation, which is the only thing we can check without asking a
    human. The stated role is context for the GoodTip team, never a permission.

    Built to the same three limits as accounts.LoginCode, for the same reason
    six digits is only 1,000,000 possibilities: short lifetime, hard attempt
    cap, single use. Two more limits matter here because the address is chosen
    by the person being checked rather than already on file:

      * resends are throttled and capped, so this cannot be used to post mail
        at an address the sender does not control, and
      * the code is bound to the exact address it was sent to. Changing the
        email means a new code, so a code mailed to sam@acme.com.au can never
        be redeemed against a different address.
    """

    # An hour, not the sign-in code's fifteen minutes. This code is not
    # racing a person who is sitting at their own inbox — it is racing a
    # corporate mail gateway. A tester's went to a university on 27 Aug 2026:
    # Postmark handed it to their Cisco gateway two seconds after the button
    # was pressed, and it surfaced in the inbox four hours later, long dead.
    # We cannot make somebody else's filter faster; we can stop it costing the
    # signup. Nothing else about the check is loosened — still six digits,
    # still hashed, still single-use, still five attempts, still bound to the
    # one address it was mailed to, so the window is the only thing that grew.
    TTL = timedelta(minutes=60)
    MAX_ATTEMPTS = 5
    MAX_SENDS = 5
    RESEND_AFTER = timedelta(seconds=60)

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="work_email_verifications",
    )
    # Null while the wizard is still a draft: the org does not exist yet, and
    # this is the check that decides whether it should.
    org = models.ForeignKey(
        Organisation, on_delete=models.CASCADE, null=True, blank=True,
        related_name="work_email_verifications",
    )
    role = models.CharField(max_length=120)
    domain = models.CharField(max_length=253)
    email = models.EmailField()
    code_hash = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    sends = models.PositiveSmallIntegerField(default=1)
    last_sent_at = models.DateTimeField(default=timezone.now)
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "verified_at"])]

    def __str__(self):
        return f"{self.email} ({'verified' if self.verified_at else 'pending'})"

    @classmethod
    def issue(cls, *, user, role, domain, email) -> tuple["WorkEmailVerification", str]:
        """Start a fresh check, returning the row and the plaintext to email.

        Any earlier unverified attempt by this user is discarded first. Two
        live codes at once is how someone ends up verifying a domain they
        typed two minutes ago and then changed their mind about.
        """
        cls.objects.filter(user=user, verified_at__isnull=True).delete()
        code = f"{secrets.randbelow(1_000_000):06d}"
        row = cls.objects.create(
            user=user,
            role=(role or "").strip(),
            domain=domain,
            email=email,
            code_hash=make_password(code),
            expires_at=timezone.now() + cls.TTL,
        )
        return row, code

    @property
    def ttl_minutes(self) -> int:
        """The window, for the screens and emails that quote it.

        Said in one place because it was said in three, and two of them were
        the literal "15 minutes" that would have gone on being wrong the
        moment TTL moved.
        """
        return int(self.TTL.total_seconds() // 60)

    @property
    def is_verified(self) -> bool:
        return self.verified_at is not None

    @property
    def is_usable(self) -> bool:
        return (
            self.verified_at is None
            and self.attempts < self.MAX_ATTEMPTS
            and timezone.now() < self.expires_at
        )

    @property
    def can_resend(self) -> bool:
        return (
            self.verified_at is None
            and self.sends < self.MAX_SENDS
            and timezone.now() >= self.last_sent_at + self.RESEND_AFTER
        )

    @property
    def resend_wait_seconds(self) -> int:
        """Whole seconds until a resend is allowed, for the countdown."""
        if self.verified_at or self.sends >= self.MAX_SENDS:
            return 0
        remaining = (self.last_sent_at + self.RESEND_AFTER) - timezone.now()
        return max(0, int(remaining.total_seconds()) + 1)

    def reissue(self) -> str:
        """Send the same check again with a NEW code.

        Reusing the old code would mean a resend extends its life indefinitely,
        which quietly undoes the TTL. Callers must check can_resend first.
        """
        code = f"{secrets.randbelow(1_000_000):06d}"
        self.code_hash = make_password(code)
        self.expires_at = timezone.now() + self.TTL
        self.attempts = 0
        self.sends += 1
        self.last_sent_at = timezone.now()
        self.save(update_fields=[
            "code_hash", "expires_at", "attempts", "sends", "last_sent_at",
        ])
        return code

    def verify(self, code: str) -> bool:
        """Check a submitted code, counting the attempt either way.

        The attempt is banked before the comparison so a caller that dies
        mid-check cannot be replayed for free guesses.
        """
        if not self.is_usable:
            return False
        self.attempts += 1
        self.save(update_fields=["attempts"])
        if not check_password((code or "").strip(), self.code_hash):
            return False
        self.verified_at = timezone.now()
        self.save(update_fields=["verified_at"])
        return True


class MessageThread(models.Model):
    """A conversation inside one organisation.

    Replaces nothing — the org admin previously had no way to hear from a
    member at all. The public contact form goes to GoodTip the company, not to
    the organisation, so a member with a question about THEIR comp had only the
    Wall, which is a public room and the wrong place to raise a problem.

    Two shapes, one model, because they are the same conversation seen from
    different ends:

    * a member raises something and the admins answer it (KIND_RAISED);
    * an admin sends something out, to everyone or to named people, and any of
      them can reply (KIND_NOTICE).

    Who can read it is `recipients` plus every admin of the org. An empty
    recipients set means "everyone in the organisation" — stored as absence
    rather than as a row per member so that somebody joining next week can read
    the notice that went out today.
    """

    KIND_RAISED = "raised"
    KIND_NOTICE = "notice"
    # THE THREE ROOMS (Sep 2026, client). The model above describes a support
    # channel: a member raises something, the admins answer. What the client
    # asked for is a messaging product — "the way you see in WhatsApp … I can
    # be in a group, see the list of members, be able to text" — organisation
    # rooms, group rooms, and a direct message to one person.
    #
    # Same table, because they are the same conversation with a different
    # audience, and every piece of machinery already built around a thread
    # (bubbles, attachments, quoting, read receipts, notifications, the
    # unread badge) then works on all five kinds without being written twice.
    # What separates them is who may read one, which is `can_read` and nothing
    # else.
    KIND_ORG = "org"
    KIND_GROUP = "group"
    KIND_DIRECT = "direct"
    KIND_CHOICES = [
        (KIND_RAISED, "Raised by a member"),
        (KIND_NOTICE, "Sent by an admin"),
        (KIND_ORG, "Organisation room"),
        (KIND_GROUP, "Group room"),
        (KIND_DIRECT, "Direct message"),
    ]
    #: The kinds that are ordinary chat rather than an admin support ticket.
    #: Used everywhere the two need telling apart — the status chips, the
    #: composer's placeholder, whether "Answered/Closed" means anything.
    ROOM_KINDS = (KIND_ORG, KIND_GROUP, KIND_DIRECT)

    STATUS_OPEN = "open"
    STATUS_ANSWERED = "answered"
    STATUS_CLOSED = "closed"
    STATUS_CHOICES = [
        (STATUS_OPEN, "Open"),
        (STATUS_ANSWERED, "Answered"),
        (STATUS_CLOSED, "Closed"),
    ]

    org = models.ForeignKey(
        Organisation, on_delete=models.CASCADE, related_name="message_threads",
    )
    # Optional: a thread can belong to one group rather than the whole org.
    group = models.ForeignKey(
        "orgs.Group", on_delete=models.CASCADE,
        related_name="message_threads", null=True, blank=True,
    )
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default=KIND_RAISED)
    subject = models.CharField(max_length=160)
    started_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="threads_started",
    )
    # Empty = everyone in the organisation, including people who join later.
    recipients = models.ManyToManyField(
        settings.AUTH_USER_MODEL, related_name="threads_addressed", blank=True,
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_OPEN)
    created_at = models.DateTimeField(default=timezone.now)
    # Denormalised so the inbox can sort by activity without joining and
    # aggregating over every message on every page load.
    last_message_at = models.DateTimeField(default=timezone.now)
    # The one message held at the top of the room. A pin is a property of the
    # ROOM, not of the message — "which message is currently pinned here" is a
    # question with one answer, and a flag on Message would let a careless
    # write produce two.
    #
    # SET_NULL, not CASCADE: deleting the pinned message must unpin the room,
    # not delete the room. related_name="+" because nothing ever needs to ask
    # a message which threads pin it.
    pinned_message = models.ForeignKey(
        "orgs.Message", on_delete=models.SET_NULL,
        related_name="+", null=True, blank=True,
    )

    class Meta:
        ordering = ["-last_message_at"]

    def __str__(self):
        return f"{self.org.name}: {self.subject}"

    @property
    def is_broadcast(self) -> bool:
        return self.kind == self.KIND_NOTICE and not self.recipients.exists()

    @property
    def is_room(self) -> bool:
        """Ordinary chat, as opposed to a member/admin support thread."""
        return self.kind in self.ROOM_KINDS

    def other_party(self, user):
        """In a direct message, the person who is not you.

        Returns None for every other kind, because "the other party" is only a
        question a two-person conversation has an answer to.
        """
        if self.kind != self.KIND_DIRECT:
            return None
        if self.started_by_id != getattr(user, "id", None):
            return self.started_by
        return self.recipients.first()

    def can_read(self, user, *, membership=...) -> bool:
        """Admins of the org see everything in it; a member sees their own.

        Deliberately not "anyone in the org sees everything": a member raising
        a problem with their own participation is entitled to have that read by
        the admins and not by the rest of the room.

        `membership` lets a caller that already holds the OrgMember row hand it
        over. The member's inbox spans every organisation they belong to and
        asks this of every thread; without it that is one SELECT per thread for
        rows the caller fetched in a single query before the loop started. Pass
        None to mean "checked, and they are not a member" — hence the `...`
        default, since None is a real answer here rather than an absent one.
        """
        if not (user and user.is_authenticated):
            return False
        if membership is ...:
            membership = OrgMember.objects.filter(org_id=self.org_id, user=user).first()
        if membership is None:
            return False

        # ---- the three rooms ------------------------------------------------
        # Checked BEFORE the admin shortcut below, on purpose. An organisation
        # admin can read every support thread in their organisation because
        # that is what those threads are for — they are addressed to the
        # admins. A group's chat and two members' direct messages are not
        # addressed to them, and "I run the comp" is not a reason to be able
        # to read a conversation nobody sent you. An admin who needs to be in
        # a group's room joins the group, which is visible to everyone in it.
        if self.kind == self.KIND_ORG:
            # Everyone in the organisation. Membership is already proven.
            return True
        if self.kind == self.KIND_GROUP:
            return GroupMember.objects.filter(
                group_id=self.group_id, user_id=user.id,
            ).exists()
        if self.kind == self.KIND_DIRECT:
            return (
                self.started_by_id == user.id
                or self.recipients.filter(pk=user.pk).exists()
            )

        if membership.can_manage:
            return True
        if self.started_by_id == user.id:
            return True
        if self.kind == self.KIND_NOTICE:
            # A notice with no named recipients went to the whole organisation.
            return not self.recipients.exists() or self.recipients.filter(pk=user.pk).exists()
        return False


class Message(models.Model):
    """One entry in a thread."""

    thread = models.ForeignKey(
        MessageThread, on_delete=models.CASCADE, related_name="messages",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="org_messages",
    )
    body = models.TextField(blank=True)
    # The message this one answers, when it answers one in particular.
    #
    # A thread is a conversation, and once it is more than four messages long
    # "Yes, that's right" stops being an answer to anything you can point at.
    # Every chat app people already use solves this the same way — you pick the
    # message and your reply carries a quote of it — so the model has to be
    # able to say which message that was.
    #
    # SET_NULL rather than CASCADE: deleting a message must not take the
    # replies to it with it. The quote block simply stops rendering, which is
    # the honest outcome — the reply is still something somebody said.
    reply_to = models.ForeignKey(
        "self", on_delete=models.SET_NULL,
        related_name="replies", null=True, blank=True,
    )
    created_at = models.DateTimeField(default=timezone.now)
    # CLIENT, 17 SEP 2026: "is there a way messages can be edited or deleted
    # from the chat?" There was not. Both are now here, and both leave a mark.
    #
    # An edit is stamped rather than silent. A conversation where what somebody
    # said can change underneath a reply to it is a conversation you cannot
    # trust, so the bubble says "edited" from the first change onwards; what it
    # used to say is not kept, because nothing in this product has a use for an
    # old draft and storing one is storing something nobody asked us to.
    edited_at = models.DateTimeField(null=True, blank=True)
    # A DELETE IS A TOMBSTONE, NOT A HOLE. The row stays, the words go, and
    # the bubble reads "This message was deleted".
    #
    # Deleting it outright was the obvious alternative and it is wrong in a
    # group room: replies quote the message they answer, and a thread that
    # silently loses its third message leaves four answers to nothing. It also
    # takes the other side's memory of the conversation away without telling
    # them anything happened, which is the thing people find alarming about
    # deletion in chat apps that do it.
    deleted_at = models.DateTimeField(null=True, blank=True)
    # Whose decision it was. An author clearing their own line and an admin
    # taking somebody else's down are different acts, and only one of them is
    # anybody else's business to ask about later.
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="messages_deleted",
    )
    # Who has opened the thread since this landed. A read *receipt* per message
    # rather than a per-thread pointer, so "3 unread" stays correct when an
    # admin answers a thread the member had already caught up on.
    read_by = models.ManyToManyField(
        settings.AUTH_USER_MODEL, related_name="messages_read", blank=True,
    )

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.author}: {self.body[:40]}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # Keep the thread's sort key honest.
        MessageThread.objects.filter(pk=self.thread_id).update(
            last_message_at=self.created_at,
        )

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None

    @property
    def is_edited(self) -> bool:
        return self.edited_at is not None

    def can_edit(self, user) -> bool:
        """Only the author, and only while there is something to edit.

        Not an admin. Hiding what somebody said is a moderation power and this
        product already has it below; PUTTING WORDS IN THEIR MOUTH is not, and
        an edit control that let one member rewrite another's message while
        leaving their name on it would do exactly that.

        An attachment-only message has nothing to type over, and a deleted one
        has nothing left at all.
        """
        if not user or not user.is_authenticated or self.is_deleted:
            return False
        return self.author_id == user.id and bool((self.body or "").strip())

    def can_remove(self, user, *, viewer_is_admin: bool | None = None) -> bool:
        """The author, or whoever runs the organisation the thread belongs to.

        Same rule as the Wall, deliberately: a member who has learned that they
        can take their own post down should not have to discover separately
        whether the same is true in a message.

        ``viewer_is_admin`` is the same question asked once for a whole thread
        rather than once per bubble. Drawing a two-hundred-message room would
        otherwise run two hundred identical membership queries to decide
        whether to show two hundred copies of the same control. Left unset, it
        answers the question itself, so a caller holding one message does not
        have to know any of this.
        """
        if not user or not user.is_authenticated or self.is_deleted:
            return False
        if self.author_id == user.id:
            return True
        if viewer_is_admin is None:
            viewer_is_admin = self.thread.org.members.filter(
                user=user, role__in=(OrgMember.ROLE_MANAGER, OrgMember.ROLE_BOTH),
            ).exists()
        return viewer_is_admin

    @property
    def quote(self) -> str:
        """One line of this message, for the reply block that quotes it.

        Falls back to naming the attachment when there are no words, because a
        reply to a photo quoting an empty string reads as a bug.
        """
        if self.is_deleted:
            return "This message was deleted"
        text = (self.body or "").strip()
        if text:
            return text[:120] + ("\u2026" if len(text) > 120 else "")
        first = self.attachments.first()
        if first is not None:
            return first.original_name
        return "\u2026"


def message_attachment_path(instance, filename):
    """Where an uploaded file lands.

    The name on disk is a UUID, never the name the uploader typed. Two people
    attaching "screenshot.png" to the same thread must not collide, and a
    filename that arrives from a browser is attacker-controlled — keeping it
    only as a label in the database means nothing from outside ever reaches
    the filesystem. Foldered by thread so a thread's files can be found.
    """
    suffix = Path(filename).suffix.lower()[:12]
    return f"message_files/{instance.message.thread_id}/{uuid.uuid4().hex}{suffix}"


class MessageAttachment(models.Model):
    """A file sent with a message.

    NEVER SERVED FROM /media/. Everything else this system stores as a file is
    a profile photo or an organisation logo — things whose whole purpose is to
    be shown to other people, where an unguessable URL is protection enough.
    This is the opposite: the thread it hangs off is private to its author and
    the organisation's admins by design (MessageThread.can_read), and a URL
    that anybody who has it can fetch would quietly undo that. It goes out
    through a view that asks can_read first — see orgs.views.message_file.
    """

    # What the composer accepts. An allowlist, not a blocklist: the question
    # "is this dangerous" has no reliable answer, and "is this one of the
    # handful of things people actually attach to a message about a tipping
    # comp" does.
    ALLOWED_SUFFIXES = {
        ".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic",
        # Video, added Sep 2026: "the chat box having that pip that makes you
        # attach images and videos". Three containers rather than every format
        # that exists — these are what a phone camera produces and what a
        # browser will play back without a plugin, and an allowlist whose
        # entries cannot be rendered is not doing anybody a favour.
        ".mp4", ".mov", ".webm",
        # Audio, added Sep 2026 for voice notes. A browser's MediaRecorder
        # produces webm/opus on Chrome and Firefox and mp4/aac on Safari, and
        # nothing lets you choose — so both have to be accepted, along with
        # the ordinary audio files somebody might attach by hand.
        ".m4a", ".mp3", ".ogg", ".oga", ".wav",
        ".pdf", ".txt", ".csv", ".doc", ".docx", ".xls", ".xlsx",
    }
    #: Suffixes the bubble plays inline rather than offering as a download.
    VIDEO_SUFFIXES = {".mp4", ".mov", ".webm"}
    IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
    #: Suffixes that get an audio player. `.webm` and `.mp4` are deliberately
    #: NOT here even though a voice note may arrive in one of them: the same
    #: container carries video, and a suffix cannot tell them apart. What
    #: decides for a voice note is `is_voice`, set by the composer that
    #: recorded it — see `is_audio`.
    AUDIO_SUFFIXES = {".m4a", ".mp3", ".ogg", ".oga", ".wav"}
    MAX_BYTES = 8 * 1024 * 1024      # 8 MB per file
    #: Video is the one thing here that is routinely bigger than a document and
    #: is also the thing people most want to send from a phone. 8 MB is about
    #: six seconds of 1080p, which is not a clip of anything. Its own ceiling
    #: rather than raising the general one, because nothing else needs it.
    MAX_VIDEO_BYTES = 40 * 1024 * 1024
    MAX_PER_MESSAGE = 4
    #: The ceiling the client set on a voice note: "max of 1 and half of a
    #: minute". Enforced in the recorder, which stops at it, and again here,
    #: because a limit only the browser knows is a convenience and not a rule.
    MAX_VOICE_SECONDS = 90

    @classmethod
    def limit_for(cls, filename: str) -> int:
        """The size ceiling that applies to one file, by suffix."""
        return (
            cls.MAX_VIDEO_BYTES
            if Path(filename).suffix.lower() in cls.VIDEO_SUFFIXES
            else cls.MAX_BYTES
        )

    message = models.ForeignKey(
        Message, on_delete=models.CASCADE, related_name="attachments",
    )
    file = models.FileField(upload_to=message_attachment_path)
    # The name the sender saw, kept for display and for the download's
    # Content-Disposition. Not used to build the path — see above.
    original_name = models.CharField(max_length=200)
    content_type = models.CharField(max_length=100, blank=True)
    size = models.PositiveIntegerField(default=0)
    # RECORDED IN THE PAGE, not picked from a disk. Stored as a flag rather
    # than inferred from the suffix because it cannot be inferred: a voice
    # note off Chrome is a .webm, which is also what a video clip is, and the
    # two want completely different bubbles. The composer knows which one it
    # just made, so it is the composer that says so.
    is_voice = models.BooleanField(default=False)
    # How long it runs, in whole seconds, as the recorder measured it. Kept so
    # the player can print "0:47" before the file has been fetched — a row of
    # voice notes that all say "0:00" until you press them is not a playlist.
    duration_s = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.original_name

    @property
    def is_image(self) -> bool:
        """Whether to show it or link to it.

        Decided on the SUFFIX, not on the content type the browser claimed.
        The stored type is whatever the uploading client said it was, and
        `<img src>` on a file that turns out not to be an image is a broken
        icon in the middle of a conversation.
        """
        return Path(self.original_name).suffix.lower() in self.IMAGE_SUFFIXES

    @property
    def is_video(self) -> bool:
        """Same question, same reasoning, for the <video> element.

        A voice note recorded in Chrome is a .webm and in Safari an .mp4, so
        the suffix alone would draw a black 16:9 video player around a piece of
        audio. `is_voice` wins.
        """
        if self.is_voice:
            return False
        return Path(self.original_name).suffix.lower() in self.VIDEO_SUFFIXES

    @property
    def is_audio(self) -> bool:
        """Whether the bubble draws a player rather than a file chip."""
        return self.is_voice or (
            Path(self.original_name).suffix.lower() in self.AUDIO_SUFFIXES
        )

    @property
    def audio_type(self) -> str:
        """The MIME type to hand <audio>, from what we actually know.

        For a recording that is the content type the browser reported when it
        made the blob, which is the only reliable description of it — the
        suffix was chosen by us from that same string. For a file somebody
        attached, the suffix.
        """
        if self.is_voice and self.content_type:
            # "audio/webm;codecs=opus" — the parameters are correct but some
            # players are fussier about them than about the type itself.
            return self.content_type.split(";")[0].strip()
        return {
            ".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav",
            ".ogg": "audio/ogg", ".oga": "audio/ogg",
        }.get(Path(self.original_name).suffix.lower(), "audio/mpeg")

    @property
    def duration_label(self) -> str:
        """m:ss, the way every voice note anybody has seen is labelled."""
        total = self.duration_s or 0
        return f"{total // 60}:{total % 60:02d}"

    @property
    def video_type(self) -> str:
        """The MIME type to hand <source>, derived from the suffix we trust.

        .mov is served as video/mp4 on purpose: QuickTime files off an iPhone
        are almost always H.264 in an MP4-compatible container, and browsers
        that would play the same bytes labelled video/mp4 refuse them labelled
        video/quicktime.
        """
        suffix = Path(self.original_name).suffix.lower()
        return "video/webm" if suffix == ".webm" else "video/mp4"

    @property
    def size_label(self) -> str:
        n = self.size or 0
        if n < 1024:
            return f"{n} B"
        if n < 1024 * 1024:
            return f"{n / 1024:.0f} KB"
        return f"{n / (1024 * 1024):.1f} MB"


class MessageReaction(models.Model):
    """One person's one emoji on one message.

    A ROW PER PERSON, not a counter on the message. A count cannot answer the
    two questions the interface actually asks — "have I already reacted with
    this?" (so the chip can be drawn as pressed, and pressing it again takes
    it back) and "who reacted?" — and a counter has no way to be undone
    correctly when two people press at once.

    Same shape as WallReaction, deliberately: they are the same gesture in two
    rooms, and a reader who has used one should find the other behaves
    identically.
    """

    #: What the picker offers. A short, fixed set rather than every emoji
    #: there is: the chips sit under a message and have to stay scannable, and
    #: an open field turns a row of reactions into a second conversation.
    CHOICES = ["\U0001F525", "\U0001F49A", "\U0001F44D", "\U0001F602", "\U0001F62E", "\U0001F622"]

    message = models.ForeignKey(
        Message, on_delete=models.CASCADE, related_name="reactions",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="message_reactions",
    )
    emoji = models.CharField(max_length=8)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            # One of each emoji per person per message. Pressing a chip twice
            # is a toggle, and without this a double-click posts two rows and
            # the count reads 2 for one person.
            models.UniqueConstraint(
                fields=["message", "user", "emoji"], name="uniq_message_reaction",
            ),
        ]

    def __str__(self):
        return f"{self.user} {self.emoji} #{self.message_id}"


class ChatFlag(models.Model):
    """A message somebody — or something — thinks needs a human's eye.

    TWO SOURCES, ONE QUEUE. Prefect raises most of these; a member can raise one
    too ("apart from the prefect, the member can also report a member to the
    group admin or organisation admin — so the difference is this is now raised
    by the member and not the prefect AI"). They share a queue because the
    reviewer's job is identical, and `raised_by` is what tells them apart: NULL
    is Prefect, a user is a person who was in the room.

    A flag is a REQUEST FOR REVIEW and nothing else. Nothing is hidden, nobody is
    suspended and no message is touched by raising one. Every consequence in this
    feature is applied by a person, on purpose: a moderator that acts on its own
    reading would be accusing people in front of the people who run their
    workplace comp, on the strength of a word list.
    """

    SOURCE_PREFECT = "prefect"
    SOURCE_MEMBER = "member"

    STATUS_OPEN = "open"
    STATUS_CLEARED = "cleared"      # looked at, nothing wrong
    STATUS_ACTIONED = "actioned"    # looked at, something was done
    STATUS_CHOICES = [
        (STATUS_OPEN, "Waiting for review"),
        (STATUS_CLEARED, "Not an issue"),
        (STATUS_ACTIONED, "Actioned"),
    ]

    org = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="chat_flags")
    message = models.ForeignKey("orgs.Message", on_delete=models.CASCADE, related_name="flags")
    # Denormalised from the message so the queue can be listed, filtered and
    # counted without walking to the thread and its author on every row.
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="flagged_messages",
    )
    raised_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="raised_flags",
        help_text="The member who reported it. Empty means Prefect found it.",
    )
    category = models.CharField(max_length=20, blank=True)
    score = models.PositiveSmallIntegerField(default=0)
    # What matched, shown to the reviewer verbatim. A queue that says "this
    # looks bad" without saying why is asking somebody to take its word.
    terms = models.JSONField(default=list, blank=True)
    reason = models.TextField(blank=True)
    note = models.TextField(blank=True, help_text="What the reporter said, or the reviewer's note.")

    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_OPEN)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="reviewed_flags",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["org", "status"])]

    def __str__(self):
        who = self.raised_by.display_name if self.raised_by else "Prefect"
        return f"{who} flagged {self.author} in {self.org} ({self.status})"

    @property
    def source(self) -> str:
        return self.SOURCE_MEMBER if self.raised_by_id else self.SOURCE_PREFECT

    @property
    def is_open(self) -> bool:
        return self.status == self.STATUS_OPEN


class PrefectAllowance(models.Model):
    """A phrase this organisation has said is fine here.

    THE ONE THING PREFECT LEARNS, and it only ever learns to say less.

    "Be able to learn that that is not an issue, because sometimes friends talk
    like 'what's up you crazy fool' — their friendship is at that level." So when
    a reviewer clears a flag they can add the words that set it off to their
    organisation's allowance, and Prefect stops raising them there.

    SCOPED TO THE ORGANISATION, never globally. One workplace deciding a word is
    ordinary between them says nothing about another, and a shared list would let
    the loosest room set the standard for every other.

    Slurs and sexual terms can be allowed too, because refusing would be us
    overruling an organisation about its own room from outside it — but the queue
    shows what has been allowed, so it is a visible decision rather than a
    silent one.
    """

    org = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="prefect_allowances")
    phrase = models.CharField(max_length=80)
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="prefect_allowances",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["phrase"]
        unique_together = ("org", "phrase")

    def __str__(self):
        return f"{self.org}: “{self.phrase}” is fine"


class MemberSanction(models.Model):
    """A warning, or a period during which somebody may not post.

    "Either sends a warning, can suspend a user for a week, or a month, or just
    till he feels — be also able to uplift the suspension even if the time set is
    not met, and even remove a member from the group or organisation."

    ENDS_AT NULL MEANS UNTIL LIFTED, which is the "till he feels" case and has to
    be a real state rather than a suspension with a date far in the future: the
    two look identical in a database and read very differently to the person
    serving them.

    A LIFT DOES NOT DELETE THE ROW. It stamps lifted_at. An organisation asking
    "has this happened before" needs the answer to survive the moment somebody
    was let back in, and a deleted record answers "no" forever.
    """

    KIND_WARNING = "warning"
    KIND_SUSPENSION = "suspension"
    KIND_CHOICES = [
        (KIND_WARNING, "Warning"),
        (KIND_SUSPENSION, "Suspended from posting"),
    ]

    org = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="sanctions")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sanctions",
    )
    # A suspension can be from one group rather than from the whole
    # organisation — the room where it happened is often the right scope, and
    # locking somebody out of their workplace comp entirely for one bad night is
    # not a proportionate first move.
    group = models.ForeignKey(
        Group, on_delete=models.CASCADE, null=True, blank=True, related_name="sanctions",
    )
    kind = models.CharField(max_length=12, choices=KIND_CHOICES, default=KIND_WARNING)
    reason = models.TextField(blank=True)
    flag = models.ForeignKey(
        ChatFlag, on_delete=models.SET_NULL, null=True, blank=True, related_name="sanctions",
    )
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="issued_sanctions",
    )
    starts_at = models.DateTimeField(default=timezone.now)
    ends_at = models.DateTimeField(
        null=True, blank=True,
        help_text="Empty means it runs until somebody lifts it.",
    )
    lifted_at = models.DateTimeField(null=True, blank=True)
    lifted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="lifted_sanctions",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["org", "user", "kind"])]

    def __str__(self):
        return f"{self.get_kind_display()} — {self.user} in {self.org}"

    @property
    def is_active(self) -> bool:
        """Whether this is silencing anybody right now.

        A warning is a message, not a state — it is never active, which is what
        makes "warn" a safe first move.
        """
        if self.kind != self.KIND_SUSPENSION or self.lifted_at is not None:
            return False
        now = timezone.now()
        if self.starts_at and self.starts_at > now:
            return False
        return self.ends_at is None or self.ends_at > now

    @property
    def until_label(self) -> str:
        if self.lifted_at:
            return "lifted"
        if self.ends_at is None:
            return "until lifted"
        return f"until {self.ends_at:%-d %b %Y}"


class ThreadPreference(models.Model):
    """What ONE person has decided about one conversation.

    ASKED FOR: "just as WhatsApp, I should be able to right click and have
    options like archive chat, mute notifications, pin chat, add favourite,
    clear chat, delete chat, block a user."

    EVERY ONE OF THESE IS PRIVATE TO THE PERSON WHO SET IT, which is the whole
    reason this is a row per (user, thread) rather than fields on the thread. A
    workplace organisation room has forty people in it: one of them muting it
    must not silence it for the other thirty-nine, and one of them clearing it
    must not erase the room's history for anybody.

    That constraint is what makes "delete" honest here. You cannot delete a room
    you share with forty colleagues — nobody in a group chat can, in any product
    that tells the truth — so delete means "take it off my list and forget what
    was in it for me", which is archive and clear together. The messages stay
    where they are for everyone else, and the room comes back to your list the
    moment somebody writes in it again.

    TIMESTAMPS RATHER THAN BOOLEANS, because "when did you pin this" is the
    thing that orders the pinned ones, and `cleared_at` has to be a moment
    anyway — it is the line below which this reader sees nothing.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="thread_prefs",
    )
    thread = models.ForeignKey(
        "orgs.MessageThread", on_delete=models.CASCADE, related_name="prefs",
    )
    pinned_at = models.DateTimeField(null=True, blank=True)
    favourite_at = models.DateTimeField(null=True, blank=True)
    muted_at = models.DateTimeField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    # Everything at or before this moment is not shown to THIS reader. It is
    # not a delete: the messages are untouched and everybody else still has
    # them.
    cleared_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("user", "thread")
        indexes = [models.Index(fields=["user", "archived_at"])]

    def __str__(self):
        return f"{self.user} · thread {self.thread_id}"

    @property
    def is_pinned(self) -> bool:
        return self.pinned_at is not None

    @property
    def is_muted(self) -> bool:
        return self.muted_at is not None

    @property
    def is_archived(self) -> bool:
        return self.archived_at is not None

    @property
    def is_favourite(self) -> bool:
        return self.favourite_at is not None


class MemberBlock(models.Model):
    """One member declining to hear from another.

    SCOPED TO AN ORGANISATION, like the right to message somebody in the first
    place: two people can write to each other because they share a workplace
    comp, so declining that is a decision about the same room rather than about
    the whole product.

    WHAT IT DOES AND WHAT IT DELIBERATELY DOES NOT. It stops direct messages
    between the two — in both directions, because a block that only worked one
    way would let the blocked person keep writing into a conversation the other
    can no longer answer. It does NOT remove either of them from the shared
    rooms: a member cannot silence a colleague in the organisation's own room by
    blocking them, or a falling-out between two people would quietly edit the
    league's chat for one of them.
    """

    org = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="blocks")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="blocks_made",
    )
    blocked = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="blocked_by",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("org", "user", "blocked")
        indexes = [models.Index(fields=["org", "user"])]

    def __str__(self):
        return f"{self.user} blocked {self.blocked} in {self.org}"
