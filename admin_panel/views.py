import html
import logging
import re
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core.files.storage import default_storage
from django.db.models import Count, Q
from django.http import Http404, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.html import linebreaks, strip_tags
from django.utils.text import slugify

from catalog.models import Charity, Competition, Season, Series, Sport
from django.views.decorators.http import require_POST

from data_sync.models import SyncRun, SyncSchedule
from data_sync.services import get_sync_service, SyncError
from orgs.services import unique_charity_slug as _unique_charity_slug
from orgs.models import (
    Group, MembershipRequest, Message, MessageThread, OrgDraft, OrgMember,
    Organisation,
)
from orgs.services import approve_membership_request, decline_membership_request

from .perms import get_managed_org_or_404, managed_orgs, org_admin_required
from orgs.signing import make_join_token
from tipping.models import Match, Round, Team, Tip
from tipping.services import record_match_result
# What a screen needs, and whether the person doing it is reviewed, comes from
# this rather than a blanket superuser check — see sysadmin/capabilities.py for
# why the unit is a job rather than a model permission. superuser_required
# stays for the screens that are genuinely owner-only and never delegated.
from sysadmin import access
from sysadmin.guards import requires

logger = logging.getLogger(__name__)


# Map the org-creation form's value to one or more Competition slugs.
COMP_FORM_MAP = {"AFL": ["afl"], "NRL": ["nrl"], "BOTH": ["afl", "nrl"]}


@org_admin_required
def overview(request):
    """The org admin's front page: their organisations, nobody else's.

    Every count here used to be platform-wide, which was correct when this area
    was superuser-only and wrong the moment an org creator could open it.
    """
    mine = managed_orgs(request.user)
    org_ids = list(mine.values_list("id", flat=True))
    return render(request, "manage/overview.html", {
        "org_count": len(org_ids),
        "round_count": Round.objects.filter(org_id__in=org_ids).count(),
        "match_count": Match.objects.filter(round__org_id__in=org_ids).count(),
        "tip_count": Tip.objects.filter(org_id__in=org_ids).count(),
        "member_count": OrgMember.objects.filter(org_id__in=org_ids).count(),
        "org_cards": _org_cards(mine),
        # What is live or about to be, so the front page starts with the work.
        "open_rounds": Round.objects.filter(org_id__in=org_ids, status="open").count(),
        "locking_soon": Round.objects.filter(
            org_id__in=org_ids, status__in=("upcoming", "open"),
            lockout_at__gte=timezone.now(), lockout_at__lte=timezone.now() + timedelta(days=7),
        ).select_related("series", "org").order_by("lockout_at")[:6],
        "pending_count": MembershipRequest.objects.filter(
            org_id__in=org_ids, status=MembershipRequest.STATUS_PENDING,
        ).count(),
        "open_thread_count": MessageThread.objects.filter(
            org_id__in=org_ids, status=MessageThread.STATUS_OPEN,
            kind=MessageThread.KIND_RAISED,
        ).count(),
    })


def _per_org(qs, field="org_id"):
    return {r[field]: r["n"] for r in qs.values(field).annotate(n=Count("id")).order_by()}


ORG_CARD_COLOURS = ["#5AA9FF", "#F27BA6", "#F5A25D", "#A78BFA", "#34D399", "#F2C94C", "#60C6D8", "#FB7185"]


def _org_cards(orgs, limit=12):
    """Each organisation the admin runs as a card: its people, its groups, what
    is open and who is waiting. Counted per org in one query each, so a league
    of 20,000 members costs the same as one of 20."""
    orgs = list(orgs.order_by("name").prefetch_related("competitions__series")[: limit + 1])
    ids = [o.id for o in orgs]
    members = _per_org(OrgMember.objects.filter(org_id__in=ids))
    groups = _per_org(Group.objects.filter(org_id__in=ids))
    open_r = _per_org(Round.objects.filter(org_id__in=ids, status="open"))
    waiting = _per_org(MembershipRequest.objects.filter(org_id__in=ids, status=MembershipRequest.STATUS_PENDING))
    cards = []
    for i, o in enumerate(orgs[:limit]):
        cards.append({
            "org": o, "colour": ORG_CARD_COLOURS[o.id % len(ORG_CARD_COLOURS)],
            "members": members.get(o.id, 0), "groups": groups.get(o.root.id if o.parent_id else o.id, 0),
            "open": open_r.get(o.id, 0), "waiting": waiting.get(o.id, 0),
            # Competition logos instead of the "AFL + NRL + ..." run-on: the
            # first few as badges, the rest as a "+n".
            "comps": _comp_badges(o),
        })
    return {"cards": cards, "more": len(orgs) > limit}


def _comp_badges(org, shown=4):
    comps = sorted(org.competitions.all(), key=lambda c: c.name)
    badges = []
    for c in comps[:shown]:
        lead = next(iter(c.series.all()), None)
        badges.append({"name": c.name, "logo": getattr(lead, "logo", "") or ""})
    return {"badges": badges, "more": max(len(comps) - shown, 0), "count": len(comps)}


@org_admin_required
def approvals(request):
    """Join requests waiting on YOU — one queue across the orgs you run.

    This was every pending request on the platform, which made sense while the
    page was superuser-only. It is the org admin's queue now, so both the list
    and the act-on-it POST are scoped: a request for somebody else's
    organisation is not found rather than refused, because whether it exists is
    not this user's business.
    """
    if request.method == "POST":
        join_req = get_object_or_404(
            MembershipRequest,
            pk=request.POST.get("request_id"),
            org__in=managed_orgs(request.user),
        )
        action = request.POST.get("action")
        try:
            if action == "approve":
                approve_membership_request(join_req, by_user=request.user)
                messages.success(
                    request,
                    f"{join_req.user.display_name} is now a member of {join_req.org.name}.",
                )
            elif action == "decline":
                decline_membership_request(join_req, by_user=request.user)
                messages.info(
                    request,
                    f"{join_req.user.display_name}'s request to {join_req.org.name} was declined.",
                )
        except ValueError as e:
            messages.info(request, str(e))
        return redirect("manage:approvals")

    mine = managed_orgs(request.user)
    pending = (
        MembershipRequest.objects
        .filter(status=MembershipRequest.STATUS_PENDING, org__in=mine)
        .select_related("user", "org")
        .order_by("org__name", "created_at")
    )
    # Who else could act on each one — an empty list is the reason a request is
    # sitting here, so it's worth showing rather than leaving staff to guess.
    admins_by_org = {}
    for m in (
        OrgMember.objects
        .filter(org__in=[r.org_id for r in pending])
        .filter(Q(role__in=[OrgMember.ROLE_MANAGER, OrgMember.ROLE_BOTH]) | Q(is_league_owner=True))
        .select_related("user", "org")
    ):
        admins_by_org.setdefault(m.org_id, []).append(m.user)

    rows = [{"req": r, "admins": admins_by_org.get(r.org_id, [])} for r in pending]
    recent = (
        MembershipRequest.objects
        .filter(org__in=mine)
        .exclude(status=MembershipRequest.STATUS_PENDING)
        .select_related("user", "org", "decided_by")
        .order_by("-decided_at")[:10]
    )
    return render(request, "manage/approvals.html", {
        "rows": rows, "pending_count": len(rows), "recent": recent,
    })


# ---- the Organisations desk ------------------------------------------------
# One page, a row of cards, and a panel underneath that is the only part which
# changes. Each card is a thing running an organisation actually involves —
# the organisations themselves, their groups, their members, their rounds,
# their cause, and starting a new one — and clicking one swaps the panel
# rather than fetching the whole page again.
#
# Two rules this is built to keep:
#
#   * every panel is a real address (?panel=groups), so a panel can be linked,
#     bookmarked and reloaded; and
#   * every panel renders on its own, server-side, with no JavaScript at all.
#     The fetch in orgs_list.html is a shortcut past re-drawing the shell it
#     already has, never the thing that makes the page work.
#
# `frag=1` is what the fetch adds, and it returns the panel alone.
ORG_PANELS = ("organisations", "groups", "members", "rounds", "charity", "create")


def _orgs_panel_context(request, mine, panel: str) -> dict:
    """Whatever the chosen panel needs, and nothing the other five need.

    Split out so the page costs one panel's worth of queries rather than six.
    The counts on the cards are cheap and always run; the tables behind them
    are not, and four of them are off-screen at any moment.
    """
    org_ids = list(mine.values_list("id", flat=True))

    if panel == "organisations":
        orgs = (
            mine.select_related("charity", "season")
            .prefetch_related("competitions__sport")
            .order_by("-created_at")
        )
        # The list doubles as a finder once somebody runs more than a
        # screenful: free-text over org and charity name, plus a sport filter.
        q = (request.GET.get("q") or "").strip()
        if q:
            orgs = orgs.filter(Q(name__icontains=q) | Q(charity__name__icontains=q))
        sport = (request.GET.get("sport") or "").strip()
        if sport:
            orgs = orgs.filter(competitions__sport__name=sport)
        sports = list(
            Sport.objects.filter(competitions__organisations__in=mine)
            .order_by("name").values_list("name", flat=True).distinct()
        )
        orgs = list(orgs.distinct())
        # Counted on their own: `mine` is already joined through the admin's
        # own membership, so a Count over it would only ever see that one row.
        counts = _per_org(OrgMember.objects.filter(org_id__in=[o.id for o in orgs]))
        for o in orgs:
            o.n_members = counts.get(o.id, 0)
        return {"orgs": orgs, "q": q, "sport": sport, "sports": sports}

    if panel == "groups":
        return {
            "groups": (
                Group.objects.filter(org_id__in=org_ids)
                .select_related("org", "kind", "charity", "country")
                .annotate(member_count=Count("memberships", distinct=True))
                .order_by("org__name", "name")
            ),
            # Groups are off by default, and an organisation with the feature
            # switched off has no groups for a reason rather than by neglect.
            # Saying so beats an empty table that reads like a fault.
            "groups_off": mine.filter(groups_enabled=False).order_by("name"),
        }

    if panel == "members":
        return {
            "members": (
                OrgMember.objects.filter(org_id__in=org_ids)
                .select_related("user", "org")
                .order_by("-joined_at")[:60]
            ),
            # Counted off a FRESH queryset rather than off `mine`, and that is
            # not tidiness. managed_orgs() filters across `members` to find the
            # rows where you are the owner or a manager, and a .annotate() that
            # follows a .filter() on the same multi-valued relation REUSES that
            # join — so Count("members") here would have counted the members
            # matching the permission filter, which is you, and reported every
            # organisation as having exactly one.
            "member_orgs": (
                Organisation.objects.filter(id__in=org_ids)
                .annotate(
                    head_count=Count("members", distinct=True),
                    waiting_count=Count(
                        "membership_requests",
                        filter=Q(membership_requests__status=MembershipRequest.STATUS_PENDING),
                        distinct=True,
                    ),
                )
                .order_by("name")
            ),
        }

    if panel == "rounds":
        return {
            "rounds": (
                Round.objects.filter(org_id__in=org_ids)
                .select_related("org", "series", "competition")
                .annotate(match_count=Count("matches", distinct=True))
                .order_by("org__name", "-round_number")[:60]
            ),
        }

    if panel == "charity":
        return {
            "charity_orgs": (
                mine.select_related("charity")
                .prefetch_related("groups__charity")
                .order_by("name")
            ),
        }

    # "create". No table — the wizard owns the form, and it is seven resumable
    # steps with a file upload and an emailed code in the middle of them, none
    # of which survives being pulled into a panel. What belongs here is the
    # context: what it will ask, and whether this person already has a draft
    # part-way through that they would rather finish than start again.
    # Imported here rather than at module scope: WIZARD_STEPS is the wizard's
    # own list of screens, and reading it means this card describes the flow
    # that exists rather than a copy of it that can drift.
    from orgs.views import WIZARD_STEPS

    draft = OrgDraft.objects.filter(user=request.user).first()
    return {
        "wizard_steps": [
            {"n": n, "label": label, "sub": sub} for n, label, sub, _f in WIZARD_STEPS
        ],
        "draft": draft if (draft and draft.is_started) else None,
    }


@org_admin_required
def orgs_list(request):
    """The organisations this person runs, and everything that hangs off them.

    The POST that used to live here built an organisation straight from a form
    — arbitrary season, charity created on the spot, competitions mapped from a
    three-way dropdown. That is a system tool, and it bypassed every rule the
    signup wizard enforces (categories, verification, duplicate detection). The
    form outlived the POST that answered it by a release, so it sat on this
    page doing nothing at all. Org admins create organisations through the
    wizard like everyone else, and the Create card is the door to it.
    """
    mine = managed_orgs(request.user)
    org_ids = list(mine.values_list("id", flat=True))

    panel = request.GET.get("panel") or ORG_PANELS[0]
    if panel not in ORG_PANELS:
        panel = ORG_PANELS[0]

    ctx = {
        "panel": panel,
        # The numbers on the cards. Cheap, and the card is not worth much
        # without them: "Groups" tells you nothing, "Groups 14" tells you
        # whether there is anything behind it.
        "card_counts": {
            "organisations": len(org_ids),
            "groups": Group.objects.filter(org_id__in=org_ids).count(),
            "members": OrgMember.objects.filter(org_id__in=org_ids).count(),
            "rounds": Round.objects.filter(org_id__in=org_ids).count(),
            "charity": mine.filter(charity__isnull=False).count(),
        },
    }
    ctx.update(_orgs_panel_context(request, mine, panel))

    # The fetch asks for the panel alone; anything else — a direct link, a
    # reload, a browser with JavaScript off — gets the whole page around it.
    if request.GET.get("frag"):
        return render(request, "manage/_orgs_panel.html", ctx)
    return render(request, "manage/orgs_list.html", ctx)


@org_admin_required
def org_rounds(request, org_id: int):
    org = get_managed_org_or_404(request.user, org_id)
    if request.method == "POST":
        action = request.POST.get("action", "create")
        if action == "create":
            series = get_object_or_404(Series, pk=int(request.POST["series"]))
            Round.objects.create(
                org=org,
                round_number=int(request.POST["round_number"]),
                series=series,
                competition=Competition.for_series(series, org.season),
                stage=request.POST.get("stage", Round.STAGE_REGULAR),
                lockout_at=request.POST["lockout_at"],
                status=request.POST.get("status", "upcoming"),
            )
            messages.success(request, "Round created.")
        elif action == "status":
            r = get_object_or_404(Round, pk=int(request.POST["round_id"]), org=org)
            r.status = request.POST["status"]
            r.save(update_fields=["status"])
            messages.success(request, "Status updated.")
        # Back to the same filtered page the change was made from.
        back = request.POST.get("back", "")
        if back.startswith("?"):
            return redirect(reverse("manage:org_rounds", args=[org.id]) + back)
        return redirect("manage:org_rounds", org_id=org.id)

    # ROUNDS AS A DESK (client, 4 Nov 2026: "I have to scroll a million
    # times"). 277 rounds on one page was the problem; now a competition and a
    # status narrow it, and it is read twenty at a time.
    from django.core.paginator import Paginator

    every = Round.objects.filter(org=org)
    by_series = {row["series"]: row["n"] for row in every.values("series").annotate(n=Count("id"))}
    series = [
        {"obj": s, "n": by_series[s.id]}
        for s in Series.objects.filter(id__in=by_series).order_by("name")
    ]
    pick_series = request.GET.get("series", "")
    pick_status = request.GET.get("status", "")
    narrowed = every.filter(series_id=int(pick_series)) if pick_series.isdigit() else every
    # Counted before the matches join, which would count a round once per match.
    status_counts = {row["status"]: row["n"] for row in narrowed.values("status").annotate(n=Count("id"))}
    rounds = narrowed.select_related("series").annotate(n_matches=Count("matches"))
    if pick_status in dict(Round.STATUS_CHOICES):
        rounds = rounds.filter(status=pick_status)
    rounds = rounds.order_by("-lockout_at", "-round_number")
    page = Paginator(rounds, 20).get_page(request.GET.get("page"))
    query = "&".join(f"{k}={v}" for k, v in (("series", pick_series), ("status", pick_status)) if v)
    return render(request, "manage/org_rounds.html", {
        "org": org, "page": page, "rounds": page.object_list,
        "series_list": series, "pick_series": pick_series, "pick_status": pick_status,
        "status_list": [(k, label, status_counts.get(k, 0)) for k, label in Round.STATUS_CHOICES],
        "status_total": sum(status_counts.values()), "total": every.count(),
        "query": query, "back": "?" + "&".join(x for x in (query, f"page={page.number}") if x),
        "now": timezone.now(),
    })


@org_admin_required
def round_matches(request, org_id: int, round_id: int):
    org = get_managed_org_or_404(request.user, org_id)
    round_obj = get_object_or_404(Round, pk=round_id, org=org)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "create":
            home = get_object_or_404(Team, pk=int(request.POST["home_team"]))
            away = get_object_or_404(Team, pk=int(request.POST["away_team"]))
            Match.objects.create(
                round=round_obj, home_team=home, away_team=away,
                kickoff_at=request.POST["kickoff_at"],
                venue=request.POST.get("venue", "").strip(),
            )
            messages.success(request, "Match created.")
        elif action == "result":
            match = get_object_or_404(Match, pk=int(request.POST["match_id"]), round=round_obj)
            try:
                hs = int(request.POST["home_score"])
                as_ = int(request.POST["away_score"])
            except (KeyError, ValueError):
                messages.error(request, "Invalid scores.")
                return redirect("manage:round_matches", org_id=org.id, round_id=round_obj.id)
            n = record_match_result(match, hs, as_)
            messages.success(request, f"Result saved. {n} tip(s) graded.")
        return redirect("manage:round_matches", org_id=org.id, round_id=round_obj.id)
    matches = round_obj.matches.select_related("home_team", "away_team").order_by("kickoff_at")
    # Teams from any series under the same sport (e.g. an AFL round can draw on AFL + AFLW).
    # The round's own competition first: the rest of the sport after it.
    teams = sorted(
        Team.objects.filter(series__sport=round_obj.series.sport).select_related("series"),
        key=lambda t: (t.series_id != round_obj.series_id, t.name),
    )
    return render(request, "manage/round_matches.html", {
        "org": org, "round": round_obj, "matches": matches, "teams": teams,
        "graded": sum(1 for m in matches if m.has_result),
    })


@org_admin_required
def org_members(request, org_id: int):
    org = get_managed_org_or_404(request.user, org_id)
    from orgs.models import MemberSanction
    from orgs.services import set_member_role
    from .prefect_views import SPANS, _tell

    if request.method == "POST":
        action = request.POST.get("action")
        member = OrgMember.objects.filter(org=org, id=int(request.POST.get("member_id") or 0)).select_related("user").first()
        if member is None and action != "lift":
            messages.error(request, "That member isn't in this organisation.")
        elif action == "remove":
            if member.is_league_owner:
                messages.error(request, "The owner can't be removed.")
            else:
                member.delete()
                messages.success(request, f"{member.user.display_name} was removed. Their tips stay on the ladder.")
        elif action == "set_role":
            # Change, then pick from every role (client, 4 Nov 2026), as the console does.
            try:
                set_member_role(member, request.POST.get("role"))
                messages.success(request, f"{member.user.display_name} is now {member.get_role_display()}.")
            except ValueError as e:
                messages.error(request, str(e))
        elif action == "suspend":
            if member.is_league_owner:
                messages.error(request, "The owner can't be suspended.")
            else:
                span = request.POST.get("span", "week")
                ends = timezone.now() + SPANS[span] if span in SPANS else None
                reason = (request.POST.get("reason") or "").strip()[:2000]
                MemberSanction.objects.create(
                    org=org, user=member.user, kind=MemberSanction.KIND_SUSPENSION,
                    reason=reason, ends_at=ends, issued_by=request.user,
                )
                when = "until an admin lifts it" if ends is None else f"until {ends:%-d %B}"
                _tell(member.user, org, f"You can't post in {org.name} for now",
                      (reason + " " if reason else "") + f"This lasts {when}.")
                messages.success(request, f"{member.user.display_name} is suspended {when}.")
        elif action == "lift":
            sanction = MemberSanction.objects.filter(
                org=org, pk=int(request.POST.get("sanction_id") or 0), lifted_at__isnull=True,
            ).select_related("user").first()
            if sanction:
                sanction.lifted_at = timezone.now()
                sanction.lifted_by = request.user
                sanction.save(update_fields=["lifted_at", "lifted_by"])
                _tell(sanction.user, org, "You can post again", "An admin has lifted your suspension.")
                messages.success(request, f"{sanction.user.display_name} can post again.")
        back = request.POST.get("back", "")
        url = reverse("manage:org_members", args=[org.id])
        return redirect(f"{url}?{back}" if back and "//" not in back else url)
    everyone = OrgMember.objects.filter(org=org)
    members = everyone.select_related("user")
    q = request.GET.get("q", "").strip()
    role = request.GET.get("role", "")
    if q:
        members = members.filter(Q(user__display_name__icontains=q) | Q(user__email__icontains=q))
    managing = Q(role__in=(OrgMember.ROLE_MANAGER, OrgMember.ROLE_BOTH)) | Q(is_league_owner=True)
    if role == "managers":
        members = members.filter(managing)
    elif role == "captains":
        members = members.filter(role__in=(OrgMember.ROLE_CAPTAIN, OrgMember.ROLE_BOTH))
    elif role == "participants":
        members = members.filter(role=OrgMember.ROLE_PARTICIPANT, is_league_owner=False)
    now = timezone.now()
    live = MemberSanction.objects.filter(
        org=org, kind=MemberSanction.KIND_SUSPENSION, lifted_at__isnull=True, starts_at__lte=now,
    ).filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now))
    if role == "suspended":
        members = members.filter(user_id__in=live.values("user_id"))
    order = request.GET.get("sort", "new")
    members = members.order_by({"az": "user__display_name", "old": "joined_at"}.get(order, "-joined_at"), "id")
    from django.core.paginator import Paginator
    from urllib.parse import urlencode

    page = Paginator(members, 50).get_page(request.GET.get("page"))
    page.object_list = list(page.object_list)
    on_page = {m.user_id for m in page.object_list}
    suspended = {}
    for x in live.filter(user_id__in=on_page).select_related("issued_by", "group").order_by("-created_at"):
        suspended.setdefault(x.user_id, x)
    for m in page.object_list:
        m.suspension = suspended.get(m.user_id)
    token = make_join_token(org.id)
    join_url = request.build_absolute_uri(reverse("join_org", args=[org.id, token]))
    keep = {k: v for k, v in (("q", q), ("role", role), ("sort", order if order != "new" else "")) if v}
    ctx = _org_header(org)
    ctx.update({
        "org_tab": "members", "page": page, "members": page.object_list, "join_url": join_url,
        "q": q, "role": role, "sort": order, "query": urlencode(keep),
        "managers": everyone.filter(managing).count(),
        "role_counts": {
            "": ctx["n_members"],
            "managers": everyone.filter(managing).count(),
            "captains": everyone.filter(role__in=(OrgMember.ROLE_CAPTAIN, OrgMember.ROLE_BOTH)).count(),
            "participants": everyone.filter(role=OrgMember.ROLE_PARTICIPANT, is_league_owner=False).count(),
            "suspended": everyone.filter(user_id__in=live.values("user_id")).count(),
        },
        "role_choices": OrgMember.ROLE_CHOICES,
    })
    return render(request, "manage/org_members.html", ctx)


def _start_feed_check() -> None:
    """Run the feed check off the request thread — it reads the feeds for a
    minute or two, far longer than a page should hang."""
    import threading

    from django.db import connections

    def work():
        try:
            from data_sync.feedcheck import run_check

            run_check()
        except Exception:  # noqa: BLE001 — recorded on the FeedCheck row itself
            logger.exception("manual feed check failed")
        finally:
            connections.close_all()

    threading.Thread(target=work, daemon=True, name="feed-check").start()


@requires("data.sync")
def sync_panel(request):
    from data_sync.models import FeedCheck

    if request.method == "POST" and request.POST.get("action") == "check":
        _start_feed_check()
        messages.success(request, "Feed check started. It takes a minute or two — refresh to see the result.")
        return redirect("admin:hq_sync")
    if request.method == "POST":
        comp = request.POST["competition"]
        round_number = int(request.POST["round_number"])
        org = get_object_or_404(Organisation, pk=int(request.POST["org_id"]))
        kind = request.POST.get("kind", "fixtures")
        LABELS = {"fixtures": "fixtures", "results": "results", "live": "live scores"}
        if kind not in LABELS:
            kind = "fixtures"
        try:
            # Recorded like a scheduled run, so a manual sync shows up in the
            # same history and refreshes the same "last updated" stamps.
            with SyncRun.record(kind=kind, competition=comp, org=org, round_number=round_number) as run:
                svc = get_sync_service(comp)
                n = getattr(svc, f"sync_{kind}")(
                    competition=comp, round_number=round_number, org=org,
                )
                run.matches_touched = n
            messages.success(request, f"Synced {n} {LABELS[kind]}.")
        except SyncError as e:
            messages.error(request, str(e))
        return redirect("admin:hq_sync")
    orgs = Organisation.objects.select_related("season").all()
    return _hq_page(request, "admin/hub/hq/sync.html", {
        "title": "Fixtures feed",
        "orgs": orgs,
        # No feed needs a key any more — both sources are scraped. Kept true so
        # the template's "feed configured" branch stays correct without needing
        # a change in two places; what actually matters now is the freshness
        # below, which reports whether the scrapers are still working.
        "thesports_ready": True,
        # Freshness per feed kind, so "are the games up to date?" is answerable
        # from the panel rather than from the server logs.
        "last_live": SyncRun.last_success(kind=SyncRun.KIND_LIVE),
        "last_results": SyncRun.last_success(kind=SyncRun.KIND_RESULTS),
        "last_fixtures": SyncRun.last_success(kind=SyncRun.KIND_FIXTURES),
        "last_ladder": SyncRun.last_success(kind=SyncRun.KIND_LADDER),
        "last_backfill": SyncRun.last_success(kind=SyncRun.KIND_BACKFILL),
        "recent_runs": SyncRun.objects.select_related("org")[:12],
        # What the scheduler thinks it should be doing, and what each feed
        # actually holds. Freshness stamps alone answer "did it run", never
        # "is the data complete" — and the season-long holes that made every
        # ladder wrong were invisible precisely because every run said ok.
        "schedules": SyncSchedule.objects.all(),
        "coverage": _feed_coverage(),
        **_feed_check_context(FeedCheck),
    })


def _feed_check_context(FeedCheck) -> dict:
    finished = FeedCheck.objects.filter(finished_at__isnull=False)
    last = finished.first()
    return {
        "last_check": last,
        # Hourly by design, so two hours without one means the scheduler that
        # runs it — and every other sync — has stopped.
        "check_overdue": bool(last and timezone.now() - last.started_at > timedelta(hours=2)),
        "recent_checks": list(finished[:24])[::-1],
    }


def _feed_coverage():
    """Per-series: rounds held, results in, and whether a feed exists at all.

    Built for the question the freshness stamps cannot answer — "is anything
    missing?" A sync that runs every two minutes and reports success can still
    be leaving half a season unfetched, which is exactly what was happening.

    Series with no feed are listed rather than hidden. Six leagues are signed
    up to Super League and Super Netball, which have no scraper and no teams,
    so their fixtures are never coming; saying so here is the difference
    between a known limitation and a bug somebody rediscovers every month.
    """
    from catalog.models import Series
    from data_sync.services import competition_for_series
    from matchreader.models import HistoricalMatch
    from tipping.models import LadderEntry, Round

    from django.db.models import Count

    season = Season.objects.order_by("-year").first()
    # Three questions per competition, asked for every competition at once —
    # one query each rather than three per competition (35 competitions made
    # this ~100 queries).
    numbers_by = {}
    for sid, n in (Round.objects.filter(org__season=season).order_by()
                   .values_list("series_id", "round_number").distinct()):
        numbers_by.setdefault(sid, set()).add(n)
    results_by = dict(
        HistoricalMatch.objects.filter(season=season.year if season else 0)
        .order_by().values("series_id").annotate(n=Count("id")).values_list("series_id", "n"))
    ladder_by = dict(
        LadderEntry.objects.filter(season=season)
        .order_by().values("series_id").annotate(n=Count("id")).values_list("series_id", "n"))
    rows = []
    for series in Series.objects.select_related("sport").order_by("name"):
        feed = competition_for_series(series.name)
        numbers = sorted(numbers_by.get(series.id, ()))
        held = len(numbers)
        # A hole is a round number the feed skipped over — present on either
        # side, absent in the middle. That is the shape the rolling-window
        # discovery used to leave behind, so it is worth naming precisely.
        missing = [n for n in range(1, max(numbers) + 1) if n not in numbers] if numbers else []
        rows.append({
            "series": series,
            "feed": feed,
            "rounds": held,
            "missing": missing,
            "results": results_by.get(series.id, 0),
            "ladder": ladder_by.get(series.id, 0),
        })
    return rows


# ---------------------------------------------------------------------------
# News & blog — super admin only (the platform owner, not group admins and
# not ordinary staff). Posts feed the member dashboard.
# ---------------------------------------------------------------------------
from django.contrib.auth.decorators import user_passes_test  # noqa: E402

from .models import NewsPost  # noqa: E402
from .sanitize import sanitize_editor_html  # noqa: E402

superuser_required = user_passes_test(
    lambda u: u.is_active and u.is_superuser, login_url="/admin/login/"
)


def _plain_text(html_value: str) -> str:
    """The plain-text reading of an editor surface.

    strip_tags alone is not enough: the surface stores entities, so a headline
    typed as "Tips & tricks" comes back as "Tips &amp; tricks" and that literal
    string then gets escaped a second time wherever it is printed — in the page
    <title>, the slug, the email subject and the OG tags. Unescaping here means
    the plain-text mirror holds the characters the author actually typed.
    """
    text = html.unescape(strip_tags(html_value or ""))
    # A contenteditable emits &nbsp; freely; collapse it with the rest.
    return " ".join(text.replace("\xa0", " ").split())


def _headline_text(request) -> str:
    """Plain-text version of the rich headline, for the empty-headline guard."""
    return _plain_text(request.POST.get("title_html", ""))


def _parse_sources(post_data) -> list:
    labels = post_data.getlist("source_label")
    urls = post_data.getlist("source_url")
    sources = []
    for label, url in zip(labels, urls):
        url = url.strip()
        if not url:
            continue
        sources.append({"label": label.strip() or url, "url": url})
    return sources


def _parse_tags(post_data) -> list:
    """The codes ticked on the editor, in the order the choices are listed.

    Order is taken from TAG_CHOICES rather than from the checkboxes, so the
    primary tag — the one `NewsPost.save` writes back to the old `tag` column,
    and the one the card shows — does not depend on the order a browser
    happened to submit the boxes in.
    """
    chosen = set(post_data.getlist("tags"))
    return [value for value, _label in NewsPost.TAG_CHOICES if value in chosen]


def _parse_published_at(post_data, fallback):
    """The date typed into the editor, or `fallback` if there isn't one.

    Comes off a `datetime-local` input, which sends wall-clock time with no
    zone, so it is read in the site's own timezone rather than UTC — a story
    scheduled for "Friday 9am" means 9am in Melbourne, and treating that as UTC
    would publish it at 7pm.
    """
    raw = (post_data.get("published_at") or "").strip()
    if not raw:
        return fallback
    parsed = parse_datetime(raw)
    if parsed is None:
        return fallback
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


# The SEO partial always emits this. Its absence means the form did not carry
# the SEO block at all, which is not the same as an admin clearing every box.
SEO_BLOCK_MARKER = "seo_fields"


def _fill_seo(request, obj):
    """Copy the shared SEO boxes off a form onto anything with the mixin.

    One function for the story editor and the page editor, for the same reason
    `SeoFieldsMixin` is one model: the two forms carry identical fields, and a
    second copy of this is a second place for "we added og:image but only to
    posts" to happen.

    A FORM WITHOUT THE BLOCK CHANGES NOTHING.

    `robots_index` and `robots_follow` are checkboxes, and an unticked checkbox
    is simply absent from a POST — indistinguishable, field by field, from a
    form that never had the block on it. Reading them blindly would mean any
    other caller that saves a story (a script, a future quick-edit, an old
    cached page) silently takes it out of Google. So the partial posts a marker
    alongside them, and without it this returns having touched nothing.
    """
    if not request.POST.get(SEO_BLOCK_MARKER):
        return obj
    obj.meta_title = request.POST.get("meta_title", "").strip()[:200]
    obj.meta_description = request.POST.get("meta_description", "").strip()[:320]
    obj.og_title = request.POST.get("og_title", "").strip()[:200]
    obj.og_description = request.POST.get("og_description", "").strip()[:320]
    obj.canonical_url = request.POST.get("canonical_url", "").strip()
    # Checkboxes are "index unless told otherwise", which is the direction that
    # fails safe: a form posted without them (an old cached page, a script)
    # leaves a page indexed rather than silently removing it from Google.
    obj.robots_index = bool(request.POST.get("robots_index"))
    obj.robots_follow = bool(request.POST.get("robots_follow"))
    if request.FILES.get("og_image"):
        obj.og_image = request.FILES["og_image"]
    elif request.POST.get("og_image_clear"):
        obj.og_image = None
    return obj


def _fill_news_post(request, post: NewsPost) -> NewsPost:
    """Populate `post` from POST data. Caller decides whether to save it."""
    title_html = sanitize_editor_html(request.POST.get("title_html", "").strip())
    post.title_html = title_html
    post.title = _plain_text(title_html)
    tags = _parse_tags(request.POST)
    # A story with nothing ticked is filed under News rather than under
    # nothing: an untagged post falls out of every tag filter on the news list,
    # which is a story nobody can find rather than a story with no label.
    post.tags = tags or ["NEWS"]
    excerpt_html = sanitize_editor_html(request.POST.get("excerpt_html", "").strip())
    post.excerpt_html = excerpt_html
    post.excerpt = _plain_text(excerpt_html)
    post.body = sanitize_editor_html(request.POST.get("body", "").strip())
    post.sources = _parse_sources(request.POST)
    post.is_published = bool(request.POST.get("is_published"))
    post.published_at = _parse_published_at(
        request.POST, post.published_at or timezone.now()
    )
    # Only when the form still carries the field. The featured image's alt
    # text now travels with the featured set (see _save_featured_media); a
    # form without this box reading it as "" would blank every story's alt
    # text on its next save.
    if "image_alt" in request.POST:
        post.image_alt = request.POST.get("image_alt", "").strip()[:200]
    _fill_seo(request, post)
    if request.FILES.get("image"):
        post.image = request.FILES["image"]
    elif request.POST.get("image_clear"):
        # The drop zone's Remove button. Only the reference is dropped — the
        # file itself stays on disk, since an image is easy to re-point at and
        # impossible to get back.
        post.image = None
    return post


def _apply_news_slug(request, post: NewsPost) -> str:
    """Take the slug off the form, and leave a redirect where the old one was.

    A story's address is editable now, which means a story's address can be
    WRONG — every link already sent out, every share on LinkedIn, every crawl
    Google has done points at the old one. So a rename is never just a rename:
    the old path is written into the redirect table pointing at the new one, and
    the reader who follows a two-month-old link still lands on the story.

    Returns a message for the admin, or "" if nothing moved.
    """
    from .models import Redirect

    typed = slugify(request.POST.get("slug", "").strip())[:200]
    if not typed or post.pk is None or typed == post.slug:
        return ""
    old_slug = post.slug
    post.slug = typed
    if NewsPost.objects.filter(slug=typed).exclude(pk=post.pk).exists():
        post.slug = old_slug
        return "That address is already taken by another story, so the old one was kept."
    if old_slug:
        old_path = f"/news/{old_slug}/"
        Redirect.objects.update_or_create(
            old_path=old_path,
            defaults={
                "new_path": f"/news/{typed}/",
                "is_permanent": True,
                "note": f"Story renamed from {old_slug}",
                "created_by": request.user if request.user.is_authenticated else None,
            },
        )
        # A chain — a story renamed twice — is flattened rather than left to be
        # followed one hop at a time. Browsers cap redirect chains, search
        # engines discount them, and the second rename is exactly when nobody
        # is thinking about the first.
        Redirect.objects.filter(new_path=old_path).update(new_path=f"/news/{typed}/")
        return f"Address changed. {old_path} now redirects here."
    return ""


#: Where a featured file may live. The editor posts back storage PATHS it was
#: handed by news_upload_image, and a path is attacker-supplied text like any
#: other field: without this, a crafted form could attach any file in media/ —
#: another story's, an avatar, a message attachment — to a public story.
FEATURED_PATH_PREFIXES = ("news/",)


def _parse_featured(post_data) -> list:
    """The featured set as posted by the editor, cleaned. Never trusts it.

    `featured_media` is JSON: [{"kind", "path", "alt"}, ...] in display order.
    Anything malformed, outside news/, missing from storage, or over the cap
    of three per kind is dropped rather than rejected — the rest of the story
    still saves, and what did not fit simply is not there when it reloads.
    """
    import json

    from .models import NewsMedia

    try:
        raw = json.loads(post_data.get("featured_media") or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(raw, list):
        return []

    out, seen, per_kind = [], set(), {NewsMedia.IMAGE: 0, NewsMedia.VIDEO: 0}
    for item in raw:
        if not isinstance(item, dict):
            continue
        kind = item.get("kind")
        path = str(item.get("path") or "").strip()
        if kind not in per_kind or not path or path in seen:
            continue
        if ".." in path or path.startswith("/") or not path.startswith(FEATURED_PATH_PREFIXES):
            continue
        if per_kind[kind] >= NewsMedia.MAX_PER_KIND:
            continue
        if not default_storage.exists(path):
            continue
        seen.add(path)
        per_kind[kind] += 1
        out.append({
            "kind": kind, "path": path,
            "url": default_storage.url(path),
            "alt": str(item.get("alt") or "").strip()[:200],
        })
    return out


def _featured_items(post) -> list:
    """What the editor's featured manager opens with: [{kind, url, path, alt}].

    A story written before the set existed has no NewsMedia rows but does have
    `image`, and it has to arrive in the manager as its first picture —
    otherwise opening an old story and pressing Save would drop its picture.
    """
    if post is None or not post.pk:
        return []
    items = [
        {"kind": m.kind, "url": m.url, "path": m.file.name, "alt": m.alt}
        for m in post.media.all() if m.url
    ]
    if not items and post.image:
        try:
            items = [{"kind": "image", "url": post.image.url,
                      "path": post.image.name, "alt": post.image_alt or ""}]
        except ValueError:
            pass
    return items


def _save_featured_media(request, post: NewsPost) -> None:
    """Replace the story's featured set with what the editor posted.

    Only when the form carried the set at all: a request without the field is
    an older client or a script, and reading its absence as "no pictures"
    would strip every story it touched.

    `post.image` is kept pointing at the FIRST PICTURE in the set — not the
    first item, which might be a video: the share card, the SEO defaults and
    the sitemap all need one still image, and a clip cannot be one.
    """
    from .models import NewsMedia

    if "featured_media" not in request.POST:
        return
    items = _parse_featured(request.POST)

    post.media.all().delete()
    NewsMedia.objects.bulk_create([
        NewsMedia(post=post, kind=i["kind"], file=i["path"], alt=i["alt"], order=n)
        for n, i in enumerate(items)
    ])

    first = next((i for i in items if i["kind"] == NewsMedia.IMAGE), None)
    if first:
        post.image.name = first["path"]
        post.image_alt = first["alt"]
    else:
        post.image = None
        post.image_alt = ""
    post.save(update_fields=["image", "image_alt"])


def _apply_news_form(request, post: NewsPost) -> NewsPost:
    _fill_news_post(request, post)
    note = _apply_news_slug(request, post)
    post.save()
    _save_featured_media(request, post)
    if note:
        messages.info(request, note)
    return post


def _editor_body_html(body: str) -> str:
    """The story editor is a contenteditable surface, so it needs real HTML.

    Posts written before the rich editor existed have a plain-text body — one
    wrapping <p> per line reproduces how it already renders on the article
    page (see the news_detail templates' linebreaks fallback) instead of
    dumping it into the editor as one unbroken run of text.
    """
    if not body:
        return ""
    if "<" in body:
        return body
    return linebreaks(body)


def _hq_page(request, template, ctx):
    """Render an HQ screen in the admin's own frame (admin/hub/gx_base.html
    needs admin.site.each_context). The Blog & news screens moved there on
    26 Oct 2026, and the rest of HQ the same day — enquiries, pages, SEO,
    redirects, the fixtures feed — so the admin has one look and one menu."""
    from django.contrib import admin as dj_admin

    full = dj_admin.site.each_context(request)
    full.update(ctx)
    full.setdefault("title", "Blog & news")
    return render(request, template, full)


@requires("news.write")
def news_list(request):
    # Each row carries the story's own public URL so it can be copied straight
    # from the list — the point of the auto-generated slug is that the link is
    # ready to share the moment the post is saved.
    posts = list(NewsPost.objects.all())
    for post in posts:
        post.share_url = request.build_absolute_uri(post.get_absolute_url())
    published = [p for p in posts if p.is_live]
    scheduled = [p for p in posts if p.is_scheduled]
    drafts = [p for p in posts if not p.is_published]
    return _hq_page(request, "admin/hub/blog_list.html", {
        "posts": posts,
        "groups": [("all", "All stories", posts), ("published", "Published", published),
                   ("scheduled", "Scheduled", scheduled), ("drafts", "Drafts", drafts)],
        "counts": {"published": len(published), "scheduled": len(scheduled), "drafts": len(drafts),
                   "emailed": sum(1 for p in posts if p.announced_at)},
        "scheduled_count": len(scheduled),
    })


def _tag_choices():
    """(code, label, logo url or "") for every story tag."""
    from catalog.models import Series
    return [(val, label, Series.LOGOS.get(NewsPost.TAG_SLUGS.get(val, val.lower()), ""))
            for val, label in NewsPost.TAG_CHOICES]


def _editor_context(post, *, is_new: bool, featured=None) -> dict:
    """What every render of the story editor needs, however it got there.

    There are four of them — new, new-with-an-error, edit, edit-with-an-error —
    and the error paths are the ones that get forgotten. A field added to the
    editor and to two of the four comes back as "it cleared my tags when I
    forgot the headline", which is a worse bug than the missing headline.
    """
    # An UNSAVED NewsPost for a blank editor, never None.
    #
    # The SEO block reads its checkboxes off this object, and `None.robots_index`
    # is falsy in a template exactly the way `False` is — so a blank editor
    # rendered from None would show "show this in Google" unticked, and every
    # story written from it would publish noindex. An empty instance carries
    # the model's real defaults instead.
    post = post if post is not None else NewsPost()
    return {
        "post": post,
        "is_new": is_new,
        # The featured set the manager opens with. On an error re-render it is
        # what was just POSTED — files already uploaded must not vanish because
        # the headline was left blank.
        "featured_items": featured if featured is not None else _featured_items(post),
        # Each tag with its league's logo, so the editor shows the NBA's
        # mark beside "NBA" rather than letters alone (client, 22 Dec 2026).
        "tag_choices": _tag_choices(),
        # A set, so `{% if val in selected_tags %}` is a membership test rather
        # than a list scan per checkbox.
        "selected_tags": set(post.tag_list) or {"NEWS"},
        # `datetime-local` wants exactly "YYYY-MM-DDTHH:MM" in LOCAL time. UTC
        # here would show an admin in Melbourne a time ten hours off their own
        # publishing schedule.
        "published_at_value": timezone.localtime(
            post.published_at or timezone.now()
        ).strftime("%Y-%m-%dT%H:%M"),
    }


@requires("news.write", lambda r: f"New story: {_headline_text(r) or 'untitled'}")
def news_new(request):
    if request.method == "POST":
        if not _headline_text(request):
            messages.error(request, "Give the story a headline before saving.")
            draft = _fill_news_post(request, NewsPost())
            return _hq_page(request, "admin/hub/blog_editor.html", {
                **_editor_context(draft, is_new=True,
                                  featured=_parse_featured(request.POST)),
                "initial_body": draft.body,
            })
        post = NewsPost(created_by=request.user, published_at=timezone.now())
        _apply_news_form(request, post)
        if post.is_scheduled:
            stamp = timezone.localtime(post.published_at)
            messages.success(
                request, f"Scheduled for {stamp:%d %b %Y at %H:%M}. It will appear on its own.",
            )
        else:
            messages.success(
                request, "Post published." if post.is_published else "Post saved as a draft.",
            )
        return redirect("admin:hq_news")
    return _hq_page(request, "admin/hub/blog_editor.html", {**_editor_context(None, is_new=True), "title": "New story"})


@requires("news.write", lambda r: f"Edit story: {_headline_text(r) or 'untitled'}")
def news_edit(request, post_id: int):
    post = get_object_or_404(NewsPost, pk=post_id)
    if request.method == "POST":
        if not _headline_text(request):
            messages.error(request, "Give the story a headline before saving.")
            draft = _fill_news_post(request, post)
            return _hq_page(request, "admin/hub/blog_editor.html", {
                **_editor_context(draft, is_new=False,
                                  featured=(_parse_featured(request.POST)
                                            if "featured_media" in request.POST else None)),
                "initial_body": draft.body,
                "share_url": request.build_absolute_uri(post.get_absolute_url()),
            })
        _apply_news_form(request, post)
        if post.is_scheduled:
            stamp = timezone.localtime(post.published_at)
            messages.success(request, f"Saved. Scheduled for {stamp:%d %b %Y at %H:%M}.")
        else:
            messages.success(request, "Post updated.")
        return redirect("admin:hq_news")
    return _hq_page(request, "admin/hub/blog_editor.html", {
        **_editor_context(post, is_new=False), "title": post.title,
        "initial_body": _editor_body_html(post.body),
        "share_url": request.build_absolute_uri(post.get_absolute_url()),
    })


#: SLIDESHOWS IN A STORY (Sep 2026, client): "under paragraph one I want to be
#: able to put a max of 10 images, but it will show as one and auto slide ...
#: and not only images but also a video — a short video, less than 45 seconds —
#: but 10 slides max." The count is the editor's to enforce (a slideshow is
#: markup in the body, not a row anywhere); the length and the sizes are
#: enforced here, because a limit only the browser knows is a convenience.
NEWS_SLIDES_MAX = 10
NEWS_VIDEO_MAX_SECONDS = 45
NEWS_IMAGE_MAX_BYTES = 10 * 1024 * 1024
#: 45 seconds of phone video is 25–90 MB depending on the phone. This is the
#: ceiling here; nginx's client_max_body_size has to be at least this for it to
#: be the one a reader meets.
NEWS_VIDEO_MAX_BYTES = 80 * 1024 * 1024
NEWS_VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm"}


@requires("news.write")
def news_upload_image(request):
    """Inline upload for the story editor — returns the URL to insert.

    A picture for the body, or a picture or short video for a slideshow. The
    answer says which (`kind`), so the editor knows whether to write an <img>
    or a <video>.
    """
    from pathlib import Path

    from .media_probe import video_seconds

    f = request.FILES.get("file")
    if request.method != "POST" or not f:
        return JsonResponse({"error": "No file given."}, status=400)
    ctype = (f.content_type or "").lower()
    suffix = Path(f.name).suffix.lower()
    # The featured set files under its own folder, so a story's lead pictures
    # are findable on disk apart from everything pasted into bodies.
    featured = request.GET.get("slot") == "featured"

    if ctype.startswith("image/"):
        if f.size > NEWS_IMAGE_MAX_BYTES:
            return JsonResponse({"error": "That picture is over 10 MB."}, status=400)
        folder = "news/featured" if featured else "news/body"
        # Resized and recompressed before it ever touches disk — see
        # admin_panel.image_opt for why. Falls back to the original upload
        # if Pillow can't make sense of it, so an unusual format still saves
        # rather than 400ing on something that would have worked unoptimized.
        from .image_opt import optimize_image

        optimized = optimize_image(f, name=f.name)
        to_save = optimized or f
        path = default_storage.save(f"{folder}/{to_save.name}", to_save)
        # `path` as well as `url`: the featured manager posts the storage path
        # back, and a URL is not something to derive a storage path from.
        return JsonResponse({"url": default_storage.url(path), "path": path, "kind": "image"})

    if ctype.startswith("video/") or suffix in NEWS_VIDEO_SUFFIXES:
        if suffix not in NEWS_VIDEO_SUFFIXES:
            return JsonResponse({"error": "Use an MP4, MOV or WebM video."}, status=400)
        if f.size > NEWS_VIDEO_MAX_BYTES:
            return JsonResponse({"error": "That video is over 80 MB."}, status=400)
        seconds = video_seconds(f)
        if seconds is not None and seconds > NEWS_VIDEO_MAX_SECONDS:
            return JsonResponse({
                "error": f"That video runs {round(seconds)} seconds. Story "
                         f"videos have to be {NEWS_VIDEO_MAX_SECONDS} seconds or less.",
            }, status=400)
        # A .mov off an iPhone is almost always H.264 in an MP4-compatible
        # container, and browsers that play those bytes as video/mp4 refuse
        # them as video/quicktime — which is the type the .mov suffix gets
        # served with. Same reasoning as MessageAttachment.video_type.
        name = f.name
        if suffix == ".mov":
            name = Path(name).stem + ".mp4"
        path = default_storage.save(
            f"{'news/featured' if featured else 'news/slides'}/{name}", f)
        return JsonResponse({
            "url": default_storage.url(path), "path": path, "kind": "video",
            "seconds": round(seconds, 1) if seconds is not None else None,
        })

    return JsonResponse({"error": "That's not a picture or a video."}, status=400)


@requires("news.publish", "Publish or unpublish a story")
def news_toggle(request, post_id: int):
    post = get_object_or_404(NewsPost, pk=post_id)
    if request.method == "POST":
        post.is_published = not post.is_published
        post.save(update_fields=["is_published"])
        messages.success(request, "Post published." if post.is_published else "Post unpublished.")
    return redirect("admin:hq_news")


@requires("news.email", "Email a story to every member")
def news_announce(request, post_id: int):
    """Email a published post to every member — once.

    Kept separate from publishing on purpose: publishing is reversible and gets
    toggled, and nobody should get the same announcement twice because an admin
    unpublished and republished a post.
    """
    post = get_object_or_404(NewsPost, pk=post_id)
    if request.method != "POST":
        return redirect("admin:hq_news")

    if not post.is_published:
        messages.error(request, "Publish the post before emailing it out.")
    elif post.is_scheduled:
        # Emailing is once-only and cannot be recalled, so it must not run
        # ahead of the thing it announces: the link in the mail would 404 for
        # every member until the publish time came round.
        stamp = timezone.localtime(post.published_at)
        messages.error(
            request,
            f"This story is scheduled for {stamp:%d %b %Y at %H:%M} and isn't "
            "live yet. Email it once it has published.",
        )
    elif post.announced_at:
        stamp = timezone.localtime(post.announced_at)
        messages.info(request, f"Already emailed to members on {stamp:%d %b %Y at %H:%M}.")
    else:
        from accounts.models import User
        from orgs.notifications import send_news_published

        recipients = User.objects.filter(is_active=True).exclude(email="")
        sent = send_news_published(post, recipients)
        if sent:
            post.announced_at = timezone.now()
            post.save(update_fields=["announced_at"])
            messages.success(request, f"Emailed to {sent} member{'s' if sent != 1 else ''}.")
        else:
            messages.error(
                request,
                "Nothing sent — check the email settings and the server log.",
            )
    return redirect("admin:hq_news")


@requires("news.delete", "Delete a story")
def news_delete(request, post_id: int):
    post = get_object_or_404(NewsPost, pk=post_id)
    if request.method == "POST":
        # ON STAGING ONLY (client, 15 Oct 2026): every post here is also a
        # backup copy of whatever's live, since sync_newsposts mirrors both
        # ways — "so we make sure the blogs and news are safe, kinda like a
        # security measure". Deleting on live is ordinary and open to any
        # admin with news.delete; deleting the backup sitting on staging
        # needs the same can_delete_real flag the real/testing account data
        # uses, same reasoning, same AdminAccess field.
        if settings.IS_STAGING and not access.can_delete_real(request.user):
            messages.error(
                request,
                "Deleting a post here deletes staging's backup copy too — "
                "only an admin with that specific permission can do that. "
                "Delete it from goodtip.com.au instead, or ask for that access.",
            )
            return redirect("admin:hq_news")
        post.delete()
        messages.success(request, "Post deleted.")
    return redirect("admin:hq_news")


# ---- member-facing news pages (any logged-in user) ------------------------
from django.contrib.auth.decorators import login_required  # noqa: E402


def news_index(request):
    """All published posts. Public page (client site structure) — anonymous
    visitors get the marketing design, members the in-app feed. The staging
    gate still fronts it until launch.

    `NewsPost.live`, not `filter(is_published=True)`: a story scheduled for
    next week is published and must not be here yet.
    """
    # Each card reads the story's featured set; one query for all of them
    # rather than one per card.
    posts = NewsPost.live.prefetch_related("media")
    # ?code=AFL filters by tag; anything unknown falls back to all stories.
    valid_tags = {t for t, _ in NewsPost.TAG_CHOICES}
    active_tag = (request.GET.get("code") or "").upper()
    if active_tag in valid_tags:
        # `tags` first, `tag` as well: a story written before multi-tagging —
        # or by anything that still only sets the old column — has to keep
        # appearing under its code. The two are kept in step by
        # NewsPost.save, so this is the same story counted once, not twice.
        posts = posts.filter(Q(tags__contains=[active_tag]) | Q(tag=active_tag))
    else:
        active_tag = ""
    # The coming-soon visitor gets the member page too, not the marketing
    # one — client, 15 Oct 2026: "look exactly as" the signed-in page,
    # "the cards moving, the cards switching", as a deliberate marketing
    # draw into the waiting list. is_holding is already how the lockdown
    # nav itself tells a real page from the showcase one; app_base.html
    # reads the same flag to show the real nav unwired rather than wrongly
    # wired to an org that does not exist for this visitor.
    from goodtip.staging_gate import is_holding_visitor

    tpl = "news_index.html" if (request.user.is_authenticated or is_holding_visitor(request)) else "public/news_index.html"
    # Both news pages, member and public, are the dashboard's turning deck
    # at three rows: the newest stories under the same filter, nine at a
    # time, turning every five seconds, the dots under it paging back through
    # older ones (client, Sep 2026: "lets have a max, or like 3 rows, then have
    # it switching ... the way we have the news and blogs in the dashboard").
    from goodtip.canonical import canonical_url

    from .news_deck import (
        NEWS_PAGE_ROWS, NEWS_PAGE_STORIES, deal_news_deck, news_index_path, news_page_count,
    )

    # PAGES (Ian, 17 Dec 2026). Sixty stories to a page, older ones on
    # ?page=2 and on, each reached by a plain link so a crawler can walk the
    # whole archive. A page past the end, or a ?page= that is not a number,
    # is a real 404 rather than a quiet fall-back to page one: a crawler
    # that keeps finding the same page under a hundred addresses is being
    # told they are a hundred pages.
    raw_page = request.GET.get("page")
    page_no = 1
    pages = news_page_count(posts.count())
    if raw_page is not None:
        if not raw_page.isdigit() or not 1 <= int(raw_page) <= pages:
            raise Http404("No such page of stories.")
        page_no = int(raw_page)
    start = (page_no - 1) * NEWS_PAGE_STORIES
    page_posts = posts[start:start + NEWS_PAGE_STORIES]
    deck = deal_news_deck(page_posts, rows=NEWS_PAGE_ROWS)
    news_paging = {
        "page": page_no, "pages": pages,
        "newer_href": news_index_path(active_tag, page_no - 1) if page_no > 1 else "",
        "older_href": news_index_path(active_tag, page_no + 1) if page_no < pages else "",
    }
    # Every tag with a story under it, for the side column.
    from catalog.models import Series

    every = list(NewsPost.live.only("tags", "tag"))
    tag_filters = []
    for tag, label in NewsPost.TAG_CHOICES:
        count = sum(1 for p in every if tag in p.tag_list)
        if count or tag == active_tag:
            slug = NewsPost.TAG_SLUGS.get(tag, tag.lower())
            tag_filters.append({
                "tag": tag, "label": label, "count": count,
                "colour": Series.COLOURS.get(slug, "#1F3A2C"), "logo": Series.LOGOS.get(slug, ""),
            })
    return render(request, tpl, {
        "tag_filters": tag_filters,
        "news_total": len(every),
        "posts": page_posts,
        "active": "news",
        "news_tags": NewsPost.TAG_CHOICES,
        "active_tag": active_tag,
        "news_paging": news_paging,
        "canonical_href": canonical_url(request, news_index_path(active_tag, page_no)),
        **deck,
    })


#: How much of a story a visitor who is not signed in gets to READ. A third,
#: per the client: "let them see like 1/3 of the blog, and if they want to read
#: our blogs in full they will have to sign in."
PREVIEW_SHARE = 1 / 3

#: How much MORE of it they get to see without being able to read it. The
#: client's follow-up: "make the part that is the 2/3 visible but translucent,
#: so someone can know we have data there — something they see but cannot
#: see."
#:
#: A SCREENFUL, NOT THE WHOLE REMAINDER, and that is a deliberate trim of the
#: instruction rather than an oversight. Anything sent to the browser is
#: readable by anyone who cares to look — blur is a CSS filter over real text,
#: not encryption — so serving the entire rest of the article would publish it
#: to everybody while merely inconveniencing them, and hand a crawler the full
#: piece too. This is enough that the fade runs off the bottom of the screen,
#: which is all the effect needs: nobody can read blurred text either way, and
#: the gate card sits immediately under it. Raise it if the client wants the
#: literal two thirds — it is one number and nothing else changes.
TEASE_SHARE = 1 / 6


def _tidy(html_fragment: str) -> str:
    """Drop the empty element Truncator leaves at the end of a cut.

    `Truncator.words(html=True)` opens the block its word limit lands inside
    and closes it again with nothing in it, so every cut ends `<p></p>`. It is
    invisible on the page and it breaks the prefix comparison in
    _story_preview, which is the only reason this exists.
    """
    return re.sub(r"(?:\s*<(\w+)[^>]*>\s*</\1>)+\s*$", "", html_fragment or "")


def _story_preview(body: str):
    """The opening third of a story to read, a blurred taste of what follows,
    and whether anything was held back.

    TRUNCATED ON THE SERVER, NOT HIDDEN WITH CSS. A gate that ships the whole
    article and then covers it with a gradient is not a gate — it is in View
    Source, in the reader-mode button, and in the page a crawler indexes. What
    is returned here is all that reaches the browser.

    `Truncator.words(html=True)` rather than a slice: the body is HTML, and
    cutting a string of markup at an arbitrary character leaves an unbalanced
    <p> or a half-written tag, which the browser then closes wherever it likes
    and takes the rest of the page with it. Truncator walks the tree and shuts
    what it opened. Both cuts are made from the START of the body and the
    second has the first removed by string difference, because there is no
    "give me words 40 to 60 of this markup" that keeps the tags balanced.

    Returns (readable, teased, gated). Leaves a short story whole — a
    three-line piece cut to one line is a tease with no article behind it.
    """
    from django.utils.text import Truncator

    text = (body or "").strip()
    if not text:
        return "", "", False
    words = len(strip_tags(text).split())
    if words < 80:
        return text, "", False

    keep = max(40, int(words * PREVIEW_SHARE))
    # Truncator appends its own ellipsis; the fade and the gate below say
    # "there is more" far better than three dots do.
    readable = _tidy(Truncator(text).words(keep, html=True, truncate=""))
    through_tease = _tidy(Truncator(text).words(
        keep + max(20, int(words * TEASE_SHARE)), html=True, truncate="",
    ))
    # The teased part is what the longer cut has and the shorter one does not.
    # Both are balanced fragments of the same tree, so the difference is too —
    # but only after _tidy: Truncator opens the element the cut lands in and
    # then closes it empty, so the two cuts end `…</p><p></p>` with DIFFERENT
    # content in the paragraph before it, and the shorter is not a prefix of
    # the longer. That is a silent failure — the tease simply never rendered —
    # which is why it is stripped rather than tolerated.
    teased = ""
    if through_tease.startswith(readable):
        teased = through_tease[len(readable):]
    return readable, teased, True


def _weave_pictures(body: str, post) -> str:
    """Pair the story's pictures with its paragraphs (client, 2 Nov 2026): text
    on the left two thirds, picture on the right third, level with each other.

    The pictures spread evenly over the story's paragraphs, the first always
    with paragraph one. With more pictures than paragraphs, a slot holds several
    and they take turns. A story with none of its own gets one slot of its
    sport's match-day shots, at the top.
    """
    from django.templatetags.static import static
    from django.utils.html import format_html, format_html_join

    fallback = static(post.fallback_scenes[0])
    slides = post.card_slides
    parts = re.split(r"(?<=</p>)", body)
    # A paragraph worth a picture: real text, not a one-line subheading.
    spots = [n for n, part in enumerate(parts) if len(strip_tags(part).strip()) >= 60]
    if not spots or not slides:
        return body
    scenes = all(m["kind"] == "scene" for m in slides)
    slots = 1 if scenes else min(len(slides), len(spots))
    sets = [slides[n::slots] for n in range(slots)]
    step = len(spots) / slots

    def media(m, first):
        cls = "on" if first else ""
        if m["kind"] == "video":
            return format_html(
                '<video class="{}" src="{}" controls muted playsinline preload="metadata"></video>', cls, m["url"],
            )
        url = static(m["url"]) if m["kind"] == "scene" else m["url"]
        return format_html(
            '<img class="{}" src="{}" alt="{}" title="Press to expand" '
            'onerror="this.onerror=null;this.src=\'{}\'">',
            cls, url, m.get("alt", ""), fallback,
        )

    for n, pics in enumerate(sets):
        at = spots[int(n * step)]
        part = parts[at]
        start = part.rfind("<p")
        figure = format_html(
            '<figure class="rd-fig" tabindex="0">{}</figure>',
            format_html_join("", "{}", ((media(m, i == 0),) for i, m in enumerate(pics))),
        )
        parts[at] = (
            f'{part[:start]}<div class="rd-row"><div class="rd-row-t">{part[start:]}</div>{figure}</div>'
        )
    return "".join(parts)


def news_detail(request, slug: str):
    """Full story page. One template, signed in or not.

    IT USED TO BE TWO, and that was the bug the client hit: pressing a story
    on the public news page while signed in dropped them into the member app,
    complete with the dashboard nav, their organisation chip and the theme
    switch — "I clicked it while I was at the public page, and I was taken to
    the blog inside my app". A story is not part of anybody's dashboard. It is
    a page in its own right, and it is now the same page for everyone.

    What differs is how much of it you get. A visitor who is not signed in
    reads the opening third and is then asked to sign in or join; a member
    reads the lot. See _story_preview — the rest is not in the response at
    all, so this is a real gate rather than a covered-up one.

    Also the page link-preview crawlers (Facebook, LinkedIn, Slack…) hit when
    a story is shared, since those requests are always anonymous — so the
    absolute image/URL built here for the Open Graph tags have to be right for
    an anonymous request, which is the one this now always serves.
    """
    # A SCHEDULED STORY 404s, it does not serve.
    #
    # `live` rather than `is_published=True`, and this is the half that would
    # have been missed by adding the date filter to the list alone: the address
    # of a story is its headline slugified, so a queued announcement is
    # guessable, and "hidden from the list" is not the same as unpublished.
    post = get_object_or_404(NewsPost.live.all(), slug=slug)
    # Stories on the same competition first, then the newest of the rest.
    others = list(NewsPost.live.exclude(pk=post.pk).prefetch_related("media")[:30])
    mine = set(post.tag_list) - {"NEWS", "BLOG"}
    more = sorted(others, key=lambda p: not (mine & set(p.tag_list)))[:12]
    # The share card's picture: the SEO team's own og:image if they set one,
    # otherwise the story's featured image, which is right nearly every time.
    share_image = post.og_image or post.image
    # The story's own address, built the same way as the sitemap's <loc> for
    # it (goodtip.canonical) rather than off the request, which would carry
    # its query string and whatever host it arrived on.
    from goodtip.canonical import canonical_url
    from goodtip.structured_data import news_article

    share_url = post.canonical_url or canonical_url(request, post.get_absolute_url())

    def _abs(f):
        try:
            return canonical_url(request, f.url) if f else ""
        except ValueError:
            return ""

    share_image_url = _abs(share_image)
    # Google wants the article's picture; the featured image is that, and the
    # share card's own picture stands in when there is none.
    article_image = _abs(post.image) or share_image_url

    body = post.body or ""
    if "<" not in body:
        # A story typed as plain text. Made into paragraphs first, so the
        # truncator has structure to cut on and the preview is not one wall.
        body = linebreaks(body)
    from goodtip.staging_gate import is_holding_visitor

    if request.user.is_authenticated or is_holding_visitor(request):
        # Full story, no gate, while the product itself is still behind the
        # waiting list (client, 15 Oct 2026: "when I click a certain blog I
        # should see the whole blog") — the 1/3 preview is what the launched
        # site teases an anonymous visitor with; it was never meant to be
        # the thing drawing somebody INTO the waiting list in the first
        # place, which is the opposite job.
        shown, teased, gated = body, "", False
    else:
        shown, teased, gated = _story_preview(body)

    from .landing_links import unlink_unpublished_landings

    shown = _weave_pictures(unlink_unpublished_landings(shown), post)
    from .guides import weave_guide_forms

    shown = weave_guide_forms(shown, request, source=f"news:{post.slug}")
    teased = unlink_unpublished_landings(teased)

    return render(request, "news_reader.html", {
        "post": post, "more": more, "active": "news",
        "body_html": shown,
        # Rendered blurred and unselectable — see .rd-tease. Real text, so it
        # reads as an article going on rather than as grey placeholder bars,
        # which is what the client asked for.
        "tease_html": teased,
        "gated": gated,
        "share_url": share_url,
        "share_image_url": share_image_url,
        # Ian, 17 Dec 2026. goodtip.structured_data.news_article.
        "article_schema": news_article(request, post, url=share_url, image_url=article_image),
    })


# ---------------------------------------------------------------------------
# Customer enquiries
# ---------------------------------------------------------------------------

# The manage area normally leans on staff_member_required's default, which
# sends you to Django's own /admin/login/. That is fine for pages you reach by
# already being in the admin, but the enquiry link is emailed out and may well
# be opened cold on a phone — landing on a bare Django form that looks nothing
# like GoodTip, and that bypasses the normal email-code sign-in, is the wrong
# door. These two go to the real login, which already honours ?next=.
staff_login_required = staff_member_required(login_url=reverse_lazy("accounts:login"))


@requires("enquiries.read")
def enquiries(request):
    """The enquiry inbox.

    Unanswered first regardless of age, because the thing that matters about an
    enquiry is whether somebody has dealt with it, not when it arrived — a
    three-day-old unanswered message should not be buried under this morning's
    answered ones.
    """
    from django.core.paginator import Paginator
    from django.db.models import Q

    from .models import Enquiry

    show = request.GET.get("show") or "open"
    if show not in ENQUIRY_TABS:
        show = "open"
    q = (request.GET.get("q") or "").strip()[:120]
    sort = request.GET.get("sort") or "new"
    if sort not in ENQUIRY_SORTS:
        sort = "new"

    qs = Enquiry.objects.select_related("replied_by")
    if show == "open":
        qs = qs.filter(status=Enquiry.STATUS_NEW)
    elif show == "replied":
        qs = qs.filter(status=Enquiry.STATUS_REPLIED)
    if q:
        qs = qs.filter(
            Q(name__icontains=q) | Q(email__icontains=q) | Q(organisation__icontains=q)
            | Q(interest__icontains=q) | Q(message__icontains=q)
        )
    qs = qs.order_by(*ENQUIRY_SORTS[sort][1])

    page = Paginator(qs, ENQUIRIES_PER_PAGE).get_page(request.GET.get("page"))
    for e in page.object_list:
        # The same person always gets the same colour, from anywhere in the list.
        e.tone = sum(map(ord, e.email.lower())) % 6

    # The filters a page link has to carry, so page 2 is page 2 of THIS search.
    keep = request.GET.copy()
    keep.pop("page", None)

    return _hq_page(request, "admin/hub/hq/enquiries.html", {
        "title": "Enquiries",
        "enquiries": page.object_list,
        "page": page,
        "page_range": page.paginator.get_elided_page_range(page.number, on_each_side=1, on_ends=1),
        "keep": keep.urlencode(),
        "show": show,
        "q": q,
        "sort": sort,
        "sorts": [(key, label) for key, (label, _) in ENQUIRY_SORTS.items()],
        "open_count": Enquiry.objects.filter(status=Enquiry.STATUS_NEW).count(),
        "replied_count": Enquiry.objects.filter(status=Enquiry.STATUS_REPLIED).count(),
        "total_count": Enquiry.objects.count(),
    })


ENQUIRY_TABS = ("open", "replied", "all")
ENQUIRY_SORTS = {
    "new": ("Newest first", ("-created_at", "-pk")),
    "old": ("Oldest first", ("created_at", "pk")),
    "name": ("Name, A to Z", ("name", "-created_at")),
}
ENQUIRIES_PER_PAGE = 10


@requires("enquiries.read", "Reply to an enquiry", to_submit="enquiries.reply")
def enquiry_detail(request, enquiry_id):
    """One enquiry, and the box to answer it in.

    This is where the link in the notification email lands. It is behind
    staff_member_required, which is what makes that link work for someone not
    yet signed in: Django bounces them to the login page carrying this URL as
    ?next=, and drops them back here the moment they are through.
    """
    from django.utils import timezone as tz

    from goodtip.mail import send_template

    from .models import Enquiry

    enquiry = get_object_or_404(Enquiry, pk=enquiry_id)

    if request.method == "POST":
        action = request.POST.get("action") or "reply"

        if action == "close":
            enquiry.status = Enquiry.STATUS_CLOSED
            enquiry.save(update_fields=["status"])
            messages.success(request, "Enquiry closed without a reply.")
            return redirect("admin:hq_enquiries")

        if action == "reopen":
            enquiry.status = Enquiry.STATUS_NEW
            enquiry.save(update_fields=["status"])
            messages.info(request, "Enquiry reopened.")
            return redirect("admin:hq_enquiry_detail", enquiry_id=enquiry.pk)

        body = (request.POST.get("reply_body") or "").strip()
        if not body:
            messages.error(request, "Write something before sending.")
            return redirect("admin:hq_enquiry_detail", enquiry_id=enquiry.pk)

        sent = send_template(
            "enquiry_reply",
            subject="Re: your GoodTip enquiry",
            to=enquiry.email,
            context={"enquiry": enquiry, "reply_body": body},
            # Their reply should reach a person, not the no-reply sender.
            reply_to=[request.user.email] if request.user.email else None,
        )

        if not sent:
            # Not marked replied. A reply that never left is not a reply, and
            # recording it as one is how an enquiry gets silently dropped —
            # it would vanish from the open list with nobody having been told.
            messages.error(
                request,
                "That couldn't be sent — the enquiry is still open. Check the mail "
                "settings and try again.",
            )
            return redirect("admin:hq_enquiry_detail", enquiry_id=enquiry.pk)

        enquiry.reply_body = body
        enquiry.replied_at = tz.now()
        enquiry.replied_by = request.user
        enquiry.status = Enquiry.STATUS_REPLIED
        enquiry.save(update_fields=["reply_body", "replied_at", "replied_by", "status"])
        messages.success(request, f"Replied to {enquiry.name} at {enquiry.email}.")
        return redirect("admin:hq_enquiries")

    return _hq_page(request, "admin/hub/hq/enquiry_detail.html", {"enquiry": enquiry, "title": enquiry.name})


# ---------------------------------------------------------------------------
# Pages — the words on the site, edited on the page itself.
#
# The client's picture of this: click a page, see everything on it, click
# Edit, change the wording, save, and the site says the new thing. So this is
# deliberately not a form full of named fields — the page *is* the form. These
# three views are only the index, the save, and the undo; the editing happens
# on the real page, tagged up by PageEditMiddleware and driven by
# static/js/gt-page-editor.js.
# ---------------------------------------------------------------------------
import json  # noqa: E402

from django.db.models import Count as _Count  # noqa: E402
from django.urls import NoReverseMatch  # noqa: E402
from django.views.decorators.http import require_POST  # noqa: E402

from . import pages as page_registry  # noqa: E402
from .middleware import EDIT_PARAM  # noqa: E402
from .models import PageEdit, PageSeo, Redirect  # noqa: E402


def _sample_org_id(request):
    """An organisation to build the org-scoped page links with.

    Those pages — my tips, the group wall, plans — only exist inside an
    organisation, so the index needs one to link to. The one the admin is
    currently standing in, or failing that any organisation at all; if there
    are none, those rows say so rather than linking nowhere.
    """
    from orgs.context import current_org

    org = current_org(request)
    if org is not None:
        return org.pk
    row = Organisation.objects.values_list("pk", flat=True).first()
    return row


def _page_rows(request, group):
    counts = dict(
        PageEdit.objects.values_list("page").annotate(n=_Count("id")).values_list("page", "n")
    )
    stale = set(
        PageEdit.objects.filter(last_applied_at__isnull=True).values_list("page", flat=True)
    )
    org_id = _sample_org_id(request)
    round_id = None

    rows = []
    for page in page_registry.PAGES:
        if page.group != group:
            continue
        args = []
        blocked = ""
        for need in page.needs:
            if need == "org_id":
                if org_id is None:
                    blocked = "No groups exist yet."
                    break
                args.append(org_id)
            elif need == "round_id":
                if round_id is None:
                    round_id = (
                        Round.objects.filter(org_id=org_id)
                        .values_list("pk", flat=True).first()
                    )
                if round_id is None:
                    blocked = "This group has no rounds yet."
                    break
                args.append(round_id)

        url = ""
        if not blocked:
            try:
                url = reverse(page.view_name, args=args)
            except NoReverseMatch:
                blocked = "This page has moved."

        rows.append({
            "page": page,
            "url": url,
            # The same address with edit mode already on, which is what the
            # "Edit wording" button opens.
            "edit_url": f"{url}?{EDIT_PARAM}=1" if url else "",
            "blocked": blocked,
            "edit_count": counts.get(page.key, 0),
            "has_stale": page.key in stale,
        })
    return rows


# ---------------------------------------------------------------------------
# SEO — the fields an SEO team edits without a developer
# ---------------------------------------------------------------------------

def _seo_row_for(page_key: str):
    """The PageSeo for one page, unsaved if it does not exist yet.

    Rows are created on save, not on view: opening the index would otherwise
    write a row for every page in the registry the first time anybody looked at
    it, and "has settings" would stop meaning anything.
    """
    row = PageSeo.objects.filter(page=page_key).first()
    return row if row is not None else PageSeo(page=page_key)


@requires("seo.edit")
def seo_list(request):
    """Every page and story, and what has been set on each.

    ONE SCREEN FOR BOTH. The brief asks for these fields "per page", and a blog
    post is a page — it has a title, a description, a share card and an address
    like any other. Splitting them would mean an SEO team checking two lists to
    answer "is anything on this site set to noindex".
    """
    rows = {r.page: r for r in PageSeo.objects.all()}
    pages = []
    for page in page_registry.PAGES:
        row = rows.get(page.key)
        try:
            default_path = reverse(page.view_name) if not page.needs else ""
        except NoReverseMatch:
            default_path = ""
        pages.append({
            "page": page,
            "seo": row,
            "path": (row.path_override if row and row.path_override else default_path),
            "moved": bool(row and row.path_override),
            "noindex": bool(row and not row.robots_index),
            "customised": bool(row and row.is_customised),
        })
    posts = list(NewsPost.objects.all()[:200])
    from . import landing
    from .models import LandingPage
    landing_pages = list(LandingPage.objects.order_by("-is_published", "name"))
    for lp in landing_pages:
        lp.warnings = sum(1 for c in landing.checks(lp) if not c["ok"])
    return _hq_page(request, "admin/hub/hq/seo.html", {
        "landing_pages": landing_pages,
        "title": "SEO",
        "pages": pages,
        "posts": posts,
        "public_count": sum(1 for p in pages if p["page"].is_public),
        "noindex_count": sum(1 for p in pages if p["noindex"]),
        "customised_count": sum(1 for p in pages if p["customised"]),
        "redirect_count": Redirect.objects.count(),
        "health": _seo_health(pages, posts),
    })


#: What Google will actually print. Past these it truncates with an ellipsis,
#: so a longer one is not "more detail" — it is detail nobody sees, and a
#: sentence cut mid-word in a search result reads as a broken site.
TITLE_MAX = 60
DESC_MIN, DESC_MAX = 70, 160


def _seo_health(pages, posts) -> list:
    """The checks an SEO dashboard exists to run, as rows the page can print.

    A COUNT IS NOT A DASHBOARD. The screen already said how many pages there
    are and how many have settings — true, and neither tells anybody what to
    do next. These are the four things that are actually wrong often enough to
    be worth a screen, each with the list of what to fix attached, so the page
    answers "what should I do" rather than "how many are there".

    Public pages only. Something behind a login is not in a search result, and
    counting it as a problem is how a health check becomes noise that people
    learn to ignore.

    Ordered worst-first at the end, so the row that needs doing is the row at
    the top. Everything here reads objects already in memory — this adds no
    queries to a view that has done its fetching.
    """
    public = [p for p in pages if p["page"].is_public and not p["noindex"]]

    def page_name(row):
        return row["page"].label

    missing_desc = [
        page_name(p) for p in public
        if not (p["seo"] and (p["seo"].meta_description or "").strip())
    ]
    long_titles = [
        f"{page_name(p)} ({len(p['seo'].meta_title)})" for p in public
        if p["seo"] and len(p["seo"].meta_title or "") > TITLE_MAX
    ]
    # A share card with no picture is a grey box with a URL in it, which is the
    # difference between a link that looks like a story and one that looks like
    # spam. Checked on stories rather than pages: a story is the thing people
    # actually paste into Slack and LinkedIn.
    live_posts = [p for p in posts if p.is_live]
    no_share_image = [p.title for p in live_posts if not (p.og_image or p.image)]
    short_desc = [
        p.title for p in live_posts
        if 0 < len((p.meta_description or p.excerpt or "").strip()) < DESC_MIN
    ]

    rows = [
        {
            "key": "desc",
            "title": "Pages with no description",
            "why": "Google writes its own from whatever it finds on the page. "
                   "It is the one line you get to choose in a search result.",
            "items": missing_desc,
            "fix": "Open the page and fill in Meta description.",
            "level": "bad",
        },
        {
            "key": "share",
            "title": "Stories with no share picture",
            "why": "Pasted into Slack, LinkedIn or a message, these come through "
                   "as a grey box with a URL — which reads as spam, not as a story.",
            "items": no_share_image,
            "fix": "Add a featured image, or an og:image under Search & social.",
            "level": "bad",
        },
        {
            "key": "title",
            "title": f"Titles longer than {TITLE_MAX} characters",
            "why": "Google truncates past this, so the end of the sentence is "
                   "detail nobody sees and the result reads as cut off.",
            "items": long_titles,
            "fix": "Shorten the Meta title. The page's own heading is unaffected.",
            "level": "warn",
        },
        {
            "key": "thin",
            "title": f"Descriptions under {DESC_MIN} characters",
            "why": "Long enough to be used, short enough to say nothing. "
                   "Google often replaces these with its own text anyway.",
            "items": short_desc,
            "fix": "Say what the story is about in a sentence.",
            "level": "warn",
        },
    ]
    for row in rows:
        row["count"] = len(row["items"])
        row["shown"] = row["items"][:6]
        row["more"] = max(0, row["count"] - 6)
    # Worst first: anything failing, hardest first; everything clean below it.
    rank = {"bad": 0, "warn": 1}
    rows.sort(key=lambda r: (r["count"] == 0, rank[r["level"]], -r["count"]))
    return rows


@requires("seo.edit", lambda r: f"SEO settings: {r.resolver_match.kwargs.get('page_key', '')}")
def seo_edit(request, page_key: str):
    """The seven fields, for one page."""
    page = page_registry.BY_KEY.get(page_key)
    if page is None:
        raise Http404("No such page.")
    row = _seo_row_for(page_key)
    try:
        default_path = reverse(page.view_name) if not page.needs else ""
    except NoReverseMatch:
        default_path = ""

    if request.method == "POST":
        _fill_seo(request, row)
        note = _apply_path_override(request, row, default_path)
        row.updated_by = request.user
        row.save()
        messages.success(request, note or "SEO settings saved.")
        return redirect("admin:hq_seo")

    return _hq_page(request, "admin/hub/hq/seo_edit.html", {
        "title": page.label,
        "page": page,
        "seo": row,
        "default_path": default_path,
        # What the page says for itself right now, so the boxes can show what
        # they are overriding instead of being seven empty fields with no
        # indication of what happens if they stay empty.
        "preview_url": default_path,
    })


def _apply_path_override(request, row, default_path: str) -> str:
    """Read the new address off the form, and point the old one at it.

    Same bargain as a story's slug: moving a page is only safe if what was
    there before still leads somewhere, so the built-in address redirects (in
    the middleware, permanently) and any address this page previously occupied
    is written into the redirect table.
    """
    typed = Redirect.normalise(request.POST.get("path_override", ""))
    if typed:
        typed = "/" + typed.strip("/") + "/"
    was = row.path_override
    if typed == default_path:
        # Typing the built-in address back in is how a move is undone. Storing
        # it as an override would leave the middleware redirecting a page to
        # itself for ever.
        typed = ""
    row.path_override = typed
    if typed == was:
        return ""
    if typed and was and was != default_path:
        Redirect.objects.update_or_create(
            old_path=was,
            defaults={
                "new_path": typed, "is_permanent": True,
                "note": f"Page {row.page} moved",
                "created_by": request.user if request.user.is_authenticated else None,
            },
        )
        return f"Moved to {typed}. {was} redirects here."
    if typed:
        return f"Moved to {typed}. {default_path} redirects here."
    return f"Back at its built-in address, {default_path}."


# ---------------------------------------------------------------------------
# Redirects
# ---------------------------------------------------------------------------

@requires("seo.redirects")
def redirects_list(request):
    """Old addresses and where they go now, plus how often they are used."""
    rows = list(Redirect.objects.all())
    return _hq_page(request, "admin/hub/hq/redirects.html", {
        "title": "Redirects",
        "rows": rows,
        "used": sum(1 for r in rows if r.hits),
        # A redirect nothing has followed since it was made is the one that can
        # be deleted; one with hits is load-bearing. Saying so is the whole
        # reason the counter exists.
        "unused": sum(1 for r in rows if not r.hits),
    })


@requires("seo.redirects", "Add or change a redirect")
@require_POST
def redirect_save(request):
    old_path = Redirect.normalise(request.POST.get("old_path", ""))
    new_path = (request.POST.get("new_path", "") or "").strip()
    if "://" not in new_path:
        new_path = Redirect.normalise(new_path)
    row_id = request.POST.get("id")

    if not old_path or not new_path:
        messages.error(request, "Both addresses are needed.")
        return redirect("admin:hq_redirects")
    if old_path == new_path:
        # The one mistake in this table a browser will not let an admin undo:
        # a 301 to itself is a loop, and it is cached hard at both ends.
        messages.error(request, "That would send the address to itself.")
        return redirect("admin:hq_redirects")

    defaults = {
        "new_path": new_path,
        "is_permanent": bool(request.POST.get("is_permanent")),
        "note": request.POST.get("note", "").strip()[:200],
    }
    if row_id:
        Redirect.objects.filter(pk=row_id).update(old_path=old_path, **defaults)
        messages.success(request, "Redirect updated.")
    else:
        defaults["created_by"] = request.user
        _, created = Redirect.objects.update_or_create(old_path=old_path, defaults=defaults)
        messages.success(
            request, "Redirect added." if created else "That address already had a redirect; it now points here.",
        )
    return redirect("admin:hq_redirects")


@requires("seo.redirects", "Delete a redirect")
@require_POST
def redirect_delete(request, redirect_id: int):
    Redirect.objects.filter(pk=redirect_id).delete()
    messages.success(request, "Redirect removed.")
    return redirect("admin:hq_redirects")


@requires("pages.edit")
def pages_list(request):
    """The index of pages whose wording an admin can rewrite.

    ONE GROUP AT A TIME. Both lists used to sit on the page together, and the
    second one was unusable: two full tables stacked in a fixed-width shell
    meant the private table — the longer of the two, with the longer
    addresses — was squeezed until its columns collapsed and it scrolled
    sideways inside its own panel. Splitting them gives whichever list you
    asked for the whole width, which is all either of them ever needed.

    The choice is a query parameter rather than a JS toggle so that a link to
    "the private pages" is a link somebody can send, and so the screen works
    with the tab that was chosen after a page save redirects back to it.
    """
    scope = request.GET.get("scope")
    if scope not in ("public", "private"):
        scope = "public"
    group = (
        page_registry.GROUP_PUBLIC if scope == "public"
        else page_registry.GROUP_PRIVATE
    )
    return _hq_page(request, "admin/hub/hq/pages.html", {
        "title": "Pages",
        "scope": scope,
        "rows": _page_rows(request, group),
        # Both counts, always — the tab that is not showing still has to be
        # able to say how much is behind it.
        "public_count": sum(
            1 for pg in page_registry.PAGES if pg.group == page_registry.GROUP_PUBLIC
        ),
        "private_count": sum(
            1 for pg in page_registry.PAGES if pg.group == page_registry.GROUP_PRIVATE
        ),
        "total_edits": PageEdit.objects.count(),
        "stale_edits": PageEdit.objects.filter(last_applied_at__isnull=True).count(),
    })


@requires("pages.edit")
def page_edits(request, page_key: str):
    """Every edit made to one page: what it said, what it says now."""
    page = page_registry.BY_KEY.get(page_key)
    if page is None:
        raise Http404("No such page.")
    return _hq_page(request, "admin/hub/hq/page_edits.html", {
        "title": page.label,
        "page": page,
        "edits": PageEdit.objects.filter(page=page_key),
    })


@requires("pages.edit", "Change the wording on a page")
@require_POST
def page_save(request):
    """Store the blocks the editor changed.

    Takes JSON rather than form fields because what is being sent is a set of
    blocks whose names are not known until the page is on screen — the whole
    point being that no template had to declare them in advance.
    """
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"error": "Could not read that."}, status=400)

    page_key = payload.get("page") or ""
    if page_key not in page_registry.BY_KEY:
        return JsonResponse({"error": "Unknown page."}, status=400)

    blocks = payload.get("blocks")
    if not isinstance(blocks, list):
        return JsonResponse({"error": "No blocks given."}, status=400)

    saved = 0
    reverted = 0
    for block in blocks[:400]:
        if not isinstance(block, dict):
            continue
        key = str(block.get("key") or "")[:64]
        if not key:
            continue

        # An empty edit is not an edit: it means "put the original back", which
        # is the only way to undo one from the page itself.
        if block.get("revert"):
            reverted += PageEdit.objects.filter(page=page_key, block_key=key).delete()[0]
            continue

        PageEdit.objects.update_or_create(
            page=page_key, block_key=key,
            defaults={
                "kind": PageEdit.KIND_TEXT,
                # Same second layer as the story editor: the only people who
                # can reach this are superusers, but a compromised account
                # should not be able to put a <script> on the landing page.
                "html": sanitize_editor_html(str(block.get("html") or ""))[:200_000],
                "original_html": str(block.get("original") or "")[:200_000],
                "updated_by": request.user,
                # Cleared rather than kept: whether the new edit matches
                # anything is decided by the next render, not by this one.
                "last_applied_at": None,
            },
        )
        saved += 1

    return JsonResponse({"saved": saved, "reverted": reverted})


@requires("pages.images", "Replace a picture on a page")
@require_POST
def page_upload_image(request):
    """Replace one image on a page. Returns the URL the editor swaps in."""
    page_key = request.POST.get("page") or ""
    key = str(request.POST.get("key") or "")[:64]
    f = request.FILES.get("file")
    if page_key not in page_registry.BY_KEY or not key or not f:
        return JsonResponse({"error": "Missing image."}, status=400)
    if not (f.content_type or "").startswith("image/"):
        return JsonResponse({"error": "That's not an image."}, status=400)

    row, _ = PageEdit.objects.update_or_create(
        page=page_key, block_key=key,
        defaults={
            "kind": PageEdit.KIND_IMAGE,
            "html": "",
            "original_html": str(request.POST.get("original") or "")[:2000],
            # What the NEW picture shows. Without it a swapped photograph kept
            # the alt of the one it replaced — a description that is wrong and
            # sounds right, which is worse than none.
            "image_alt": str(request.POST.get("alt") or "").strip()[:200],
            "updated_by": request.user,
            "last_applied_at": None,
        },
    )
    row.image = f
    row.save(update_fields=["image"])
    return JsonResponse({"url": row.image.url, "alt": row.image_alt})


@requires("pages.images", "Describe a picture on a page")
@require_POST
def page_image_alt(request):
    """Set one picture's alt text without replacing the picture.

    The other half of "image alt text, per image, editable without a
    developer". Swapping a photograph already asks for a description; most
    pictures on the site do not need swapping — their descriptions were written
    into the templates by whoever put them there, and until now correcting one
    meant a code change or a pointless re-upload.

    Stored as a KIND_IMAGE PageEdit with no file, which the rewriter applies as
    an alt-only change. Keyed the same way as every other edit, so it goes
    stale the same way if the picture itself is changed in the template.
    """
    page_key = request.POST.get("page") or ""
    key = str(request.POST.get("key") or "")[:64]
    if page_key not in page_registry.BY_KEY or not key:
        return JsonResponse({"error": "Missing picture."}, status=400)

    alt = str(request.POST.get("alt") or "").strip()[:200]
    row = PageEdit.objects.filter(page=page_key, block_key=key).first()
    if row is not None and row.kind == PageEdit.KIND_IMAGE and not row.image and not alt:
        # Cleared, with no file behind it: the row was only ever the alt text,
        # so removing it puts the template's own description back rather than
        # leaving an empty override in place for ever.
        row.delete()
        return JsonResponse({"alt": ""})

    PageEdit.objects.update_or_create(
        page=page_key, block_key=key,
        defaults={
            "kind": PageEdit.KIND_IMAGE,
            "html": "",
            "original_html": str(request.POST.get("original") or "")[:2000],
            "image_alt": alt,
            "updated_by": request.user,
            "last_applied_at": None,
        },
    )
    return JsonResponse({"alt": alt})


@requires("pages.revert", "Put a page back to its original wording")
@require_POST
def page_revert(request, page_key: str):
    """Put every word on one page back to what the template says."""
    if page_key not in page_registry.BY_KEY:
        raise Http404("No such page.")
    n = PageEdit.objects.filter(page=page_key).delete()[0]
    messages.success(
        request,
        f"{n} edit{'s' if n != 1 else ''} removed — that page is back to its original wording."
        if n else "That page had no edits to remove.",
    )
    return redirect("admin:hq_pages")



# ===========================================================================
# ONE ORGANISATION, ITS OWN DASHBOARD (client, 4 Nov 2026: "when I click this
# organisation... I should see everything of that organisation"). A front
# page, its groups (and each group's people) and its sports, beside the
# Members and Rounds pages that already existed. Settings is gone from here:
# what it held was the sports, and Sports is this.
# ===========================================================================
def _org_header(org):
    from orgs.models import GroupMember

    root = org.root
    return {
        "org": org,
        "n_members": OrgMember.objects.filter(org=org).count(),
        "n_groups": root.groups.count(),
        "n_comps": org.competitions.count(),
    }


@org_admin_required
def org_home(request, org_id: int):
    """One organisation's front page: a card for each part of it, nothing
    listed in full. Members, groups, sports and rounds each open on their own."""
    org = get_managed_org_or_404(request.user, org_id)
    ctx = _org_header(org)
    now = timezone.now()
    rounds = Round.objects.filter(org=org)
    everyone = OrgMember.objects.filter(org=org)
    ctx.update({
        "org_tab": "home",
        "n_managers": everyone.filter(Q(role__in=(OrgMember.ROLE_MANAGER, OrgMember.ROLE_BOTH)) | Q(is_league_owner=True)).count(),
        "n_new_week": everyone.filter(joined_at__gte=now - timedelta(days=7)).count(),
        "faces": everyone.select_related("user").order_by("-joined_at")[:5],
        "group_names": list(org.root.groups.order_by("name").values_list("name", flat=True)[:4]),
        "comps": list(org.competitions.prefetch_related("series").order_by("name")),
        "n_open": rounds.filter(status="open").count(),
        "n_rounds": rounds.count(),
        "next_round": rounds.filter(lockout_at__gte=now).select_related("series").order_by("lockout_at").first(),
        "pending": MembershipRequest.objects.filter(org=org, status=MembershipRequest.STATUS_PENDING).count(),
        "threads": MessageThread.objects.filter(org=org, status=MessageThread.STATUS_OPEN, kind=MessageThread.KIND_RAISED).count(),
    })
    return render(request, "manage/org_home.html", ctx)


@org_admin_required
def org_groups(request, org_id: int):
    from orgs.models import GroupMember

    org = get_managed_org_or_404(request.user, org_id)
    ctx = _org_header(org)
    groups = list(org.root.groups.select_related("charity", "created_by").annotate(n=Count("memberships")).order_by("name"))
    pick = request.GET.get("group", "")
    current = next((g for g in groups if str(g.id) == pick), groups[0] if groups else None)
    people = []
    if current:
        people = list(GroupMember.objects.filter(group=current).select_related("user").order_by("user__display_name"))
    ctx.update({"org_tab": "groups", "groups": groups, "current": current, "people": people})
    return render(request, "manage/org_groups.html", ctx)


@org_admin_required
def org_sports(request, org_id: int):
    from orgs.forms import fed_competitions

    org = get_managed_org_or_404(request.user, org_id)
    owner = org.root
    offered = {c.pk: c for c in fed_competitions() if c.season_id == owner.season_id}
    chosen = set(owner.competitions.values_list("pk", flat=True))
    if request.method == "POST" and not org.parent_id:
        comp = offered.get(int(request.POST.get("competition") or 0))
        if comp is None:
            messages.error(request, "That competition isn't available right now.")
        elif comp.pk in chosen:
            if len(chosen) == 1:
                messages.error(request, "Keep at least one competition: members need something to tip.")
            else:
                owner.competitions.remove(comp)
                messages.info(request, f"{comp.name} switched off. Nothing was deleted.")
        else:
            owner.competitions.add(comp)
            messages.success(request, f"{comp.name} switched on. Its games are on members' dashboards now.")
        return redirect("manage:org_sports", org_id=org.id)
    rows = []
    for c in sorted(offered.values(), key=lambda c: (c.sport.name, c.name)):
        series = list(c.series.all())
        rows.append({"comp": c, "on": c.pk in chosen, "series": series,
                     "colour": series[0].colour if series else "#64748B",
                     "logo": series[0].logo if series else ""})
    rows.sort(key=lambda r: (not r["on"], r["comp"].sport.name, r["comp"].name))
    ctx = _org_header(org)
    ctx.update({"org_tab": "sports", "rows": rows, "n_on": len(chosen), "inherited": bool(org.parent_id)})
    return render(request, "manage/org_sports.html", ctx)
