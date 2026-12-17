"""HQ > Search and the Search Console sync (Ian, 17 Dec 2026). Google is never
called: the sync is handed a fake session that answers like the API does."""
from datetime import date, timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from . import search_console
from .models import NewsPost, SearchDay, SearchPageStatus, SearchSyncRun, WatchedKeyword
from .tests import sign_in_to_hq

User = get_user_model()
O = "https://goodtip.com.au"


class _Resp:
    def __init__(self, data, status=200):
        self._data, self.status_code, self.text = data, status, ""

    def json(self):
        return self._data


class FakeGoogle:
    """Answers searchAnalytics/query and urlInspection/index:inspect."""

    def __init__(self, rows=None, indexed=()):
        self.rows, self.indexed, self.calls = rows or [], set(indexed), []

    def post(self, url, json=None, timeout=None):
        self.calls.append((url, json))
        if "searchAnalytics" in url:
            return _Resp({"rows": self.rows})
        u = json["inspectionUrl"]
        ok = u in self.indexed
        return _Resp({"inspectionResult": {"indexStatusResult": {
            "verdict": "PASS" if ok else "NEUTRAL",
            "coverageState": "Submitted and indexed" if ok else "Discovered - currently not indexed",
            "googleCanonical": u if ok else "", "userCanonical": u,
            "lastCrawlTime": "2026-12-10T03:00:00Z" if ok else None,
        }}})


def _day(d, q, page, clicks, imp, pos):
    return SearchDay.objects.create(date=d, query=q, page=O + page, clicks=clicks, impressions=imp, position=pos)


class SyncTests(TestCase):
    def test_a_run_stores_search_rows_and_index_checks(self):
        NewsPost.objects.create(title="A", slug="a", is_published=True)
        d = (date.today() - timedelta(days=3)).isoformat()
        g = FakeGoogle(
            rows=[{"keys": [d, "footy tipping", O + "/"], "clicks": 4, "impressions": 90, "position": 7.5}],
            indexed={O + "/"},
        )
        run = search_console.sync(http=g)
        self.assertTrue(run.ok, run.message)
        row = SearchDay.objects.get()
        self.assertEqual((row.query, row.clicks, row.impressions, row.position), ("footy tipping", 4, 90, 7.5))
        self.assertTrue(SearchPageStatus.objects.get(url=O + "/").is_indexed)
        self.assertFalse(SearchPageStatus.objects.get(url=O + "/news/a/").is_indexed)
        # Only the property's own addresses are ever inspected.
        inspected = [j["inspectionUrl"] for u, j in g.calls if "inspect" in u]
        self.assertTrue(all(u.startswith(O + "/") for u in inspected))

    def test_rereading_a_day_replaces_it(self):
        d = date.today() - timedelta(days=3)
        _day(d, "old", "/", 1, 1, 1)
        g = FakeGoogle(rows=[{"keys": [d.isoformat(), "new", O + "/"], "clicks": 2, "impressions": 3, "position": 4}])
        search_console.sync(http=g, inspect_limit=0)
        self.assertEqual(list(SearchDay.objects.values_list("query", flat=True)), ["new"])

    def test_the_job_does_nothing_until_connected(self):
        out = StringIO()
        call_command("sync_search_console", stdout=out)
        self.assertFalse(SearchSyncRun.objects.exists())


class ScreenTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(email="s@goodtip.test", password="Str0ng!pass", display_name="S")
        sign_in_to_hq(self.client, self.admin)

    def test_not_connected_shows_the_steps(self):
        html = self.client.get(reverse("admin:hq_search")).content.decode()
        self.assertIn("Connect Google Search Console", html)
        self.assertIn("GSC_CREDENTIALS_FILE", html)

    def test_terms_are_summed_with_position_weighted_by_impressions(self):
        end = date.today() - timedelta(days=3)
        _day(end, "footy tipping", "/", 3, 100, 10.0)
        _day(end - timedelta(days=1), "footy tipping", "/news/", 1, 300, 2.0)
        # The period before: it sat lower, so it has moved up.
        _day(end - timedelta(days=30), "footy tipping", "/", 0, 50, 20.0)
        html = self.client.get(reverse("admin:hq_search") + "?days=28").content.decode()
        self.assertIn("footy tipping", html)
        # (10*100 + 2*300) / 400 = 4.0
        self.assertIn(">4.0<", html)
        self.assertIn("is-up", html)

    def test_watching_a_term(self):
        self.client.post(reverse("admin:hq_search_watch"), {"phrase": "  Footy Tipping  For Charity "})
        kw = WatchedKeyword.objects.get()
        self.assertEqual(kw.phrase, "footy tipping for charity")
        html = self.client.get(reverse("admin:hq_search")).content.decode()
        self.assertIn("not showing yet", html)
        self.client.post(reverse("admin:hq_search_unwatch", args=[kw.id]))
        self.assertFalse(WatchedKeyword.objects.exists())

    def test_hq_has_a_search_tile(self):
        html = self.client.get(reverse("admin:hq_home")).content.decode()
        self.assertIn(reverse("admin:hq_search"), html)


class AccessTests(TestCase):
    def test_signed_out_is_turned_away(self):
        r = self.client.get(reverse("admin:hq_search"))
        self.assertNotEqual(r.status_code, 200)
