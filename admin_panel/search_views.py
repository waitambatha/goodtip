"""HQ > Search: how the site is found (Ian, 17 Dec 2026).

The SEO screen is what we TELL Google; this one is what Google tells us back —
the search terms people used, clicks, impressions and position, per term and
per page; which of our pages are indexed and why not; and a watch list of the
terms the team is going after, followed over time.

All of it read from what sync_search_console stored (admin_panel.models:
SearchDay, SearchPageStatus, WatchedKeyword, SearchSyncRun). Opening this page
never calls Google; "Refresh now" does, once.
"""
from datetime import timedelta

from django.contrib import messages
from django.db.models import F, FloatField, Max, Sum
from django.db.models.functions import Cast
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from sysadmin.guards import requires

from . import search_console
from .models import SearchDay, SearchPageStatus, SearchSyncRun, WatchedKeyword
from .views import _hq_page

PERIODS = (7, 28, 90)
TOP = 250


def _window(days):
    end = SearchDay.objects.aggregate(m=Max("date"))["m"] or (timezone.localdate() - timedelta(days=3))
    start = end - timedelta(days=days - 1)
    return start, end, start - timedelta(days=days), start - timedelta(days=1)


def _grouped(qs, key):
    """Clicks, impressions, CTR and impression-weighted position per `key`."""
    rows = (
        qs.values(key)
        .annotate(
            sum_c=Sum("clicks"), sum_i=Sum("impressions"),
            sum_w=Sum(F("position") * Cast("impressions", FloatField())),
        )
    )
    out = {}
    for r in rows:
        imp = r["sum_i"] or 0
        out[r[key]] = {
            "key": r[key], "clicks": r["sum_c"] or 0, "impressions": imp,
            "ctr": (100.0 * (r["sum_c"] or 0) / imp) if imp else 0.0,
            "position": (r["sum_w"] / imp) if imp else None,
        }
    return out


def _with_change(now: dict, before: dict):
    for k, row in now.items():
        prev = before.get(k)
        # Positive = moved UP the results (a smaller number is better).
        if prev and prev["position"] and row["position"]:
            row["change"] = round(prev["position"] - row["position"], 1)
        else:
            row["change"] = None
        row["was_clicks"] = prev["clicks"] if prev else 0
    return now


def _path(url: str) -> str:
    origin = search_console.public_origin()
    return url[len(origin):] if url.startswith(origin) else url


@requires("seo.insights")
def search_overview(request):
    try:
        days = int(request.GET.get("days", 28))
    except ValueError:
        days = 28
    if days not in PERIODS:
        days = 28
    start, end, pstart, pend = _window(days)
    cur = SearchDay.objects.filter(date__gte=start, date__lte=end)
    prev = SearchDay.objects.filter(date__gte=pstart, date__lte=pend)

    terms = _with_change(_grouped(cur, "query"), _grouped(prev, "query"))
    q = (request.GET.get("q") or "").strip().lower()
    term_rows = sorted(terms.values(), key=lambda r: (-r["clicks"], -r["impressions"]))
    if q:
        term_rows = [r for r in term_rows if q in r["key"].lower()]

    pages = _with_change(_grouped(cur, "page"), _grouped(prev, "page"))
    status = {s.url: s for s in SearchPageStatus.objects.all()}
    top_term = {}
    for r in cur.values("page", "query").annotate(c=Sum("clicks"), i=Sum("impressions")).order_by("page", "-c", "-i"):
        top_term.setdefault(r["page"], r["query"])
    page_rows = sorted(pages.values(), key=lambda r: (-r["clicks"], -r["impressions"]))
    for r in page_rows:
        r["path"] = _path(r["key"])
        r["status"] = status.get(r["key"])
        r["top_term"] = top_term.get(r["key"], "")

    watched = []
    for w in WatchedKeyword.objects.all():
        now_row = _grouped(cur.filter(query__iexact=w.phrase), "query")
        was_row = _grouped(prev.filter(query__iexact=w.phrase), "query")
        n = next(iter(now_row.values()), None)
        p = next(iter(was_row.values()), None)
        watched.append({
            "kw": w, "now": n,
            "change": round(p["position"] - n["position"], 1) if (n and p and n["position"] and p["position"]) else None,
            "near": sorted(
                (r for r in terms.values() if w.phrase in r["key"].lower() and r["key"].lower() != w.phrase),
                key=lambda r: -r["impressions"],
            )[:3],
        })

    # Indexing, for the addresses we want indexed.
    wanted = set(search_console.our_addresses())
    checked = [s for s in status.values() if s.url in wanted]
    for s in checked:
        s.path = _path(s.url)
    not_indexed = sorted((s for s in checked if s.verdict and not s.is_indexed), key=lambda s: s.url)
    mismatched = [s for s in checked if s.canonical_mismatch]
    stale_cut = timezone.now() - timedelta(days=30)
    stale = [s for s in checked if s.is_indexed and s.last_crawl and s.last_crawl < stale_cut]
    unchecked = len(wanted) - len(checked)

    agg = cur.aggregate(
        sum_c=Sum("clicks"), sum_i=Sum("impressions"),
        sum_w=Sum(F("position") * Cast("impressions", FloatField())),
    )
    t = {"clicks": agg["sum_c"] or 0, "impressions": agg["sum_i"] or 0, "weighted": agg["sum_w"] or 0}
    avg_pos = (t["weighted"] / t["impressions"]) if t["impressions"] else None

    return _hq_page(request, "admin/hub/hq/search.html", {
        "title": "Search",
        "configured": search_console.is_configured(),
        "site": search_console.site(),
        "has_data": SearchDay.objects.exists(),
        "days": days, "periods": PERIODS, "start": start, "end": end, "q": q,
        "clicks": t["clicks"], "impressions": t["impressions"],
        "ctr": (100.0 * t["clicks"] / t["impressions"]) if t["impressions"] else 0.0,
        "avg_position": avg_pos,
        "terms": term_rows[:TOP], "terms_total": len(term_rows),
        "pages": page_rows[:TOP],
        "watched": watched,
        "indexed_count": sum(1 for s in checked if s.is_indexed),
        "wanted_count": len(wanted),
        "not_indexed": not_indexed, "mismatched": mismatched, "stale": stale, "unchecked": unchecked,
        "last_run": SearchSyncRun.objects.first(),
    })


@require_POST
@requires("seo.insights")
def search_watch_add(request):
    phrase = " ".join((request.POST.get("phrase") or "").lower().split())[:200]
    if phrase:
        WatchedKeyword.objects.get_or_create(
            phrase=phrase, defaults={"note": (request.POST.get("note") or "")[:200], "added_by": request.user},
        )
        messages.success(request, f"Watching \u201c{phrase}\u201d.")
    return redirect(reverse("admin:hq_search") + "#watched")


@require_POST
@requires("seo.insights")
def search_watch_remove(request, kw_id: int):
    WatchedKeyword.objects.filter(pk=kw_id).delete()
    messages.success(request, "No longer watching that term.")
    return redirect("admin:hq_search")


@require_POST
@requires("seo.insights")
def search_refresh(request):
    """Run the sync now: the analytics and a small batch of page checks, so
    the button answers in seconds rather than minutes. The daily job does the
    rest."""
    if not search_console.is_configured():
        messages.error(request, "Search Console is not connected yet. See Set-up.")
        return redirect("admin:hq_search")
    run = search_console.sync(inspect_limit=20)
    (messages.success if run.ok else messages.error)(request, run.message)
    return redirect("admin:hq_search")
