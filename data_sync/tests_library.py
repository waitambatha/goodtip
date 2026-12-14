"""GoodTip's fixture library (data_sync.library) and the org Sports page —
offline: the library is filled from canned ESPN rows, and nothing may touch
the network while an organisation is seeded from it."""
from datetime import timedelta
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from catalog.models import Competition, Season, Series
from data_sync.library import seed_org
from data_sync.prewarm import fixture_cache_put
from data_sync.scrapers import espn
from orgs.models import OrgMember, Organisation
from tipping.models import Match


def _row(i, kickoff, *, done=False):
    return {
        "league_season": kickoff.year, "external_id": f"espn:{i}",
        "home_name": f"Home {i}", "away_name": f"Away {i}",
        "home_external_id": f"espn:h{i}", "away_external_id": f"espn:a{i}",
        "home_logo": "", "away_logo": "",
        "home_score": 2 if done else None, "away_score": 1 if done else None,
        "kickoff_at": kickoff, "venue": "Ground", "venue_city": "City",
        "status": "complete" if done else "scheduled", "clock": "", "period": "",
    }


class LibrarySeedTests(TestCase):
    def setUp(self):
        self.season, _ = Season.objects.get_or_create(year=timezone.localdate().year)
        self.comp, _ = Competition.objects.get_or_create(
            slug="epl", season=self.season,
            defaults={"name": "English Premier League", "sport": Series.objects.get(slug="epl").sport})
        self.comp.series.add(Series.objects.get(slug="epl"))
        now = timezone.now()
        soon, past = now + timedelta(days=10), now - timedelta(days=10)   # two different weeks
        year = self.season.year
        fixture_cache_put("ESPN", "English Premier League", year, espn.round_of(soon, year), [_row(1, soon)])
        fixture_cache_put("ESPN", "English Premier League", year, espn.round_of(past, year), [_row(2, past, done=True)])

    def test_an_organisation_is_built_from_the_library_without_the_network(self):
        org = Organisation.objects.create(name="Tap Co", season=self.season)
        org.competitions.add(self.comp)
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("network used")):
            seed_org(org)
        games = Match.objects.filter(round__org=org)
        self.assertEqual(games.count(), 2)
        played = games.get(external_id="espn:2")
        self.assertEqual(played.result, "home")
        # It reached GoodTip after kick-off, so nobody is defaulted onto it.
        self.assertFalse(played.tips.exists())


class LadderRulesTests(TestCase):
    def test_every_espn_league_has_ladder_rules(self):
        from data_sync.ladder import RULES

        for name in espn.LEAGUES:
            self.assertIn(name.upper(), RULES, name)
        self.assertEqual(RULES["ENGLISH PREMIER LEAGUE"].win, 3)


class OrgSportsPageTests(TestCase):
    def setUp(self):
        self.season, _ = Season.objects.get_or_create(year=2095)
        self.org = Organisation.objects.create(name="Admin Co", season=self.season)
        self.user = User.objects.create_user(email="adm@example.com", password="x", display_name="Ad")
        OrgMember.objects.create(user=self.user, org=self.org, role=OrgMember.ROLE_MANAGER)
        self.org.created_by = self.user if hasattr(self.org, "created_by") else None
        if hasattr(self.org, "created_by"):
            self.org.save(update_fields=["created_by"])
        self.client.force_login(self.user)

    def test_only_its_admin_reaches_it(self):
        other = User.objects.create_user(email="m@example.com", password="x", display_name="M")
        OrgMember.objects.create(user=other, org=self.org)
        self.client.force_login(other)
        r = self.client.get(reverse("orgs:sports", args=[self.org.pk]))
        self.assertEqual(r.status_code, 403)


class LibraryTimeBudgetTests(TestCase):
    """The scheduler's unit kills run_due_syncs at ten minutes; the library ran
    last and was cut off mid-competition every hour (NBA, NBL — 14 Dec 2026)."""

    def test_past_the_deadline_no_competition_is_started(self):
        import time

        from data_sync.library import refresh

        with mock.patch("data_sync.services.get_sync_service") as get:
            out = refresh(only=["NBA", "NBL"], deadline=time.monotonic() - 1)
        self.assertEqual(out, {})
        get.assert_not_called()

    def test_auto_takes_the_least_recently_refreshed_first(self):
        from datetime import timedelta

        from django.core.management import call_command
        from django.utils import timezone

        from data_sync.models import SyncRun

        now = timezone.now()
        for comp, hours in (("NBA", 1), ("NBL", 5)):
            run = SyncRun.objects.create(kind=SyncRun.KIND_LIBRARY, competition=comp, ok=True,
                                         message="full sweep")
            SyncRun.objects.filter(pk=run.pk).update(started_at=now - timedelta(hours=hours))
        seen = []

        def fake_refresh(*, full, only, log=None, deadline=None):
            seen.extend(only)
            return {c: 0 for c in only}

        with mock.patch("data_sync.library.competitions", return_value=["NBA", "NBL"]), \
             mock.patch("data_sync.library.refresh", side_effect=fake_refresh):
            call_command("refresh_library", auto=True, budget=100, stdout=mock.MagicMock())
        self.assertEqual(seen, ["NBL", "NBA"])

    def test_a_skipped_library_is_due_again_next_tick(self):
        from django.utils import timezone

        from data_sync.autosync import claim, release
        from data_sync.models import SyncSchedule

        SyncSchedule.objects.update_or_create(kind="library", defaults={"next_run_at": timezone.now()})
        self.assertTrue(claim("library"))
        release("library")
        self.assertTrue(claim("library"))
