"""The two screens added 20 Sep 2026: the media library and Services."""
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from goodtip.testing import temp_media


class _AdminBase(TestCase):
    def setUp(self):
        from sysadmin.test_control_plane import sign_in_to_admin

        self.boss = get_user_model().objects.create_superuser(
            email="root@goodtip.test", password="x", display_name="Root",
        )
        # /admin/ is behind an emailed one-time code, so force_login alone
        # lands on the verify screen rather than the page under test.
        sign_in_to_admin(self.client, self.boss)


class MediaLibraryTests(_AdminBase):
    """Client, 20 Sep 2026: "all the images and videos, when clicked, it should
    [show] where and where it is being displayed, and have the option of
    changing it." """

    def test_the_gallery_lists_the_pictures_that_ship_with_the_site(self):
        r = self.client.get(reverse("admin:hq_media"))
        self.assertEqual(r.status_code, 200)
        body = r.content.decode()
        self.assertIn("stadium-panorama.jpg", body)

    def test_it_can_be_narrowed_to_one_source_and_one_kind(self):
        r = self.client.get(reverse("admin:hq_media"), {"source": "upload"})
        self.assertEqual(r.status_code, 200)
        # Nothing shipped with the product survives an "uploaded only" filter.
        self.assertNotIn("stadium-panorama.jpg", r.content.decode())

    def test_searching_finds_a_picture_by_name(self):
        r = self.client.get(reverse("admin:hq_media"), {"q": "mcg"})
        self.assertIn("mcg-stadium.jpg", r.content.decode())

    def test_opening_one_says_where_it_is_shown(self):
        r = self.client.get(
            reverse("admin:hq_media_detail"),
            {"source": "site", "key": "img/scenes/mcg-stadium.jpg"},
        )
        self.assertEqual(r.status_code, 200)
        body = r.content.decode()
        self.assertIn("Where it appears", body)
        # It is used by the chat wallpaper list, which is a reference NOBODY
        # would find from the template side — the exact case this screen is for.
        self.assertIn("orgs/services.py", body)

    def test_a_path_that_climbs_out_of_static_is_refused(self):
        """The key comes from a URL. "../../.env" is an ordinary thing for a
        scanner to try, and a viewer that reads any file on disk is a viewer
        that reads the environment file."""
        r = self.client.get(
            reverse("admin:hq_media_detail"),
            {"source": "site", "key": "../../.env"},
        )
        self.assertEqual(r.status_code, 404)

    def test_an_unknown_picture_is_a_404_and_not_a_crash(self):
        r = self.client.get(
            reverse("admin:hq_media_detail"),
            {"source": "site", "key": "img/not-a-real-file.jpg"},
        )
        self.assertEqual(r.status_code, 404)

    def test_a_member_cannot_open_it(self):
        self.client.logout()
        member = get_user_model().objects.create_user(
            email="member@goodtip.test", password="x", display_name="M",
        )
        self.client.force_login(member)
        r = self.client.get(reverse("admin:hq_media"))
        self.assertNotEqual(r.status_code, 200)


# MEDIA_ROOT is redirected although nothing here writes to it: the uploads go
# into a throwaway file under static/, not into media/. The project's guard
# (goodtip.tests.NoTestMayDeleteRealUploadsTests) cannot tell the two apart
# from the outside, and satisfying it costs nothing — whereas exempting this
# class would put a hole in a rule whose whole value is having none.
@override_settings(MEDIA_ROOT=temp_media())
class MediaReplaceTests(_AdminBase):
    """Client, 20 Sep 2026: "yes, add the button with the caveat."

    Every test here works on a throwaway picture written into the static tree
    in setUp and removed afterwards. Nothing touches a file the product
    actually ships — a test that overwrote one would leave the repository
    dirty in exactly the way the caveat warns about.
    """

    def setUp(self):
        super().setUp()
        from sysadmin import media_library as lib

        self.root = lib._static_root()
        self.key = "img/__test_replaceable.png"
        self.path = self.root / self.key
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(b"original-bytes")
        self.addCleanup(lambda: self.path.exists() and self.path.unlink())
        self.url = reverse("admin:hq_media_replace")
        self.detail = reverse("admin:hq_media_detail")

    def _upload(self, name="new.png", data=b"replacement-bytes"):
        from django.core.files.uploadedfile import SimpleUploadedFile

        return SimpleUploadedFile(name, data, content_type="image/png")

    def test_the_detail_screen_offers_the_button_and_states_the_caveat(self):
        body = self.client.get(
            self.detail, {"source": "site", "key": self.key},
        ).content.decode()
        self.assertIn("Replace this picture", body)
        # The specific consequence, not a softened version of it.
        self.assertIn("the next deploy will stop on it", body)

    def test_replacing_it_writes_the_file(self):
        r = self.client.post(self.url, {
            "key": self.key, "understood": "1", "replacement": self._upload(),
        })
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.path.read_bytes(), b"replacement-bytes")

    def test_it_will_not_go_through_without_the_tick(self):
        self.client.post(self.url, {"key": self.key, "replacement": self._upload()})
        self.assertEqual(self.path.read_bytes(), b"original-bytes")

    def test_the_file_type_cannot_change(self):
        """Everything that shows this picture names it with its extension, so
        a .jpg over a .png would replace something nothing is looking at."""
        self.client.post(self.url, {
            "key": self.key, "understood": "1",
            "replacement": self._upload(name="new.jpg"),
        })
        self.assertEqual(self.path.read_bytes(), b"original-bytes")

    def test_an_oversized_file_is_refused(self):
        from sysadmin.media_views import MAX_UPLOAD

        self.client.post(self.url, {
            "key": self.key, "understood": "1",
            "replacement": self._upload(data=b"x" * (MAX_UPLOAD + 1)),
        })
        self.assertEqual(self.path.read_bytes(), b"original-bytes")

    def test_a_path_that_climbs_out_of_static_is_refused(self):
        r = self.client.post(self.url, {
            "key": "../../.env", "understood": "1", "replacement": self._upload(),
        })
        self.assertEqual(r.status_code, 404)

    def test_it_is_post_only(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_the_replacement_is_recorded_in_the_admin_log(self):
        from django.contrib.admin.models import LogEntry

        before = LogEntry.objects.count()
        self.client.post(self.url, {
            "key": self.key, "understood": "1", "replacement": self._upload(),
        })
        self.assertEqual(LogEntry.objects.count(), before + 1)
        self.assertIn("Replaced the shipped picture", LogEntry.objects.latest("id").change_message)

    def test_a_member_cannot_replace_anything(self):
        self.client.logout()
        member = get_user_model().objects.create_user(
            email="m3@goodtip.test", password="x", display_name="M",
        )
        self.client.force_login(member)
        self.client.post(self.url, {
            "key": self.key, "understood": "1", "replacement": self._upload(),
        })
        self.assertEqual(self.path.read_bytes(), b"original-bytes")


class ServicesScreenTests(_AdminBase):
    """Client, 20 Sep 2026: "we also need to add Services ... monitor the email
    services and such ... and the AI, like the Prefect; monitor things like the
    MatchReader, Group Recap, see how they perform." """

    def test_every_service_is_on_the_screen(self):
        r = self.client.get(reverse("admin:hq_services"))
        self.assertEqual(r.status_code, 200)
        body = r.content.decode()
        for label in ("Email", "Fixture and results sync", "Prefect",
                      "MatchReader", "Group recaps", "Traffic"):
            self.assertIn(label, body, label)

    def test_the_board_reads_itself_live(self):
        """Client, 27 Oct 2026: "see how things are working on real time".
        The page re-reads ?format=json every few seconds: one entry per
        service, each with a state, a word for it and its history strip."""
        r = self.client.get(reverse("admin:hq_services") + "?window=24h&format=json")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        keys = [s["key"] for s in data["services"]]
        self.assertIn("backup", keys)
        self.assertEqual(len(keys), 7)
        for svc in data["services"]:
            self.assertIn(svc["status"], ("ok", "warn", "bad", "stalled", "off", "quiet"))
            self.assertTrue(svc["word"])
            self.assertGreaterEqual(len(svc["history"]), 23)   # hourly over a day
        self.assertIn(data["overall"]["level"], ("ok", "warn", "bad"))

    def test_a_service_that_never_ran_says_not_started(self):
        """"Not everything been started" — said in words, not shown as a zero."""
        body = self.client.get(reverse("admin:hq_services")).content.decode()
        self.assertIn("Not started", body)

    def test_the_window_is_shared_by_all_of_them(self):
        """Six panels each with their own period is six numbers that cannot be
        put beside one another."""
        r = self.client.get(reverse("admin:hq_services"), {"window": "24h"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("last 24 hours", r.content.decode().lower())

    def test_it_says_plainly_that_page_views_are_not_measured(self):
        """A monitoring screen earns its figures by being honest about the
        ones it has not got."""
        body = self.client.get(reverse("admin:hq_services")).content.decode()
        self.assertIn("NO PAGE-VIEW TRACKING", body)

    def test_a_sent_email_shows_up_in_the_email_panel(self):
        from sysadmin.models import MailLog

        MailLog.record(
            backend="postmark", subject="Your sign-in code",
            recipients=3, ok=True,
        )
        MailLog.record(
            backend="postmark", subject="Round 9 is graded",
            recipients=40, ok=False, detail="Postmark said no",
        )
        body = self.client.get(reverse("admin:hq_services")).content.decode()
        self.assertIn("43 messages", body)
        self.assertIn("Postmark said no", body)

    def test_a_member_cannot_open_it(self):
        self.client.logout()
        member = get_user_model().objects.create_user(
            email="m2@goodtip.test", password="x", display_name="M",
        )
        self.client.force_login(member)
        self.assertNotEqual(
            self.client.get(reverse("admin:hq_services")).status_code, 200,
        )


class MailLogTests(TestCase):
    def test_recording_never_raises(self):
        """It is called from inside the email backend — that is to say, from
        inside whatever was trying to email somebody."""
        from sysadmin.models import MailLog

        self.assertIsNone(MailLog.record(
            backend="postmark", subject="x", recipients="not a number", ok=True,
        ))

    def test_a_long_provider_error_cannot_fill_the_table(self):
        from sysadmin.models import MailLog

        row = MailLog.record(
            backend="postmark", subject="s", recipients=1, ok=False,
            detail="x" * 5000,
        )
        self.assertEqual(len(row.detail), 300)


class HistoryStripTests(TestCase):
    """The Services history strip is bucketed in the database (8 Dec 2026):
    each run must still land in its own slot, with failures told apart."""

    def test_runs_land_in_their_slot_with_failures_counted(self):
        from datetime import timedelta

        from django.utils import timezone

        from sysadmin.models import MailLog
        from sysadmin.services_views import _history

        since = timezone.now() - timedelta(days=1)
        for hours, ok in ((0.5, True), (0.6, False), (5.2, True), (30, True)):
            log = MailLog.objects.create(subject="x", ok=ok)
            MailLog.objects.filter(pk=log.pk).update(created_at=since + timedelta(hours=hours))
        strip = _history(MailLog.objects.all(), "created_at", since, "ok")
        self.assertEqual((strip[0]["n"], strip[0]["good"], strip[0]["state"]), (2, 1, "warn"))
        self.assertEqual((strip[5]["n"], strip[5]["state"]), (1, "ok"))
        self.assertEqual(strip[1]["state"], "none")
        # Outside the window (after now) clamps to the last slot, as before.
        self.assertEqual(strip[-1]["n"], 1)


class RecapReviewTests(_AdminBase):
    """A corrected result flags a posted recap; until 14 Dec 2026 nothing showed
    the flag or cleared it, so Services read "Needs a look" for good."""

    def setUp(self):
        super().setUp()
        from datetime import timedelta

        from django.utils import timezone

        from catalog.models import Season, Series, Sport
        from orgs.models import Organisation, RoundRecap, WallPost
        from tipping.models import Round

        sport = Sport.objects.create(name="Review Sport", slug="review-sport")
        series = Series.objects.create(sport=sport, name="Review Comp", slug="review-comp")
        org = Organisation.objects.create(name="Review Club", season=Season.objects.create(year=2096, label="2096"))
        rnd = Round.objects.create(org=org, round_number=3, series=series,
                                   lockout_at=timezone.now() - timedelta(days=1))
        self.post = WallPost.objects.create(org=org, kind=WallPost.KIND_RECAP, body="REVIEW-RECAP-BODY")
        self.recap = RoundRecap.objects.create(org=org, round=rnd, post=self.post, needs_review=True)
        self.url = reverse("admin:hq_recap_reviews")

    def test_services_links_to_the_flagged_recaps(self):
        body = self.client.get(reverse("admin:hq_services")).content.decode()
        self.assertIn("Review the flagged recaps", body)
        self.assertIn(self.url, body)

    def test_the_review_page_shows_the_recap(self):
        self.assertContains(self.client.get(self.url), "REVIEW-RECAP-BODY")

    def test_the_review_page_shows_the_scores_as_they_stand(self):
        from tipping.models import Match, Team

        rnd = self.recap.round
        Match.objects.create(
            round=rnd, kickoff_at=rnd.lockout_at,
            home_team=Team.objects.create(name="Home Side", slug="home-side", series=rnd.series),
            away_team=Team.objects.create(name="Away Side", slug="away-side", series=rnd.series),
            home_score=81, away_score=77,
        )
        body = self.client.get(self.url).content.decode()
        self.assertIn("Scores now", body)
        self.assertIn("81&ndash;77", body)

    def test_keep_clears_the_flag_and_leaves_the_post(self):
        self.client.post(self.url, {"action": "keep", "recap": self.recap.pk})
        self.recap.refresh_from_db(); self.post.refresh_from_db()
        self.assertFalse(self.recap.needs_review)
        self.assertFalse(self.post.is_hidden)

    def test_hide_takes_it_off_the_wall(self):
        self.client.post(self.url, {"action": "hide", "recap": self.recap.pk})
        self.recap.refresh_from_db(); self.post.refresh_from_db()
        self.assertFalse(self.recap.needs_review)
        self.assertTrue(self.post.is_hidden)

    def test_keep_all(self):
        self.client.post(self.url, {"action": "keep_all"})
        self.recap.refresh_from_db()
        self.assertFalse(self.recap.needs_review)


class PrefectQuietTests(_AdminBase):
    def test_prefect_with_no_flags_is_quiet_not_not_started(self):
        import json

        r = self.client.get(reverse("admin:hq_services") + "?format=json")
        prefect = next(s for s in json.loads(r.content)["services"] if s["key"] == "prefect")
        self.assertEqual(prefect["status"], "quiet")
