import json
import os
import shutil

from django.conf import settings
from django.contrib import admin
from django.contrib.admin.models import ADDITION, CHANGE, DELETION
from django.urls import path
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.html import format_html
from django.views.generic import RedirectView

from .models import AdminAccess, AuditLog, LoginEvent, StressTestRun


@admin.register(AdminAccess)
class AdminAccessAdmin(admin.ModelAdmin):
    """Where ``can_delete_real`` actually gets granted (client, 14 Oct
    2026: "only Ian can do so or give authorisation"). Deliberately plain
    Django admin rather than a page in the bespoke "your team" hub
    (team_views.py) — that flow already manages is_full_access and
    capability grants with its own audit trail, and bolting a differently-
    scoped, non-capability flag onto it was a bigger, riskier change than
    this feature needed. Changing it here is itself an admin action any
    full-access admin can already see in the audit log.
    """

    list_display = ("user", "is_full_access", "can_delete_real", "is_active", "note")
    list_editable = ("can_delete_real",)
    list_filter = ("is_full_access", "can_delete_real", "is_active")
    search_fields = ("user__email", "user__display_name")
    readonly_fields = ("user", "is_full_access", "created_by", "created_at")
    fields = ("user", "is_full_access", "can_delete_real", "is_active", "note", "created_by", "created_at")


@admin.register(LoginEvent)
class LoginEventAdmin(admin.ModelAdmin):
    list_display = ("created_at", "email", "user", "success", "ip_address")
    list_filter = ("success",)
    search_fields = ("email", "user__email", "ip_address")
    date_hierarchy = "created_at"
    # Written only by the login/failed-login signals — editing a row here
    # would just falsify the history.
    readonly_fields = ("user", "email", "success", "ip_address", "user_agent", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    """The audit log — who changed what, in the admin, and when.

    Django writes LogEntry on every admin save and delete but registers no
    ModelAdmin for it, so the only view of it anyone had was the dashboard's
    "recent actions" panel: your own last handful, and no way to see anybody
    else's or anything older. That is a strange gap in a control plane where
    several people share superuser.

    Read-only in all three directions. A record of what happened that can be
    edited is not a record of what happened, and deleting rows here is how an
    audit log stops being one.
    """
    list_display = ("action_time", "user", "content_type", "object_repr", "_action")
    list_filter = ("action_flag", "content_type")
    search_fields = ("object_repr", "change_message", "user__email")
    date_hierarchy = "action_time"
    list_select_related = ("user", "content_type")

    @admin.display(description="Action", ordering="action_flag")
    def _action(self, obj):
        return {ADDITION: "Added", CHANGE: "Changed", DELETION: "Deleted"}.get(
            obj.action_flag, obj.action_flag,
        )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(StressTestRun)
class StressTestRunAdmin(admin.ModelAdmin):
    list_display = (
        "label", "started_at", "total_requests", "success_count",
        "failure_count", "avg_response_ms", "requests_per_sec", "created_by",
    )
    list_filter = ("label",)
    search_fields = ("label", "target", "notes")
    date_hierarchy = "started_at"
    readonly_fields = ("created_by", "created_at", "_raw_results_pretty")
    fields = (
        "label", "target", "started_at", "finished_at",
        "total_requests", "success_count", "failure_count",
        "avg_response_ms", "p95_response_ms", "max_response_ms", "requests_per_sec",
        "notes", "_raw_results_pretty", "created_by", "created_at",
    )

    @admin.display(description="Raw results")
    def _raw_results_pretty(self, obj):
        if not obj.raw_results:
            return "—"
        return format_html("<pre>{}</pre>", json.dumps(obj.raw_results, indent=2, default=str))

    def save_model(self, request, obj, form, change):
        if not change and obj.created_by_id is None:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


# ---------------------------------------------------------------------------
# System report — a live-computed page inside the default /admin/, so the
# superuser has one control plane rather than a second custom dashboard.
# Bolted onto the existing admin.site via get_urls(), which is the documented
# way to add a page without a custom AdminSite subclass — admin.site.admin_view
# gives login/staff-required + CSRF + never-cache for free, the same wrapper
# Django uses for every built-in admin page.
# ---------------------------------------------------------------------------

def _day_buckets(dates, start, span):
    """Count datetimes into `span` one-day buckets starting at `start`.

    Counted in Python off one flat values_list rather than with TruncDate and
    an annotate, so the buckets land on calendar days in the project's display
    timezone rather than the database session's — an 11pm sign-up in Sydney
    belongs to that day, not the UTC one after it.
    """
    counts = [0] * span
    first = timezone.localtime(start).date()
    for value in dates:
        idx = (timezone.localtime(value).date() - first).days
        if 0 <= idx < span:
            counts[idx] += 1
    return counts


def system_report_view(request):
    from django.contrib.admin.sites import site
    from django.db.models import Count
    from django.shortcuts import render
    from django.http import HttpResponseForbidden

    if not request.user.is_superuser:
        return HttpResponseForbidden()

    from orgs.models import MembershipRequest, OrgMember, Organisation, Group
    from admin_panel.models import Enquiry
    from accounts.models import User
    from tipping.models import Tip

    now = timezone.now()
    last_24h = now - timezone.timedelta(hours=24)
    last_7d = now - timezone.timedelta(days=7)
    last_30d = now - timezone.timedelta(days=30)

    # How far back the trend charts look. Clamped to a short list rather than
    # trusting the querystring: the value sizes an in-memory bucket list and
    # widens four unbounded queries.
    span = 30
    try:
        requested = int(request.GET.get("days", 30))
        if requested in (7, 30, 90):
            span = requested
    except (TypeError, ValueError):
        pass
    window_start = (now - timezone.timedelta(days=span - 1)).replace(
        hour=0, minute=0, second=0, microsecond=0,
    )

    counts = {
        "users": User.objects.count(),
        "orgs": Organisation.objects.count(),
        "groups": Group.objects.count(),
        "memberships": OrgMember.objects.count(),
        "orgs_last_7d": Organisation.objects.filter(created_at__gte=last_7d).count(),
        "orgs_last_30d": Organisation.objects.filter(created_at__gte=last_30d).count(),
        "users_last_7d": User.objects.filter(date_joined__gte=last_7d).count(),
        "pending_join_requests": MembershipRequest.objects.filter(
            status=MembershipRequest.STATUS_PENDING,
        ).count(),
        "open_enquiries": Enquiry.objects.filter(status=Enquiry.STATUS_NEW).count(),
        "tips": Tip.objects.count(),
        "tips_last_7d": Tip.objects.filter(submitted_at__gte=last_7d).count(),
    }

    # The four things the top row was missing. Each of these has a screen an
    # admin visits regularly, and none of them had a number anywhere — so
    # "is there anything in News?" or "how many people can get into HQ?" meant
    # opening the page to find out.
    #
    # Guarded as a block: the report is a diagnostic screen and must still
    # render if one of these models is mid-migration. A chrome element is
    # never the thing that takes the admin down.
    try:
        from admin_panel.models import NewsPost, PageEdit
        from admin_panel import pages as page_registry

        from .models import AdminAccess

        counts.update({
            "news": NewsPost.objects.count(),
            "news_published": NewsPost.objects.filter(is_published=True).count(),
            "news_last_30d": NewsPost.objects.filter(published_at__gte=last_30d).count(),
            "pages": len(page_registry.PAGES),
            "pages_public": sum(
                1 for pg in page_registry.PAGES
                if pg.group == page_registry.GROUP_PUBLIC
            ),
            "page_edits": PageEdit.objects.count(),
            "enquiries": Enquiry.objects.count(),
            "enquiries_last_7d": Enquiry.objects.filter(created_at__gte=last_7d).count(),
            "team": AdminAccess.objects.count(),
            "team_active": AdminAccess.objects.filter(is_active=True).count(),
        })
    except Exception:
        pass

    login_counts = {
        "last_24h": LoginEvent.objects.filter(created_at__gte=last_24h, success=True).count(),
        "last_7d": LoginEvent.objects.filter(created_at__gte=last_7d, success=True).count(),
        "failed_last_24h": LoginEvent.objects.filter(created_at__gte=last_24h, success=False).count(),
        "failed_last_7d": LoginEvent.objects.filter(created_at__gte=last_7d, success=False).count(),
    }
    # Share of sign-in attempts that failed. A number worth watching on its own:
    # a normal week sits in single figures, and a spike is either an outage in
    # the login flow or somebody working through a password list.
    attempts_7d = login_counts["last_7d"] + login_counts["failed_last_7d"]
    login_counts["fail_rate_7d"] = round(
        login_counts["failed_last_7d"] / attempts_7d * 100, 1,
    ) if attempts_7d else 0.0

    labels = [
        timezone.localtime(window_start + timezone.timedelta(days=i)).strftime("%-d %b")
        for i in range(span)
    ]

    signups = _day_buckets(
        User.objects.filter(date_joined__gte=window_start).values_list("date_joined", flat=True),
        window_start, span,
    )
    new_orgs = _day_buckets(
        Organisation.objects.filter(created_at__gte=window_start).values_list("created_at", flat=True),
        window_start, span,
    )
    ok_logins = _day_buckets(
        LoginEvent.objects.filter(created_at__gte=window_start, success=True)
        .values_list("created_at", flat=True),
        window_start, span,
    )
    bad_logins = _day_buckets(
        LoginEvent.objects.filter(created_at__gte=window_start, success=False)
        .values_list("created_at", flat=True),
        window_start, span,
    )
    tips_daily = _day_buckets(
        Tip.objects.filter(submitted_at__gte=window_start).values_list("submitted_at", flat=True),
        window_start, span,
    )

    growth_chart = {
        "type": "area", "height": 260, "labels": labels,
        "summary": f"New members and new organisations per day over the last {span} days",
        "empty": f"Nobody signed up in the last {span} days",
        "series": [
            {"name": "New members", "color": "--gt-c1", "data": signups},
            {"name": "New organisations", "color": "--gt-c2", "data": new_orgs},
        ],
    }
    login_chart = {
        "type": "bar", "height": 260, "labels": labels, "stacked": True,
        "summary": f"Successful and failed sign-ins per day over the last {span} days",
        "empty": f"No sign-in attempts in the last {span} days",
        "series": [
            {"name": "Signed in", "color": "--gt-c4", "data": ok_logins},
            {"name": "Failed", "color": "--gt-c6", "data": bad_logins},
        ],
    }
    tips_chart = {
        "type": "area", "height": 220, "labels": labels,
        "summary": f"Tips submitted per day over the last {span} days",
        "empty": f"No tips submitted in the last {span} days",
        "legend": False,
        "series": [{"name": "Tips", "color": "--gt-c3", "data": tips_daily}],
    }

    # Organisation size mix. Bucketed rather than plotted per-org: with a few
    # hundred organisations a per-org chart is a wall, and the question this
    # answers is "are we selling to small rooms or to workplaces?".
    sized = (
        Organisation.objects.annotate(n=Count("members"))
        .values_list("n", flat=True)
    )
    size_buckets = [("1–10", 0), ("11–25", 0), ("26–50", 0), ("51–150", 0), ("151+", 0)]
    size_counts = [0, 0, 0, 0, 0]
    for n in sized:
        if n <= 10:
            size_counts[0] += 1
        elif n <= 25:
            size_counts[1] += 1
        elif n <= 50:
            size_counts[2] += 1
        elif n <= 150:
            size_counts[3] += 1
        else:
            size_counts[4] += 1
    size_chart = {
        "type": "donut", "height": 240,
        "centreLabel": "organisations",
        "unit": "Organisations",
        "empty": "No organisations yet",
        "summary": "Organisations grouped by how many members they have",
        "slices": [
            {"label": label, "value": size_counts[i], "color": f"--gt-c{i + 1}"}
            for i, (label, _) in enumerate(size_buckets)
        ],
    }

    # Biggest rooms on the platform.
    top_orgs = list(
        Organisation.objects.annotate(n=Count("members"))
        .filter(n__gt=0).order_by("-n")[:8]
        .values("id", "name", "n")
    )
    top_orgs_chart = {
        "type": "bar", "height": 240,
        "labels": [o["name"][:18] for o in top_orgs],
        "empty": "No organisations have members yet",
        "legend": False,
        "summary": "The eight organisations with the most members",
        "series": [{"name": "Members", "color": "--gt-c2", "data": [o["n"] for o in top_orgs]}],
    }

    enquiry_mix = list(Enquiry.objects.values("status").annotate(n=Count("id")))
    status_labels = dict(Enquiry.STATUS_CHOICES)
    status_colour = {
        Enquiry.STATUS_NEW: "--gt-c3",
        Enquiry.STATUS_REPLIED: "--gt-c1",
        Enquiry.STATUS_CLOSED: "--gt-c4",
    }
    enquiry_chart = {
        "type": "donut", "height": 240,
        "centreLabel": "enquiries",
        "unit": "Enquiries",
        "empty": "No enquiries yet",
        "summary": "Enquiries from the public contact form, by status",
        "slices": [
            {
                "label": status_labels.get(row["status"], row["status"]),
                "value": row["n"],
                "color": status_colour.get(row["status"], "--gt-c5"),
            }
            for row in enquiry_mix
        ],
    }

    recent_logins = list(LoginEvent.objects.select_related("user")[:10])
    recent_stress_tests = list(StressTestRun.objects.all()[:5])

    system = {}
    try:
        usage = shutil.disk_usage(str(settings.BASE_DIR))
        system["disk_total_gb"] = round(usage.total / (1024 ** 3), 1)
        system["disk_used_gb"] = round(usage.used / (1024 ** 3), 1)
        system["disk_free_gb"] = round(usage.free / (1024 ** 3), 1)
        system["disk_used_pct"] = round(usage.used / usage.total * 100, 1)
    except OSError:
        pass
    try:
        load1, load5, load15 = os.getloadavg()
        system["load_avg"] = (round(load1, 2), round(load5, 2), round(load15, 2))
        system["cpu_count"] = os.cpu_count() or 1
        # Load average is only readable against core count — 4.0 is idle on a
        # 16-core box and on fire on a single-core one.
        system["load_pct"] = min(100, round(load1 / system["cpu_count"] * 100, 1))
    except (OSError, AttributeError):
        pass

    return render(request, "admin/sysadmin/system_report.html", {
        **site.each_context(request),
        "title": "System report",
        "counts": counts,
        "login_counts": login_counts,
        "recent_logins": recent_logins,
        "recent_stress_tests": recent_stress_tests,
        "system": system,
        "generated_at": now,
        "span": span,
        "span_options": (7, 30, 90),
        "growth_chart": growth_chart,
        "login_chart": login_chart,
        "tips_chart": tips_chart,
        "size_chart": size_chart,
        "top_orgs": top_orgs,
        "top_orgs_chart": top_orgs_chart,
        "enquiry_chart": enquiry_chart,
    })


_original_get_urls = admin.site.get_urls


def _get_urls():
    # Imported here rather than at module scope: this module is executed by
    # admin autodiscovery, and importing another app's admin code at import
    # time is how circular-import problems get introduced. By the time
    # get_urls() is called every app is loaded.
    # The organisation admin's area kept these three for as long as it was the
    # only admin there was. They are GoodTip's own work, not any
    # organisation's: an enquiry is addressed to the company, the news feed is
    # the company's, and the sync panel drives the platform's fixtures. They
    # answer to the super admin, so they live here now.
    from admin_panel import views as manage_views
    from admin_panel import landing_views
    from admin_panel import search_views
    from admin_panel import guide_views

    from . import (
        custom_pricing_views, database_views, hub_views, media_views, org_admin_views, plan_admin_views,
        services_views, sports_views, team_views, waitlist_views,
    )

    custom = [
        path("system-report/", admin.site.admin_view(system_report_view), name="system_report"),

        # The hub screens the flat menu opens onto. One menu item, one page of
        # cards, one click to the thing itself — see sysadmin/hub_views.py for
        # why the rail stopped carrying ten disclosure groups.
        # DATABASES (client, 25 Oct 2026) — "instead of tables and models... I
        # see two databases". The hub, a database, a table, deleting (or
        # asking Ian to), and Ian's approvals. The literal routes come before
        # tables/<str:key>/ below, which would otherwise swallow "approvals".
        path("tables/", admin.site.admin_view(database_views.databases_hub), name="hq_tables"),
        path("tables/approvals/", admin.site.admin_view(database_views.deletion_requests), name="hq_deletions"),
        path("tables/backups/", admin.site.admin_view(database_views.backup_history), name="hq_backup_history"),
        path("tables/approvals/<int:pk>/decide/", admin.site.admin_view(database_views.deletion_decide),
             name="hq_deletion_decide"),
        path("tables/db/<str:db>/", admin.site.admin_view(database_views.database_detail), name="hq_database"),
        path("tables/db/<str:db>/<str:label>/", admin.site.admin_view(database_views.database_table),
             name="hq_database_table"),
        path("tables/db/<str:db>/<str:label>/<str:pk>/delete/", admin.site.admin_view(database_views.database_delete),
             name="hq_database_delete"),
        path("tables/db/<str:db>/<str:label>/<str:pk>/", admin.site.admin_view(database_views.database_record),
             name="hq_database_record"),
        # Two extra segments, not a <str:key> value — "live"/"staging" never
        # collide with an ordinary category key, whichever line runs first.
        # The old Live / Staging filter cards now open the two databases.
        path("tables/origin/<str:origin>/",
             admin.site.admin_view(lambda request, origin: redirect("admin:hq_database", db="live" if origin == "live" else "staging")),
             name="hq_tables_origin"),
        path("tables/<str:key>/", admin.site.admin_view(hub_views.tables_category),
             name="hq_tables_category"),
        path("sports/", admin.site.admin_view(sports_views.sports_hub), name="hq_sports"),
        path("sports/toggle/", admin.site.admin_view(sports_views.sports_toggle), name="hq_sports_toggle"),
        path("sports/library/refresh/", admin.site.admin_view(sports_views.library_refresh), name="hq_library_refresh"),
        path("security/", admin.site.admin_view(hub_views.security_hub), name="hq_security"),
        path("hq/", admin.site.admin_view(hub_views.hq_hub), name="hq_home"),
        path("your-team/", admin.site.admin_view(hub_views.team_hub), name="hq_team_home"),

        # THE MEDIA LIBRARY and THE SERVICES SCREEN, both new on 20 Sep 2026.
        #
        # Media answers "where is this picture shown, and how do I change it" —
        # a question that previously had no answer inside the product at all,
        # because half of what the site displays is not in the database.
        #
        # Services answers "is the thing that runs on its own still running" for
        # the five that do: the email, the feeds, Prefect, MatchReader and the
        # recap writer. Each is gated on the capability it is about rather than
        # on is_superuser, so a restricted administrator sees the screens their
        # account exists to use.
        path("media/", admin.site.admin_view(media_views.media_hub), name="hq_media"),
        path("media/item/", admin.site.admin_view(media_views.media_detail),
             name="hq_media_detail"),
        # The one action in the library that edits the codebase. POST only,
        # behind a tick box, and it says what it does before it does it.
        path("media/replace/", admin.site.admin_view(media_views.media_replace),
             name="hq_media_replace"),
        path("services/", admin.site.admin_view(services_views.services_hub),
             name="hq_services"),
        path("services/recaps/", admin.site.admin_view(services_views.recap_reviews),
             name="hq_recap_reviews"),

        # THE WAITING LIST, 25 Sep 2026. Everyone who joined from the holding
        # page, and the one email that tells them GoodTip is open — written
        # here, sent now or at a time chosen, see sysadmin/waitlist_views.py.
        path("waitlist/", admin.site.admin_view(waitlist_views.waitlist_hub), name="hq_waitlist"),
        path("waitlist/<int:pk>/", admin.site.admin_view(waitlist_views.waitlist_person),
             name="hq_waitlist_person"),
        path("waitlist/invitation/", admin.site.admin_view(waitlist_views.invitation),
             name="hq_waitlist_invitation"),
        path("waitlist/invitation/preview/", admin.site.admin_view(waitlist_views.invitation_preview),
             name="hq_waitlist_preview"),

        # CUSTOM PRICING, 11 Oct 2026 — organisations asking for a price
        # outside the five published plans, see sysadmin/custom_pricing_views.py.
        path("custom-pricing/", admin.site.admin_view(custom_pricing_views.custom_pricing_hub),
             name="hq_custom_pricing"),
        path("custom-pricing/<int:request_id>/",
             admin.site.admin_view(custom_pricing_views.custom_pricing_detail),
             name="hq_custom_pricing_detail"),
        path("custom-pricing/<int:request_id>/decide/",
             admin.site.admin_view(custom_pricing_views.custom_pricing_decide),
             name="hq_custom_pricing_decide"),
        path("custom-pricing/<int:request_id>/reply/",
             admin.site.admin_view(custom_pricing_views.custom_pricing_reply),
             name="hq_custom_pricing_reply"),

        # PLANS, 19 Oct 2026 — Ian's own edits to the five published plans
        # and the standing custom packages, see sysadmin/plan_admin_views.py.
        path("plans/", admin.site.admin_view(plan_admin_views.plan_admin_hub), name="hq_plan_admin"),
        # The two literal "packages/" routes have to come before the
        # catch-all <str:tier> one below — "plans/<str:tier>/save/" would
        # otherwise match "plans/packages/save/" first, with tier="packages".
        path("plans/packages/new/",
             admin.site.admin_view(plan_admin_views.package_new), name="hq_custom_package_new"),
        path("plans/packages/<int:pk>/",
             admin.site.admin_view(plan_admin_views.package_detail), name="hq_custom_package_detail"),
        path("plans/packages/save/",
             admin.site.admin_view(plan_admin_views.custom_package_save), name="hq_custom_package_save"),
        path("plans/packages/<int:pk>/save/",
             admin.site.admin_view(plan_admin_views.custom_package_save), name="hq_custom_package_edit"),

        # SET UP AN ORGANISATION FOR SOMEONE ELSE, 19 Oct 2026 — see
        # sysadmin/org_admin_views.py.
        path("orgs/new/", admin.site.admin_view(org_admin_views.org_admin_hub), name="hq_org_admin"),
        path("orgs/new/create/", admin.site.admin_view(org_admin_views.org_admin_create),
             name="hq_org_admin_create"),
        path("plans/<str:tier>/",
             admin.site.admin_view(plan_admin_views.plan_detail), name="hq_plan_detail"),
        path("plans/<str:tier>/save/",
             admin.site.admin_view(plan_admin_views.plan_override_save), name="hq_plan_override_save"),

        path("sync/", admin.site.admin_view(manage_views.sync_panel), name="hq_sync"),

        path("enquiries/", admin.site.admin_view(manage_views.enquiries), name="hq_enquiries"),
        path("enquiries/<int:enquiry_id>/", admin.site.admin_view(manage_views.enquiry_detail),
             name="hq_enquiry_detail"),

        path("news/", admin.site.admin_view(manage_views.news_list), name="hq_news"),
        path("news/new/", admin.site.admin_view(manage_views.news_new), name="hq_news_new"),
        path("news/upload-image/", admin.site.admin_view(manage_views.news_upload_image),
             name="hq_news_upload_image"),
        path("news/<int:post_id>/edit/", admin.site.admin_view(manage_views.news_edit),
             name="hq_news_edit"),
        path("news/<int:post_id>/toggle/", admin.site.admin_view(manage_views.news_toggle),
             name="hq_news_toggle"),
        path("news/<int:post_id>/announce/", admin.site.admin_view(manage_views.news_announce),
             name="hq_news_announce"),
        path("news/<int:post_id>/delete/", admin.site.admin_view(manage_views.news_delete),
             name="hq_news_delete"),

        # Delegated administration: who the admins are, what they may do,
        # the queue of work waiting on approval, and the record of all of it.
        # ONE ENTRY IN THE RAIL, four rooms behind it. The hub is what the
        # menu points at; hq_team, hq_reviews, hq_my_work and hq_activity keep
        # their own addresses because every link, bookmark and redirect in the
        # area already names them.
        # ONE TEAM HUB, not two. Staging grew its own hub in the HQ shell at
        # the same time this rail was being flattened, so for a while "Your
        # team" meant two different pages depending on which menu you came
        # from -- and the back link out of Your work landed on the other one.
        # The card hub at `your-team/` is the one that survived: it is the
        # shape the other three hubs use, and it degrades for a restricted
        # administrator instead of refusing them. This address stays alive
        # because bookmarks and the area's own links already name it.
        path("team/hub/", RedirectView.as_view(pattern_name="admin:hq_team_home"),
             name="hq_team_hub"),
        path("team/", admin.site.admin_view(team_views.team), name="hq_team"),
        path("team/new/", admin.site.admin_view(team_views.team_new), name="hq_team_new"),
        path("team/<int:access_id>/", admin.site.admin_view(team_views.team_edit),
             name="hq_team_edit"),
        path("team/<int:access_id>/resend/", admin.site.admin_view(team_views.team_resend),
             name="hq_team_resend"),
        path("team/<int:access_id>/toggle/", admin.site.admin_view(team_views.team_toggle),
             name="hq_team_toggle"),

        path("reviews/", admin.site.admin_view(team_views.reviews), name="hq_reviews"),
        path("reviews/<int:request_id>/", admin.site.admin_view(team_views.review_detail),
             name="hq_review_detail"),

        path("my-work/", admin.site.admin_view(team_views.my_work), name="hq_my_work"),
        path("tasks/new/", admin.site.admin_view(team_views.task_new), name="hq_task_new"),
        path("tasks/<int:task_id>/done/", admin.site.admin_view(team_views.task_done),
             name="hq_task_done"),

        path("activity/", admin.site.admin_view(team_views.activity), name="hq_activity"),

        # Pages — one editor for the whole site.
        #
        # This replaced two. "Site content" owned the home page and declared
        # its slots in site_blocks.py; a separate slot editor owned four other
        # public pages and discovered its slots by scanning template source for
        # {% templatetag openblock %} ptext {% templatetag closeblock %} tags.
        # Neither could touch anything behind the login, both needed every
        # editable sentence marked up in advance, and their own note said which
        # of the two to keep was an open question. The client answered it: one
        # editor, every public page and every private one, nothing to mark up.
        path("seo/", admin.site.admin_view(manage_views.seo_list), name="hq_seo"),
        path("seo/page/<str:page_key>/", admin.site.admin_view(manage_views.seo_edit),
             name="hq_seo_edit"),
        path("landing/", admin.site.admin_view(landing_views.landing_list), name="hq_landing"),
        path("landing/new/", admin.site.admin_view(landing_views.landing_new), name="hq_landing_new"),
        path("landing/audiences/", admin.site.admin_view(landing_views.landing_audiences),
             name="hq_landing_audiences"),
        path("landing/open/<slug:slug>/", admin.site.admin_view(landing_views.landing_open),
             name="hq_landing_open"),
        path("landing/<int:page_id>/", admin.site.admin_view(landing_views.landing_edit),
             name="hq_landing_edit"),
        path("landing/<int:page_id>/preview/", admin.site.admin_view(landing_views.landing_preview),
             name="hq_landing_preview"),
        path("landing/<int:page_id>/duplicate/", admin.site.admin_view(landing_views.landing_duplicate),
             name="hq_landing_duplicate"),
        path("landing/<int:page_id>/toggle/", admin.site.admin_view(landing_views.landing_toggle),
             name="hq_landing_toggle"),
        path("landing/<int:page_id>/delete/", admin.site.admin_view(landing_views.landing_delete),
             name="hq_landing_delete"),
        path("search/", admin.site.admin_view(search_views.search_overview), name="hq_search"),
        path("search/watch/", admin.site.admin_view(search_views.search_watch_add), name="hq_search_watch"),
        path("search/watch/<int:kw_id>/remove/", admin.site.admin_view(search_views.search_watch_remove),
             name="hq_search_unwatch"),
        path("search/refresh/", admin.site.admin_view(search_views.search_refresh), name="hq_search_refresh"),
        path("guides/", admin.site.admin_view(guide_views.guides_list), name="hq_guides"),
        path("guides/new/", admin.site.admin_view(guide_views.guide_new), name="hq_guides_new"),
        path("guides/retry/", admin.site.admin_view(guide_views.guide_retry), name="hq_guides_retry"),
        path("guides/export/", admin.site.admin_view(guide_views.guide_export), name="hq_guides_export"),
        path("guides/<int:guide_id>/", admin.site.admin_view(guide_views.guide_save), name="hq_guides_save"),
        path("redirects/", admin.site.admin_view(manage_views.redirects_list),
             name="hq_redirects"),
        path("redirects/save/", admin.site.admin_view(manage_views.redirect_save),
             name="hq_redirect_save"),
        path("redirects/<int:redirect_id>/delete/",
             admin.site.admin_view(manage_views.redirect_delete),
             name="hq_redirect_delete"),
        path("pages/", admin.site.admin_view(manage_views.pages_list), name="hq_pages"),
        path("pages/save/", admin.site.admin_view(manage_views.page_save), name="hq_page_save"),
        path("pages/upload-image/", admin.site.admin_view(manage_views.page_upload_image),
             name="hq_page_upload_image"),
        path("pages/image-alt/", admin.site.admin_view(manage_views.page_image_alt),
             name="hq_page_image_alt"),
        path("pages/<str:page_key>/", admin.site.admin_view(manage_views.page_edits),
             name="hq_page_edits"),
        path("pages/<str:page_key>/revert/", admin.site.admin_view(manage_views.page_revert),
             name="hq_page_revert"),
    ]
    return custom + _original_get_urls()


admin.site.get_urls = _get_urls
