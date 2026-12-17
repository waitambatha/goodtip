"""Google Search Console, read-only: what people searched, where we showed,
and whether each of our pages is indexed (Ian, 17 Dec 2026).

SET-UP, ONCE, OUTSIDE THE CODE
------------------------------
1. Search Console has the property — a Domain property, verified by a DNS TXT
   record, covers http/https and www in one: "sc-domain:goodtip.com.au".
2. A Google Cloud service account with the Search Console API enabled; its
   JSON key saved ON THE SERVER, outside the checkout, readable only by the
   app user.
3. That service account's email added in Search Console > Settings > Users
   and permissions, as a Restricted user (read is all this needs).
4. In the site's .env:
       GSC_CREDENTIALS_FILE=/home/mbatha-goodtip/secrets/search-console.json
       GSC_SITE=sc-domain:goodtip.com.au      (the default)

Nothing here ever writes to Search Console: the scope is
webmasters.readonly. Until GSC_CREDENTIALS_FILE is set the job does nothing
and HQ > Search shows these steps instead of numbers.

TWO CALLS
---------
* Search Analytics — clicks, impressions and average position by day, search
  term and page. Google's figures settle two to three days after the day, so
  every run re-reads the last week and replaces it.
* URL Inspection — one call per address, 2,000 a day per property. Each run
  checks the addresses checked longest ago, a batch at a time, so every page
  comes round within a few days without going near the quota.
"""
import logging
from datetime import date, timedelta
from urllib.parse import quote

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import SearchDay, SearchPageStatus, SearchSyncRun

log = logging.getLogger(__name__)

SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
API = "https://searchconsole.googleapis.com"
FIRST_RUN_DAYS = 90     # how far back the very first fetch reaches
REREAD_DAYS = 7         # Google revises recent days; re-read this many each run
ROW_LIMIT = 25000       # Google's maximum per request
INSPECT_BATCH = 150     # addresses checked per run (quota: 2,000 a day)


class NotConfigured(Exception):
    pass


def site() -> str:
    return getattr(settings, "GSC_SITE", "") or "sc-domain:goodtip.com.au"


def public_origin() -> str:
    return getattr(settings, "GSC_PUBLIC_ORIGIN", "") or "https://goodtip.com.au"


def credentials_file() -> str:
    return getattr(settings, "GSC_CREDENTIALS_FILE", "") or ""


def is_configured() -> bool:
    import os

    path = credentials_file()
    return bool(path) and os.path.isfile(path)


def session():
    """An authorised HTTP session for the service account. google-auth is
    imported here, not at the top, so the rest of the site never needs it."""
    if not is_configured():
        raise NotConfigured("GSC_CREDENTIALS_FILE is not set, or the file is not there.")
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2 import service_account

    creds = service_account.Credentials.from_service_account_file(credentials_file(), scopes=[SCOPE])
    return AuthorizedSession(creds)


def _post(http, path: str, body: dict) -> dict:
    resp = http.post(API + path, json=body, timeout=60)
    if resp.status_code >= 400:
        try:
            msg = resp.json().get("error", {}).get("message", "")
        except ValueError:
            msg = resp.text[:200]
        raise RuntimeError(f"Search Console said {resp.status_code}: {msg}")
    return resp.json()


def fetch_analytics(http, start: date, end: date) -> list:
    """Every (date, query, page) row Google has for the range."""
    rows, start_row = [], 0
    path = f"/webmasters/v3/sites/{quote(site(), safe='')}/searchAnalytics/query"
    while True:
        data = _post(http, path, {
            "startDate": start.isoformat(), "endDate": end.isoformat(),
            "dimensions": ["date", "query", "page"], "type": "web",
            "rowLimit": ROW_LIMIT, "startRow": start_row, "dataState": "all",
        })
        got = data.get("rows", [])
        rows += got
        if len(got) < ROW_LIMIT:
            return rows
        start_row += ROW_LIMIT


def store_analytics(rows: list, start: date, end: date) -> int:
    """Replace the stored days in [start, end] with `rows`."""
    objs = []
    for r in rows:
        d, q, p = (r.get("keys") or [None, None, None])[:3]
        if not (d and q and p):
            continue
        objs.append(SearchDay(
            date=date.fromisoformat(d), query=q[:500], page=p[:500],
            clicks=int(r.get("clicks", 0)), impressions=int(r.get("impressions", 0)),
            position=float(r.get("position", 0) or 0),
        ))
    with transaction.atomic():
        SearchDay.objects.filter(date__gte=start, date__lte=end).delete()
        SearchDay.objects.bulk_create(objs, batch_size=2000, ignore_conflicts=True)
    return len(objs)


def inspect(http, url: str) -> dict:
    data = _post(http, "/v1/urlInspection/index:inspect", {
        "inspectionUrl": url, "siteUrl": site(), "languageCode": "en-AU",
    })
    return (data.get("inspectionResult") or {}).get("indexStatusResult") or {}


def store_inspection(url: str, result: dict | None, error: str = "") -> SearchPageStatus:
    row, _ = SearchPageStatus.objects.get_or_create(url=url)
    if result is not None:
        crawl = result.get("lastCrawlTime")
        row.verdict = result.get("verdict", "")[:40]
        row.coverage = result.get("coverageState", "")[:200]
        row.indexing_state = result.get("indexingState", "")[:60]
        row.robots_state = result.get("robotsTxtState", "")[:60]
        row.page_fetch_state = result.get("pageFetchState", "")[:60]
        row.google_canonical = result.get("googleCanonical", "")[:500]
        row.user_canonical = result.get("userCanonical", "")[:500]
        row.last_crawl = parse_datetime(crawl) if crawl else None
    row.error = error[:300]
    row.checked_at = timezone.now()
    row.save()
    return row


def our_addresses() -> list:
    """The addresses we want indexed: what the live sitemap lists, written on
    the live origin (Search Console only answers for the property's own URLs,
    so staging's addresses would be refused)."""
    from goodtip.sitemaps import SITEMAPS

    out = []
    for cls in SITEMAPS.values():
        sm = cls()
        for item in sm.items():
            loc = sm.location(item)
            out.append(public_origin() + loc)
    seen = set()
    return [u for u in out if not (u in seen or seen.add(u))]


def due_for_inspection(limit: int = INSPECT_BATCH) -> list:
    """Addresses never checked first, then the ones checked longest ago."""
    wanted = our_addresses()
    known = dict(SearchPageStatus.objects.filter(url__in=wanted).values_list("url", "checked_at"))
    never = [u for u in wanted if u not in known]
    stale = sorted((u for u in wanted if u in known), key=lambda u: known[u])
    return (never + stale)[:limit]


def sync(*, analytics=True, inspect_limit: int = INSPECT_BATCH, http=None) -> SearchSyncRun:
    """One run: re-read recent analytics, check a batch of addresses."""
    run = SearchSyncRun.objects.create()
    notes = []
    try:
        http = http or session()
        if analytics:
            end = timezone.localdate() - timedelta(days=1)
            latest = SearchDay.objects.order_by("-date").values_list("date", flat=True).first()
            start = (latest - timedelta(days=REREAD_DAYS)) if latest else (end - timedelta(days=FIRST_RUN_DAYS))
            rows = fetch_analytics(http, start, end)
            run.rows = store_analytics(rows, start, end)
            notes.append(f"{run.rows} search rows for {start:%d %b} to {end:%d %b}.")
        failed = 0
        for url in due_for_inspection(inspect_limit):
            try:
                store_inspection(url, inspect(http, url))
                run.pages_checked += 1
            except RuntimeError as e:
                store_inspection(url, None, str(e))
                failed += 1
                if "429" in str(e) or "quota" in str(e).lower():
                    notes.append("Stopped checking pages: Google's daily quota is used up.")
                    break
        notes.append(f"{run.pages_checked} pages checked" + (f", {failed} could not be." if failed else "."))
        run.ok = True
    except NotConfigured as e:
        notes.append(str(e))
    except Exception as e:  # noqa: BLE001 — the run is recorded either way
        log.exception("search console sync failed")
        notes.append(f"Failed: {e}")
    run.message = " ".join(notes)
    run.finished_at = timezone.now()
    run.save()
    return run
