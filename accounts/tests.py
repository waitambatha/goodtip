import re
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import LoginCode
from .validators import PasswordComplexityValidator

User = get_user_model()


class PasswordComplexityValidatorTests(TestCase):
    def setUp(self):
        self.validator = PasswordComplexityValidator()

    def test_accepts_complex_password(self):
        self.validator.validate("Str0ng!pass")

    def test_rejects_missing_uppercase(self):
        with self.assertRaisesMessage(ValidationError, "one uppercase letter"):
            self.validator.validate("str0ng!pass")

    def test_rejects_missing_lowercase(self):
        with self.assertRaisesMessage(ValidationError, "one lowercase letter"):
            self.validator.validate("STR0NG!PASS")

    def test_rejects_missing_number(self):
        with self.assertRaisesMessage(ValidationError, "one number"):
            self.validator.validate("Strong!pass")

    def test_rejects_missing_symbol(self):
        with self.assertRaisesMessage(ValidationError, "one symbol"):
            self.validator.validate("Str0ngpass")

    def test_reports_all_missing_classes_at_once(self):
        try:
            self.validator.validate("password")
        except ValidationError as e:
            msg = str(e)
            self.assertIn("one uppercase letter", msg)
            self.assertIn("one number", msg)
            self.assertIn("one symbol", msg)
        else:
            self.fail("Expected ValidationError")


class SignupPasswordEnforcementTests(TestCase):
    def signup(self, password):
        return self.client.post(reverse("accounts:signup"), {
            "display_name": "Test Tipper",
            "email": "tipper@example.com",
            "password1": password,
            "password2": password,
        })

    def test_weak_password_rejected(self):
        for weak in ["password1", "alllowercase!1", "SHOUTING!1", "NoSymbols123", "Sh0r!t"]:
            resp = self.signup(weak)
            self.assertEqual(resp.status_code, 200, weak)
            self.assertTrue(resp.context["form"].errors.get("password1"), weak)
            self.assertFalse(User.objects.filter(email="tipper@example.com").exists(), weak)

    def test_mismatched_passwords_rejected(self):
        resp = self.client.post(reverse("accounts:signup"), {
            "display_name": "Test Tipper",
            "email": "tipper@example.com",
            "password1": "Str0ng!pass",
            "password2": "Different!1",
        })
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.context["form"].errors.get("password2"))

    def test_complex_password_creates_account_pending_verification(self):
        """Signup creates the account but does NOT sign anyone in — the address
        has to prove itself with an emailed code first."""
        resp = self.signup("Str0ng!pass")
        self.assertRedirects(resp, reverse("accounts:verify"))
        user = User.objects.get(email="tipper@example.com")
        self.assertTrue(user.check_password("Str0ng!pass"))
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertTrue(
            LoginCode.objects.filter(
                user=user, purpose=LoginCode.PURPOSE_SIGNUP
            ).exists()
        )


class LoginCodeModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="coded@example.com", password="Str0ng!pass", display_name="Coded"
        )

    def test_issue_stores_a_hash_not_the_code(self):
        row, code = LoginCode.issue(self.user)
        self.assertEqual(len(code), 6)
        self.assertTrue(code.isdigit())
        self.assertNotIn(code, row.code_hash)

    def test_correct_code_verifies_once_only(self):
        row, code = LoginCode.issue(self.user)
        self.assertTrue(row.verify(code))
        self.assertIsNotNone(row.consumed_at)
        # Replay must fail — a consumed code is no longer usable.
        self.assertFalse(row.verify(code))

    def test_attempts_are_capped(self):
        row, code = LoginCode.issue(self.user)
        for _ in range(LoginCode.MAX_ATTEMPTS):
            row.verify("000000")
        self.assertFalse(row.is_usable)
        # Even the right code is refused once the cap is hit.
        self.assertFalse(row.verify(code))

    def test_expired_code_is_refused(self):
        row, code = LoginCode.issue(self.user)
        row.expires_at = timezone.now() - timedelta(seconds=1)
        row.save(update_fields=["expires_at"])
        self.assertFalse(row.is_usable)
        self.assertFalse(row.verify(code))

    def test_issuing_again_burns_the_previous_code(self):
        first, first_code = LoginCode.issue(self.user)
        LoginCode.issue(self.user)
        first.refresh_from_db()
        self.assertFalse(first.is_usable)
        self.assertFalse(first.verify(first_code))


class TwoFactorLoginTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="member@example.com", password="Str0ng!pass", display_name="Member"
        )

    def _password_step(self):
        return self.client.post(reverse("accounts:login"), {
            "email": "member@example.com", "password": "Str0ng!pass",
        })

    def test_password_alone_does_not_sign_in(self):
        resp = self._password_step()
        self.assertRedirects(resp, reverse("accounts:verify"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_correct_code_completes_sign_in(self):
        self._password_step()
        # Re-issue so we know the plaintext; the view reads the newest row.
        _, plain = LoginCode.issue(self.user)
        resp = self.client.post(reverse("accounts:verify"), {"code": plain})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)

    def test_code_may_be_pasted_with_a_space(self):
        self._password_step()
        _, plain = LoginCode.issue(self.user)
        spaced = f"{plain[:3]} {plain[3:]}"
        self.client.post(reverse("accounts:verify"), {"code": spaced})
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)

    def test_wrong_code_leaves_you_signed_out(self):
        self._password_step()
        LoginCode.issue(self.user)
        resp = self.client.post(reverse("accounts:verify"), {"code": "000000"})
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_verify_page_needs_a_pending_sign_in(self):
        """Straight to /verify/ with no password step behind it goes nowhere."""
        resp = self.client.get(reverse("accounts:verify"))
        self.assertRedirects(resp, reverse("accounts:login"))

    def test_disabled_two_factor_signs_in_directly(self):
        self.user.two_factor_enabled = False
        self.user.save(update_fields=["two_factor_enabled"])
        resp = self._password_step()
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)
        self.assertFalse(LoginCode.objects.filter(user=self.user).exists())

    def test_settings_toggle_turns_it_off(self):
        self.client.force_login(self.user)
        self.client.post(reverse("profile"), {"two_factor": "1"})
        self.user.refresh_from_db()
        self.assertFalse(self.user.two_factor_enabled)

    def test_settings_toggle_turns_it_back_on(self):
        self.user.two_factor_enabled = False
        self.user.save(update_fields=["two_factor_enabled"])
        self.client.force_login(self.user)
        self.client.post(
            reverse("profile"), {"two_factor": "1", "two_factor_enabled": "on"}
        )
        self.user.refresh_from_db()
        self.assertTrue(self.user.two_factor_enabled)


class PasswordResetUnknownEmailTests(TestCase):
    def setUp(self):
        User.objects.create_user(
            email="known@example.com", password="Str0ng!pass", display_name="Known"
        )

    def test_unknown_email_is_told_so(self):
        resp = self.client.post(reverse("password_reset"), {"email": "nope@example.com"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("email", resp.context["form"].errors)
        self.assertEqual(len(mail.outbox), 0)

    def test_known_email_still_sends(self):
        resp = self.client.post(reverse("password_reset"), {"email": "known@example.com"})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)


class DashboardRoundNavTests(TestCase):
    """The round navigator and its htmx swap.

    Both halves matter and both are easy to break silently: the navigator is
    what replaced a flat cross-round list nobody could orient in, and the swap
    is what stops changing round reloading the whole page.
    """

    def setUp(self):
        from catalog.models import Competition, Season, Series, Sport
        from orgs.models import OrgMember, Organisation
        from tipping.models import Match, Round, Team

        User = get_user_model()
        self.user = User.objects.create_user(
            email="nav@example.com", password="x", display_name="Nav"
        )
        sport = Sport.objects.create(name="Nav Footy", slug="nav-footy")
        self.series = Series.objects.create(sport=sport, name="Nav Series", slug="nav-series")
        season = Season.objects.create(year=2099, label="2099")
        self.comp = Competition.objects.create(
            sport=sport, season=season, name="Nav Comp", slug="nav-comp",
        )
        self.comp.series.add(self.series)
        self.org = Organisation.objects.create(name="Nav League", season=season)
        self.org.competitions.add(self.comp)
        OrgMember.objects.create(user=self.user, org=self.org)

        home = Team.objects.create(name="Reds", slug="nav-reds", series=self.series)
        away = Team.objects.create(name="Blues", slug="nav-blues", series=self.series)
        now = timezone.now()
        # One played round, then THREE still to come. Three matters: the
        # tipping window is two rounds per series, so a fourth is needed for
        # anything to be legitimately shut — with only two ahead, everything is
        # open and the window test would pass for the wrong reason.
        for n, offset in ((1, -14), (2, 3), (3, 10), (4, 17)):
            rnd = Round.objects.create(
                org=self.org, round_number=n, series=self.series, competition=self.comp,
                lockout_at=now + timedelta(days=offset),
            )
            Match.objects.create(
                round=rnd, home_team=home, away_team=away,
                kickoff_at=now + timedelta(days=offset),
                status="complete" if offset < 0 else "scheduled",
            )
        self.client.force_login(self.user)

    def test_the_navigator_lists_every_round(self):
        body = self.client.get(f"/dashboard/?org={self.org.id}").content.decode()
        self.assertIn("data-rrail", body)
        for n in (1, 2, 3, 4):
            self.assertIn(f"&amp;round={n}", body)

    def test_an_htmx_request_returns_only_the_slate(self):
        """The swap must not carry the nav, the news column or a <head>.

        Sending the whole document to replace one panel would work by accident
        and cost several times the bytes, so this pins the contract.
        """
        r = self.client.get(
            f"/dashboard/?slate=1&org={self.org.id}&round=1", HTTP_HX_REQUEST="true",
        )
        body = r.content.decode()
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("<!DOCTYPE", body)
        self.assertNotIn("<nav", body)
        self.assertTrue(body.lstrip().startswith('<div id="slipPanel">'))

    def test_the_same_url_without_htmx_returns_the_whole_page(self):
        """A shared or bookmarked round URL has to be a real page.

        hx-push-url puts these in the address bar, so they get copied and
        pasted — landing on a bare fragment would be a broken link.
        """
        body = self.client.get(
            f"/dashboard/?slate=1&org={self.org.id}&round=1"
        ).content.decode()
        self.assertIn("<!DOCTYPE", body)

    def test_the_slate_carries_the_requested_round(self):
        r = self.client.get(
            f"/dashboard/?slate=1&org={self.org.id}&round=3", HTTP_HX_REQUEST="true",
        )
        # The lit pill on the round rail is round 3.
        self.assertIn('title="Round 3"', r.content.decode())
        self.assertRegex(r.content.decode(), r'rrail-pill on"[^>]*round=3')

    def test_a_round_outside_the_window_is_shown_but_shut(self):
        """The two-round rule, visible rather than merely enforced on submit.

        Rounds 2 and 3 are the window, so round 4 is the first that must render
        shut — present, so you can see what is coming, but not offering
        controls that submit_tip would refuse.
        """
        r = self.client.get(
            f"/dashboard/?slate=1&org={self.org.id}&round=4", HTTP_HX_REQUEST="true",
        )
        body = r.content.decode()
        self.assertIn("fxc-state is-shut", body)
        self.assertNotIn("fxc-state is-open", body)

    def test_an_unknown_round_falls_back_rather_than_erroring(self):
        """A stale bookmark should land somewhere useful, not on a 404."""
        r = self.client.get(f"/dashboard/?org={self.org.id}&round=99")
        self.assertEqual(r.status_code, 200)
        # The round rail (28 Oct 2026) replaced the dropdown.
        self.assertIn("data-rrail", r.content.decode())


class DashboardThisWeekTests(TestCase):
    """"This week" must not drag in another code's round of the same number.

    A Round row is per (org, series), so one round NUMBER can name several
    rounds at once. In a league tipping two codes at different points in their
    seasons, landing on a number showed the live round with the other code's
    long-finished round of that number stacked underneath it — greyed out,
    unclickable, months old. The reported symptom was "AFL for the next round
    showed correctly, but underneath it also displayed NRL Round 3 tips from
    March".
    """

    def setUp(self):
        from catalog.models import Competition, Season, Series, Sport
        from orgs.models import OrgMember, Organisation
        from tipping.models import Match, Round, Team

        User = get_user_model()
        self.user = User.objects.create_user(
            email="week@example.com", password="x", display_name="Week"
        )
        season = Season.objects.create(year=2098, label="2098")
        self.org = Organisation.objects.create(name="Two Code League", season=season)
        OrgMember.objects.create(user=self.user, org=self.org)

        now = timezone.now()
        self.series = {}
        # Two codes whose seasons are nowhere near each other. "Early" is at
        # round 3 with round 3 still to come; "Late" has already played its
        # round 3 and is up to round 20 — so the number 3 exists in both, and
        # only one of them is live.
        for slug, played, upcoming in (("early", [1, 2], [3, 4]),
                                       ("late", [1, 2, 3, 18, 19], [20, 21])):
            sport = Sport.objects.create(name=f"Sport {slug}", slug=f"sport-{slug}")
            series = Series.objects.create(sport=sport, name=slug.title(), slug=slug)
            comp = Competition.objects.create(
                sport=sport, season=season, name=slug.title(), slug=slug,
            )
            comp.series.add(series)
            self.org.competitions.add(comp)
            self.series[slug] = series
            home = Team.objects.create(name=f"{slug} H", slug=f"{slug}-h", series=series)
            away = Team.objects.create(name=f"{slug} A", slug=f"{slug}-a", series=series)
            for n in played:
                rnd = Round.objects.create(
                    org=self.org, round_number=n, series=series, competition=comp,
                    lockout_at=now - timedelta(days=60), status="complete",
                )
                Match.objects.create(
                    round=rnd, home_team=home, away_team=away,
                    kickoff_at=now - timedelta(days=60), status="complete",
                )
            for i, n in enumerate(upcoming):
                rnd = Round.objects.create(
                    org=self.org, round_number=n, series=series, competition=comp,
                    lockout_at=now + timedelta(days=3 + i * 7),
                )
                Match.objects.create(
                    round=rnd, home_team=home, away_team=away,
                    kickoff_at=now + timedelta(days=3 + i * 7), status="scheduled",
                )
        self.client.force_login(self.user)

    def _round_headings(self, body):
        """(round number, competition) for every fixture card on the slate.

        Read off the cards since 28 Oct 2026: the slate is grouped by DAY now
        (client: "I should see all and not like weeks"), and each card names
        its own competition and round."""
        import re

        return [(n, s) for s, n in re.findall(
            r'<span class="fxc-code"[^>]*><span class="fxc-code-logo".*?</span>([^<]+)</span>.*?'
            r'<span class="fxc-rnd">Round (\d+)</span>', body, re.S)]

    def _coming_up(self, body):
        """The part of the feed before its results begin."""
        cut = body.find("fx-divider")
        return body if cut < 0 else body[:cut]

    def test_this_week_shows_the_open_round_of_each_competition(self):
        body = self._coming_up(self.client.get(f"/dashboard/?org={self.org.id}").content.decode())
        shown = {(n, s.strip()) for n, s in self._round_headings(body)}
        # Each competition's open round is coming up — and, since the feed
        # shows ALL that is coming (28 Oct 2026), so may later ones.
        self.assertLessEqual({("3", "Early"), ("20", "Late")}, shown)

    def test_this_week_does_not_show_a_finished_round_of_the_same_number(self):
        """The bug itself: Late's round 3 was played — it is a result now,
        and never sits among what is coming up."""
        body = self._coming_up(self.client.get(f"/dashboard/?org={self.org.id}").content.decode())
        self.assertNotIn(("3", "Late"), self._round_headings(body))

    def test_each_round_is_one_contiguous_block(self):
        """{% regroup %} only collects consecutive items, so a round split
        across the sort order renders its heading again and again."""
        body = self.client.get(f"/dashboard/?org={self.org.id}").content.decode()
        headings = self._round_headings(body)
        self.assertEqual(len(headings), len(set(headings)))

    def test_a_numbered_round_belongs_to_one_code(self):
        """THIS TEST USED TO ASSERT THE OPPOSITE, and the client overruled it.

        It read: "explicitly navigating to round 3 is a history question, and
        both codes genuinely have one — that is not the bug", and it showed
        Early's live round 3 with Late's long-played round 3 underneath. That
        reasoning is defensible right up until somebody uses the screen. On
        1 Sept 2026 Ian reported it from the other end: "when I was looking at
        Round 4 womens to tip this weekend, the mens from round 4 back in April
        was still below it?"

        Nobody asks for every code's round 3 at once. So a numbered round is
        scoped to one code, and the code travels in the URL with the number.
        Nothing is hidden — see the test below, which asks for the other one.
        """
        body = self.client.get(
            f"/dashboard/?org={self.org.id}&round=early-3"
        ).content.decode()
        shown = {s.strip() for _n, s in self._round_headings(body)}
        self.assertEqual(shown, {"Early"})

    def test_the_other_codes_round_of_that_number_is_still_reachable(self):
        """Separated, not removed: "how did Late's round 3 go" is a real
        question and still has an answer."""
        body = self.client.get(
            f"/dashboard/?org={self.org.id}&round=late-3"
        ).content.decode()
        shown = {(n, s.strip()) for n, s in self._round_headings(body)}
        self.assertEqual(shown, {("3", "Late")})

    def test_a_bare_number_lands_on_the_code_whose_round_is_live(self):
        """Every link shared before the code travelled in the URL. It resolves
        to one code rather than to all of them."""
        body = self.client.get(
            f"/dashboard/?org={self.org.id}&round=3"
        ).content.decode()
        shown = {s.strip() for _n, s in self._round_headings(body)}
        self.assertEqual(shown, {"Early"})

    def test_the_rail_offers_this_week_as_its_own_destination(self):
        # The round rail is offered once ONE competition is picked (28 Oct 2026).
        body = self.client.get(f"/dashboard/?org={self.org.id}&series=early").content.decode()
        self.assertIn('rrail-pill is-week on', body)

    def test_leaving_this_week_offers_a_way_back_without_a_round(self):
        """The return link must drop ?round= entirely — pointing it at a
        number would land back on the mixed-code screen it exists to escape."""
        body = self.client.get(
            f"/dashboard/?org={self.org.id}&series=early&round=1"
        ).content.decode()
        # The "This week" pill is the way back, and carries no round.
        self.assertIn("rrail-pill is-week", body)
        self.assertNotIn("rrail-pill is-week on", body)
        self.assertIn(f'href="/dashboard/?org={self.org.id}&amp;series=early"', body)


class OnboardingWalkthroughTests(TestCase):
    """The first-visit walkthrough: shown once, put away for good."""

    def setUp(self):
        from catalog.models import Season
        from orgs.models import OrgMember, Organisation

        self.season = Season.objects.create(year=2098, label="2098")
        self.org = Organisation.objects.create(name="Coach Co", season=self.season)
        self.user = User.objects.create_user(
            email="new@example.com", password="x", display_name="Newbie",
        )
        OrgMember.objects.create(user=self.user, org=self.org)
        self.client.force_login(self.user)

    def test_it_shows_on_a_first_visit(self):
        resp = self.client.get(reverse("dashboard"))
        self.assertContains(resp, 'id="coach"')

    def test_it_does_not_show_once_it_has_been_put_away(self):
        self.client.post(reverse("accounts:onboarding_seen"))
        resp = self.client.get(reverse("dashboard"))
        self.assertNotContains(resp, 'id="coach"')

    def test_putting_it_away_is_stamped_on_the_user(self):
        self.client.post(reverse("accounts:onboarding_seen"))
        self.user.refresh_from_db()
        self.assertIsNotNone(self.user.onboarding_seen_at)

    def test_the_stamp_is_not_moved_by_a_second_call(self):
        self.client.post(reverse("accounts:onboarding_seen"))
        self.user.refresh_from_db()
        first = self.user.onboarding_seen_at
        self.client.post(reverse("accounts:onboarding_seen"))
        self.user.refresh_from_db()
        self.assertEqual(self.user.onboarding_seen_at, first)

    def test_rendering_alone_does_not_count_as_seeing_it(self):
        """A page opened and abandoned, or one whose script never ran, must
        not burn the single chance to explain the app."""
        self.client.get(reverse("dashboard"))
        self.user.refresh_from_db()
        self.assertIsNone(self.user.onboarding_seen_at)

    def test_somebody_in_no_organisation_gets_the_starting_walkthrough(self):
        """The moment a new member is most lost is the empty dashboard telling
        them to create an organisation or find one. It used to be the one
        moment nothing explained itself."""
        from orgs.models import OrgMember

        OrgMember.objects.filter(user=self.user).delete()
        resp = self.client.get(reverse("dashboard"))
        self.assertContains(resp, 'data-key="dashboard-start"')

    def test_it_needs_a_post(self):
        self.assertEqual(
            self.client.get(reverse("accounts:onboarding_seen")).status_code, 405,
        )

    def test_the_dashboard_carries_the_dashboard_tour(self):
        resp = self.client.get(reverse("dashboard"))
        self.assertContains(resp, 'data-key="dashboard"')

    def test_finishing_one_page_does_not_put_away_another(self):
        """The whole point of per-page: each screen introduces itself once, and
        the others are still owed."""
        self.client.post(reverse("accounts:onboarding_seen"), {"key": "dashboard"})
        self.assertNotContains(self.client.get(reverse("dashboard")), 'id="coach"')
        self.assertContains(self.client.get(reverse("profile")), 'data-key="profile"')

    def test_a_page_stays_put_away(self):
        self.client.post(reverse("accounts:onboarding_seen"), {"key": "profile"})
        self.assertNotContains(self.client.get(reverse("profile")), 'id="coach"')

    def test_the_starting_walkthrough_does_not_burn_the_dashboard_one(self):
        """Somebody who is shown the empty dashboard, puts it away, and then
        joins an organisation has never seen the real dashboard tour."""
        from orgs.models import OrgMember

        OrgMember.objects.filter(user=self.user).delete()
        self.client.post(
            reverse("accounts:onboarding_seen"), {"key": "dashboard-start"},
        )
        OrgMember.objects.create(user=self.user, org=self.org)
        self.assertContains(self.client.get(reverse("dashboard")), 'data-key="dashboard"')

    def test_an_unknown_key_is_not_written_to_the_user(self):
        """The endpoint is public, so a key it does not recognise must not be
        able to grow the column without limit."""
        self.client.post(reverse("accounts:onboarding_seen"), {"key": "../../nonsense"})
        self.user.refresh_from_db()
        self.assertEqual(self.user.onboarding_pages_seen, [])

    def test_a_member_who_saw_the_old_single_walkthrough_is_not_shown_it_again(self):
        """Existing members on the day this ships have already had the
        dashboard's four bubbles."""
        self.user.onboarding_seen_at = timezone.now()
        self.user.save(update_fields=["onboarding_seen_at"])
        self.assertNotContains(self.client.get(reverse("dashboard")), 'id="coach"')

    def test_but_their_other_pages_are_still_new_to_them(self):
        self.user.onboarding_seen_at = timezone.now()
        self.user.save(update_fields=["onboarding_seen_at"])
        self.assertContains(self.client.get(reverse("profile")), 'data-key="profile"')

    def test_a_page_with_no_tour_registered_carries_none(self):
        self.assertNotContains(self.client.get(reverse("orgs:search")), 'data-key="dashboard"')

    def test_signed_out_pages_carry_no_walkthrough(self):
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("landing")), 'id="coach"')
class VerifyPageTests(TestCase):
    """The code page. Two things the client asked about, and one bug beside them.

    The ask: entering the last digit should sign you in — no Enter, no
    Verify button. The bug found while doing it: the page told every member to
    expect a *sixteen*-digit code, because it printed the form field's
    max_length. That field is deliberately loose so a pasted "123 456" survives
    validation; it was never the length of anything.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            email="member@example.com", password="Str0ng-Pass-9x", display_name="Mem",
        )
        self.user.two_factor_enabled = True
        self.user.save(update_fields=["two_factor_enabled"])
        self.client.post(reverse("accounts:login"), {
            "email": "member@example.com", "password": "Str0ng-Pass-9x",
        })

    def test_the_page_names_the_real_code_length(self):
        html = self.client.get(reverse("accounts:verify")).content.decode()
        self.assertIn(f"We've sent a {LoginCode.CODE_LENGTH}-digit code", html)
        self.assertNotIn("16-digit code", html)

    def test_the_field_tells_the_page_when_to_submit_itself(self):
        html = self.client.get(reverse("accounts:verify")).content.decode()
        self.assertIn(f'data-otp-length="{LoginCode.CODE_LENGTH}"', html)
        self.assertIn("gt-otp.js", html)

    def test_the_generated_code_is_that_many_digits(self):
        _, code = LoginCode.issue(self.user)
        self.assertEqual(len(code), LoginCode.CODE_LENGTH)
        self.assertTrue(code.isdigit())

    def test_a_pasted_code_with_spaces_is_still_accepted(self):
        """Why max_length stays loose — the auto-submit strips these client
        side, but the server cannot rely on that having happened."""
        from .forms import VerifyCodeForm

        form = VerifyCodeForm({"code": " 123 456 "})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["code"], "123456")

    def test_a_code_of_the_wrong_length_is_refused(self):
        from .forms import VerifyCodeForm

        form = VerifyCodeForm({"code": "12345"})
        self.assertFalse(form.is_valid())
        self.assertIn(f"{LoginCode.CODE_LENGTH}-digit", str(form.errors))


class CompetitionColourTests(TestCase):
    """Four competitions must not arrive as four identical grey rows.

    ASKED FOR BY THE CLIENT. On a league tipping two codes the slate
    interleaves them by kickoff, so AFL and AFLW come down one list
    alternating — one letter apart in the heading, and that letter decides
    which ladder the round counts toward.

    The colours themselves are CSS. What is testable, and what actually breaks,
    is whether the markup still carries the hooks they hang off: a template
    that stops emitting data-code renders every competition grey and nothing
    fails.
    """

    def setUp(self):
        from catalog.models import Competition, Season, Series, Sport
        from orgs.models import OrgMember, Organisation
        from tipping.models import Match, Round, Team

        User = get_user_model()
        self.user = User.objects.create_user(
            email="colour@example.com", password="x", display_name="Colour",
        )
        # THE REAL CODES, fetched rather than created. Series.name is unique
        # site-wide and the migrations seed AFL/AFLW/NRL/NRLW, so a test that
        # makes its own "AFL" collides — and a test that invents "Colour
        # Series" would prove the template emits SOME slug while saying nothing
        # about the four this feature is about.
        afl = Series.objects.get(slug="afl")
        aflw = Series.objects.get(slug="aflw")
        sport = afl.sport
        season = Season.objects.create(year=2099, label="2099")
        self.comp = Competition.objects.create(
            sport=sport, season=season, name="Colour Comp", slug="colour-comp",
        )
        self.org = Organisation.objects.create(name="Colour League", season=season)
        self.org.competitions.add(self.comp)
        OrgMember.objects.create(user=self.user, org=self.org)

        now = timezone.now()
        # The men's and the women's code of the same sport, which is the pair
        # the client actually confuses on screen.
        for series in (afl, aflw):
            slug, name = series.slug, series.name
            self.comp.series.add(series)
            rnd = Round.objects.create(
                org=self.org, round_number=2, series=series, competition=self.comp,
                lockout_at=now + timedelta(days=3),
            )
            Match.objects.create(
                round=rnd,
                home_team=Team.objects.create(name=f"{name} Reds", slug=f"{slug}-r", series=series),
                away_team=Team.objects.create(name=f"{name} Blues", slug=f"{slug}-b", series=series),
                kickoff_at=now + timedelta(days=3),
            )
        self.client.force_login(self.user)

    def _body(self):
        return self.client.get(f"/dashboard/?org={self.org.id}").content.decode()

    def test_the_filter_chips_name_their_code_and_category(self):
        body = self._body()
        self.assertIn('data-code="afl" data-cat="mens"', body)
        self.assertIn('data-code="aflw" data-cat="womens"', body)

    def test_the_round_heading_and_the_cards_carry_it_too(self):
        """Not just the filter. The colour has to reach the fixtures — the
        filter is where you choose a code, the slate is where you confuse
        two."""
        body = self._body()
        # Grouped by day since 28 Oct 2026, so the colour rides on each card.
        self.assertIn('class="fxc-code" style="--code:', body)
        # One card per code, each labelled with its own competition.
        self.assertIn(">AFLW</span>", body)

    def test_the_stylesheet_gives_each_code_its_own_shade(self):
        """The women's competitions are not one colour between them, and
        neither are the men's — the client asked for a shade EACH.

        Read out of the stylesheet because that is where the decision lives.
        The alternative is four screenshots and a person to look at them.
        """
        from pathlib import Path

        from django.conf import settings

        css = Path(settings.BASE_DIR, "static/css/goodtip.css").read_text()
        shades = {}
        for code in ("afl", "aflw", "nrl", "nrlw"):
            match = re.search(
                r'\[data-code="%s"\][^{]*\{([^}]*)\}' % code, css,
            )
            self.assertIsNotNone(match, f"{code} has no colour rule")
            ink = re.search(r"--code-ink:\s*([^;]+);", match.group(1))
            self.assertIsNotNone(ink, f"{code} has no --code-ink")
            shades[code] = ink.group(1).strip()
        self.assertEqual(
            len(set(shades.values())), 4,
            f"each code needs its own shade, got {shades}",
        )


class PastRoundResultsTests(TestCase):
    """A round already played, read by somebody who did not tip it.

    ASKED FOR AS: "the previous games — I should be able to see the results
    even if I did not tip, the scores, and who won." The score line was already
    on the card; what it did not say is which club the numbers belong to, which
    on a card with two clubs either side of a versus is most of the question.
    """

    def setUp(self):
        from catalog.models import Competition, Season, Series, Sport
        from orgs.models import OrgMember, Organisation
        from tipping.models import Match, Round, Team

        User = get_user_model()
        self.user = User.objects.create_user(
            email="past@example.com", password="x", display_name="Past",
        )
        self.series = Series.objects.get(slug="nrl")
        sport = self.series.sport
        season = Season.objects.create(year=2099, label="2099")
        comp = Competition.objects.create(
            sport=sport, season=season, name="Past Comp", slug="past-comp",
        )
        comp.series.add(self.series)
        self.org = Organisation.objects.create(name="Past League", season=season)
        self.org.competitions.add(comp)
        OrgMember.objects.create(user=self.user, org=self.org)

        now = timezone.now()
        self.played = Round.objects.create(
            org=self.org, round_number=1, series=self.series, competition=comp,
            lockout_at=now - timedelta(days=14), status="complete",
        )
        # A round still to come, so the played one is genuinely in the past
        # rather than being the only thing the dashboard could show.
        Round.objects.create(
            org=self.org, round_number=2, series=self.series, competition=comp,
            lockout_at=now + timedelta(days=3),
        )
        self.home = Team.objects.create(name="Storm", slug="past-storm", series=self.series)
        self.away = Team.objects.create(name="Eels", slug="past-eels", series=self.series)
        self.match = Match.objects.create(
            round=self.played, home_team=self.home, away_team=self.away,
            kickoff_at=now - timedelta(days=14),
            status="complete", result="home", home_score=24, away_score=12,
        )
        self.client.force_login(self.user)

    def _past_round(self):
        return self.client.get(
            f"/dashboard/?slate=1&org={self.org.id}&round=1", HTTP_HX_REQUEST="true",
        ).content.decode()

    def test_the_scores_are_there_without_a_tip_on_the_game(self):
        body = self._past_round()
        self.assertIn("fxc-outcome", body)
        self.assertIn("24", body)
        self.assertIn("12", body)

    def test_the_score_sits_inside_the_side_it_belongs_to(self):
        """Asked for: "that info should be inside that tip button, not
        outside." As a sibling underneath it read as a caption about the card,
        which on a card holding two clubs is the one thing it must not be."""
        body = self._past_round()
        side = body[body.index('class="fxc-side fxc-side-home'):]
        side = side[:side.index("fxc-side-away")]
        team_open = side.index('class="fxc-team')
        team_close = side.index("</div>", team_open)
        self.assertIn("fxc-outcome", side[team_open:team_close])
        self.assertIn("has-outcome", side[team_open:team_open + 120])

    def test_the_winner_is_named_as_the_winner(self):
        """"Who won" is not the same question as "what were the scores" — a
        reader who does not follow the code cannot answer the first from the
        second."""
        body = self._past_round()
        self.assertIn("fxc-outcome is-won", body)
        self.assertIn("fxc-outcome is-lost", body)
        self.assertIn(">Won</i>", body)

    def test_a_game_you_left_alone_says_so_in_words(self):
        """"No tip" was read as a fact about the fixture. On a past round what
        it has to say is what YOU did, which is nothing."""
        self.assertIn("Not tipped", self._past_round())

    def test_a_drawn_game_is_neither_won_nor_lost(self):
        self.match.result = "draw"
        self.match.away_score = 24
        self.match.save(update_fields=["result", "away_score"])
        body = self._past_round()
        self.assertIn("fxc-outcome is-drew", body)
        self.assertNotIn("fxc-outcome is-won", body)


class DockedConfirmTests(TestCase):
    """Confirm has to be reachable from wherever you are in the slate.

    ASKED FOR AS: "after I scroll down and I have been making tips, I have to
    scroll up again to confirm."

    Whether it is on screen is a scroll position and belongs to the browser.
    What belongs here is that it is RENDERED, that it lives outside the panel
    htmx replaces, and that it presses the real button rather than being a
    second way to submit a slate.
    """

    def setUp(self):
        from catalog.models import Competition, Season, Series, Sport
        from orgs.models import OrgMember, Organisation
        from tipping.models import Match, Round, Team

        User = get_user_model()
        self.user = User.objects.create_user(
            email="dock@example.com", password="x", display_name="Dock",
        )
        series = Series.objects.get(slug="afl")
        sport = series.sport
        season = Season.objects.create(year=2099, label="2099")
        comp = Competition.objects.create(
            sport=sport, season=season, name="Dock Comp", slug="dock-comp",
        )
        comp.series.add(series)
        self.org = Organisation.objects.create(name="Dock League", season=season)
        self.org.competitions.add(comp)
        OrgMember.objects.create(user=self.user, org=self.org)

        now = timezone.now()
        rnd = Round.objects.create(
            org=self.org, round_number=1, series=series, competition=comp,
            lockout_at=now + timedelta(days=3),
        )
        for i in range(3):
            Match.objects.create(
                round=rnd,
                home_team=Team.objects.create(name=f"H{i}", slug=f"dock-h{i}", series=series),
                away_team=Team.objects.create(name=f"A{i}", slug=f"dock-a{i}", series=series),
                kickoff_at=now + timedelta(days=3),
            )
        self.client.force_login(self.user)

    def test_it_is_rendered_and_starts_hidden_with_nothing_picked(self):
        """Hidden until there is something to confirm — and only that.

        It used to also wait for the real bar to scroll off screen, which on a
        long round never happened: the fixtures have their own scroll container,
        so the page itself barely moves while you tip and the dock stayed away
        for exactly the round it was built for.
        """
        body = self.client.get(f"/dashboard/?org={self.org.id}").content.decode()
        self.assertIn('id="slipDock"', body)
        self.assertRegex(body, r'id="slipDock"[^>]*hidden')

    def test_nothing_about_it_depends_on_a_scroll_position(self):
        """The condition is the count, full stop. A scroll listener here would
        be one per scrolling container — and there are two, one of which htmx
        replaces."""
        body = self.client.get(f"/dashboard/?org={self.org.id}").content.decode()
        script = body[body.index("function dockRefresh"):body.index("slipRefresh();")]
        self.assertNotIn("getBoundingClientRect", script)
        self.assertNotIn("addEventListener('scroll'", script)

    def test_it_sits_outside_the_panel_htmx_replaces(self):
        """#slipPanel is swapped whole by the filter and the round navigator.
        Anything captured inside it is detached the moment either is used —
        which for a fixed-position dock means one that sticks on screen and
        stops working."""
        r = self.client.get(
            f"/dashboard/?slate=1&org={self.org.id}", HTTP_HX_REQUEST="true",
        )
        self.assertNotIn("slipDock", r.content.decode())

    def test_it_presses_the_real_button_rather_than_submitting(self):
        """One path to the review sheet. A dock that posted the form itself
        would be a second submit route to keep in step with the first."""
        body = self.client.get(f"/dashboard/?org={self.org.id}").content.decode()
        dock = body[body.index('id="slipDock"'):body.index('id="tipSheet"')]
        self.assertNotIn('type="submit"', dock)
        self.assertIn("real.click()", body)


class NavRowFitsTests(TestCase):
    """The bar must not overflow into itself.

    REPORTED AS: "these two are still overlapping, Admin / Dashboard." The row
    is flex, .an-right takes margin-left:auto, and every item was pinned to its
    own content — a flex item's default min-width is `auto`, which means "never
    smaller than what is in me". With nothing allowed to give, a row too wide
    for the bar overflows instead of compressing, and the right-hand cluster
    paints over the last link.

    What is testable from here is the stylesheet's side of that contract. The
    pixels are a browser's business; the rules that let the row shrink at all
    are ours, and they are what regressed.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from pathlib import Path

        from django.conf import settings

        cls.css = Path(settings.BASE_DIR, "static/css/goodtip.css").read_text()

    def test_every_item_in_the_row_may_shrink(self):
        self.assertIn(".app-nav .an-inner > * { min-width: 0; }", self.css)

    def test_the_chip_has_a_floor_it_cannot_be_squeezed_below(self):
        """It absorbs the row's pressure, so it needs a width below which it
        stops being a control at all."""
        ctx = re.search(r"^\.gt-v2 \.an-ctx, \.an-ctx \{([^}]*)\}", self.css, re.M)
        self.assertIsNotNone(ctx, "the switcher has no shrink rule")
        self.assertIn("min-width: 118px", ctx.group(1))

    def test_the_links_are_never_hidden_to_buy_the_chip_its_width(self):
        """The first fix collapsed the whole row into the burger at 1320px,
        which took Manage and Admin off the bar on every laptop under that —
        "I have picked an organisation that I am an admin, I cannot see the
        admin and the manage."

        Links are destinations and their absence is unexplainable. A name can
        ellipsise and still be read, and carries the full one in its title. So
        the chip is what gives.
        """
        self.assertNotIn("@media (max-width: 1320px)", self.css)
        ctx = re.search(r"^\.gt-v2 \.an-ctx, \.an-ctx \{([^}]*)\}", self.css, re.M)
        self.assertIsNotNone(ctx)
        self.assertIn("flex: 1 1 auto", ctx.group(1))
        links = re.search(r"^\.gt-v2 \.an-links, \.an-links \{([^}]*)\}", self.css, re.M)
        self.assertIn("flex: none", links.group(1))


class OrganisationIsLeftZeroTests(TestCase):
    """The first thing in the bar names the league you are standing in.

    ASKED FOR: "where we have that GOODTIP is where we can have that
    masterclass, or the name of the organisation or group that we will be in."

    Which league you are in decides what My Tips, Leaderboard, Ladder and the
    Wall all mean, so it is read first and holds the first position.
    """

    def setUp(self):
        from orgs.models import OrgMember, Organisation
        from catalog.models import Season

        User = get_user_model()
        self.user = User.objects.create_user(
            email="leftzero@example.com", password="x", display_name="Left Zero",
        )
        season = Season.objects.create(year=2099, label="2099")
        self.org = Organisation.objects.create(
            name="Masterclass", season=season, created_by=self.user,
        )
        OrgMember.objects.create(user=self.user, org=self.org, is_league_owner=True)
        self.client.force_login(self.user)

    def _nav(self, body):
        return body[body.index('class="an-inner"'):body.index('class="an-links"')]

    def test_the_mark_leads_and_the_organisation_follows_it(self):
        """Both instructions, in order: the league at the start of the bar, and
        "a logo, the GoodTip, on the left of where we have that organisation or
        group drop-down"."""
        nav = self._nav(self.client.get(reverse("dashboard")).content.decode())
        self.assertLess(nav.index("an-brand"), nav.index("an-ctx"))
        self.assertIn("Masterclass", nav)

    def test_the_league_is_the_first_thing_after_it(self):
        """Nothing else may get between them — the mark is a badge, and what
        the reader needs at the start of the bar is which league they are in."""
        nav = self._nav(self.client.get(reverse("dashboard")).content.decode())
        between = nav[nav.index("an-brand"):nav.index("an-ctx")]
        self.assertNotIn("an-links", between)
        self.assertNotIn("<a href", between[between.index(">"):])

    def test_the_role_marker_never_replaces_the_name(self):
        """The rule is that the role never costs the name, not that the word
        is banned.

        Sep 2026, first version: "it should not say admin on that menu, it
        should read the name of the organisation that it is in." The word was
        sitting beside a truncated name and, on a narrow bar, instead of one —
        so it lost its label and kept a glyph.

        22 Sep 2026, superseding it: "make sure we have the full text of the
        organisation and the dropdown icon in it ... this should be centred,
        AquaFlow Water Co / Admin." The bar spans the window now, so the name
        is not truncated and the word can have a line of its own beneath it.

        What both versions actually require, and what is tested here: the
        organisation's name is present in full and comes FIRST. Whether the
        role is a glyph, a word, or both is presentation.
        """
        nav = self._nav(self.client.get(reverse("dashboard")).content.decode())
        chip = nav[nav.index("an-ctx-btn"):nav.index("an-ctx-panel")]
        self.assertIn("an-ctx-role", chip)
        self.assertIn("an-ctx-org", chip)
        # The name leads. A role marker that came first would be the failure
        # the original complaint was about, whatever form it took.
        self.assertLess(chip.index("an-ctx-org"), chip.index("an-ctx-role"))
        # And the name is whole — never abbreviated into the markup itself.
        self.assertIn(self.org.name, chip)

    def test_the_chip_says_it_opens_something(self):
        """"Or even know it's a dropdown." A caret that turns over, and the
        ARIA that says the same thing to anything not looking at it."""
        nav = self._nav(self.client.get(reverse("dashboard")).content.decode())
        chip = nav[nav.index("an-ctx-btn"):nav.index("an-ctx-panel")]
        self.assertIn("an-ctx-caret", chip)
        self.assertIn('aria-haspopup="true"', chip)
        self.assertIn('aria-expanded="false"', chip)


class ConfirmOnlyWhenSomethingIsUnsavedTests(TestCase):
    """A confirmed round must not go on asking to be confirmed.

    ASKED BY THE CLIENT: "if I have already confirmed my picks and we are into
    the weekend of games, do I need Confirm my picks still sitting there?"

    The button counted PICKS, and a pick rendered from the database is a pick —
    so a round finished on Tuesday opened on Saturday with "22 of 22 picked"
    over a button asking to confirm them all again, which would have done
    nothing. A call to action that cannot be acted on teaches people to ignore
    the one that can.

    The comparison itself is in the browser: the server's rendering against
    what is on screen. What is testable here is that the page ships both
    states, that they are driven by one comparison, and that the server's own
    idea of "already saved" is what seeds it.
    """

    def setUp(self):
        from catalog.models import Competition, Season, Series, Sport
        from orgs.models import OrgMember, Organisation
        from tipping.models import Match, Round, Team, Tip

        User = get_user_model()
        self.user = User.objects.create_user(
            email="allin@example.com", password="x", display_name="All In",
        )
        series = Series.objects.get(slug="afl")
        sport = series.sport
        season = Season.objects.create(year=2099, label="2099")
        comp = Competition.objects.create(
            sport=sport, season=season, name="All In Comp", slug="allin-comp",
        )
        comp.series.add(series)
        self.org = Organisation.objects.create(name="All In League", season=season)
        self.org.competitions.add(comp)
        OrgMember.objects.create(user=self.user, org=self.org)

        now = timezone.now()
        rnd = Round.objects.create(
            org=self.org, round_number=1, series=series, competition=comp,
            lockout_at=now + timedelta(days=3),
        )
        self.matches = [
            Match.objects.create(
                round=rnd,
                home_team=Team.objects.create(name=f"AH{i}", slug=f"allin-h{i}", series=series),
                away_team=Team.objects.create(name=f"AA{i}", slug=f"allin-a{i}", series=series),
                kickoff_at=now + timedelta(days=3),
            )
            for i in range(3)
        ]
        self.Tip = Tip
        self.client.force_login(self.user)

    def _confirm_everything(self):
        for m in self.matches:
            self.Tip.objects.create(
                user=self.user, match=m, org=self.org, selection="home",
            )

    def _body(self):
        return self.client.get(f"/dashboard/?org={self.org.id}").content.decode()

    def test_the_page_carries_a_confirmed_state_as_well_as_a_confirm(self):
        self._confirm_everything()
        body = self._body()
        self.assertIn('id="slipAllIn"', body)
        self.assertIn("All your tips are in", body)

    def test_a_part_finished_slate_does_not_claim_to_be_finished(self):
        """Three saved out of twenty-two is a saved slate, not a finished one.
        A receipt reading "all your tips are in" over nineteen untouched
        fixtures would be worse than the button it replaced — that one was
        merely useless."""
        body = self._body()
        script = body[body.index("function slipRefresh"):body.index("var dockPicked")]
        self.assertIn("'All your tips are in' : 'Your picks are saved'", script)
        self.assertIn("still to tip in this round.", script)

    def test_the_server_renders_the_saved_picks_as_checked(self):
        """The baseline the comparison starts from. If the server stopped
        marking saved tips checked, everything would look unsaved and the
        confirm would be back on a finished round — the original bug, from the
        other end."""
        self._confirm_everything()
        body = self._body()
        checked = re.findall(
            r'<input type="radio" name="match_\d+" value="home" hidden\s*checked',
            body,
        )
        self.assertEqual(len(checked), 3)

    def test_the_confirm_is_about_unsaved_changes_not_about_picks(self):
        """One comparison drives both, so they cannot both be on screen and
        cannot both be missing."""
        body = self._body()
        script = body[body.index("function slipRefresh"):body.index("var dockPicked")]
        self.assertIn("var dirty = pending > 0;", script)
        self.assertIn("review.hidden = (n === 0 || !dirty)", script)
        self.assertIn("allIn.hidden = !(n > 0 && !dirty)", script)

    def test_unsaved_is_measured_against_what_the_server_says_is_confirmed(self):
        """Not against the page as first drawn: the page draws unconfirmed
        drafts too, and those must still count as unsaved after a reload. So
        every tippable card carries its confirmed pick in data-saved."""
        self._confirm_everything()
        body = self._body()
        self.assertEqual(body.count('data-saved="home"'), 3)
        self.assertIn("current(row) !== row.getAttribute('data-saved')", body)

    def test_the_dock_goes_with_it(self):
        """The floating confirm is the same offer in a different place; it must
        not outlive the button it presses."""
        body = self._body()
        script = body[body.index("function dockRefresh"):body.index("One path to the sheet")]
        self.assertIn("real && !real.hidden", script)


class DashboardNewsDeckTests(TestCase):
    """The news deck (Sep 2026, third pass): two rows of the same card that
    take it in turns to flip, five seconds apart, with no pause button.

    It lives on the News page since 27 Oct 2026 — the dashboard carries a
    strip of each competition's stories between its fixtures instead (client:
    "news and blog has to come in as a page")."""

    def setUp(self):
        from admin_panel.models import NewsPost
        from catalog.models import Season
        from orgs.models import OrgMember, Organisation

        self.NewsPost = NewsPost
        season = Season.objects.create(year=2098, label="2098")
        org = Organisation.objects.create(name="Deck Co", season=season)
        self.user = User.objects.create_user(
            email="deck@example.com", password="x", display_name="Deck",
        )
        OrgMember.objects.create(user=self.user, org=org)
        self.client.force_login(self.user)

    def _stories(self, n):
        now = timezone.now()
        for i in range(n):
            self.NewsPost.objects.create(
                title=f"Story {i}", tags=["NRL"], published_at=now - timedelta(minutes=i),
            )

    def _body(self):
        # The deck is on the public page; members got a filtered list on
        # 2 Nov 2026.
        self.client.logout()
        return self.client.get(reverse("news_index")).content.decode()

    def test_the_dashboard_leaves_news_to_its_page(self):
        """No deck under the fixtures; News is in the top menu instead."""
        self._stories(3)
        body = self.client.get(reverse("dashboard")).content.decode()
        self.assertNotIn('<article class="nd-card', body)
        self.assertIn(f'href="{reverse("news_index")}"', body)

    def test_there_is_no_play_or_pause_button(self):
        self._stories(12)
        body = self._body()
        self.assertNotIn("data-news-pause", body)
        self.assertNotIn(">Play<", body)

    def test_each_row_turns_every_ten_seconds(self):
        """One tick every five seconds, and a tick moves ONE row — so each row
        changes every ten, which is the cadence originally asked for, and
        something moves every five without all six cards moving at once."""
        self._stories(12)
        self.assertIn('data-interval="5000"', self._body())

    def test_two_rows_of_three_places_that_take_it_in_turns(self):
        """Both rows are the same card in the same size now ("why is it small,
        have all of them same size"); what differs is WHEN they move, which is
        the row they are in rather than a shape on the card."""
        self._stories(6)
        body = self._body()
        self.assertEqual(body.count("data-news-place"), 6)
        self.assertIn('data-news-row="0"', body)
        self.assertIn('data-news-row="1"', body)
        # The two shapes are gone: there is one card.
        self.assertNotIn("is-wide", body)
        self.assertNotIn('data-news-place="spin"', body)

    def test_more_stories_than_places_make_full_turns_with_no_empty_places(self):
        # The News page deals four rows of three (admin_panel.news_deck):
        # sixteen stories over twelve places is two full turns.
        from admin_panel.news_deck import NEWS_PAGE_ROWS, ROW_CARDS

        places = NEWS_PAGE_ROWS * ROW_CARDS
        self._stories(places + 4)
        body = self._body()
        self.assertIn('data-turns="2"', body)
        queues = re.findall(r"<template data-news-queue>(.*?)</template>", body, re.S)
        self.assertEqual(len(queues), places)
        self.assertEqual([q.count('class="nd-card') for q in queues], [2] * places)

    def test_six_or_fewer_stories_do_not_turn(self):
        self._stories(4)
        body = self._body()
        self.assertIn('data-turns="1"', body)
        # The tag, not the attribute name: the deck's script on the same page
        # mentions `template[data-news-queue]` whether or not there are any.
        self.assertNotIn("<template data-news-queue>", body)
        self.assertNotIn('class="nd-dot', body)
        # Four stories: a full top row and one card on the bottom one.
        self.assertEqual(body.count("data-news-place"), 4)


class LaunchSignupFormTests(TestCase):
    """The "tell me when it's ready" form (client, 22 Sep 2026).

    Built the day before a function the client is running off it, so these
    cover the ways a lead gets LOST rather than the ways a field gets stored:
    a duplicate, a bad address, a page that forgets to offer the field.
    """

    def setUp(self):
        from .models import LaunchSignup
        self.LaunchSignup = LaunchSignup

    # --- the form is reachable where the client sends people ---------------

    def test_home_page_carries_the_form(self):
        """It is on the HOME page, not only on /coming-soon/.

        This is the whole request: the form already existed a click away and
        had therefore never been filled in by anybody.
        """
        body = self.client.get("/").content.decode()
        self.assertIn('id="start"', body)
        self.assertIn('name="org_type"', body)
        self.assertIn('name="current_platform"', body)
        self.assertIn("Tell me when it", body)

    def test_start_anchor_exists_for_the_links_that_point_at_it(self):
        """Six CTAs across the site link to /#start and nothing had that id.

        Every one of them used to scroll to the top of the home page and stop.
        """
        body = self.client.get("/").content.decode()
        self.assertIn('href="/#start"', body)
        self.assertIn('id="start"', body)

    def test_coming_soon_offers_the_same_four_fields(self):
        """Two pages, one recorder — so they have to ask for the same things."""
        body = self.client.get(reverse("coming_soon")).content.decode()
        for field in ('name="name"', 'name="email"', 'name="org_type"',
                      'name="current_platform"'):
            self.assertIn(field, body)

    # --- what it stores ----------------------------------------------------

    def test_a_signup_is_recorded_with_every_field(self):
        resp = self.client.post("/", {
            "name": "Dana Okafor", "email": "Dana@Example.COM",
            "org_type": "business", "current_platform": "footytips",
            "source_page": "home",
        })
        self.assertEqual(resp.status_code, 200)
        row = self.LaunchSignup.objects.get()
        self.assertEqual(row.name, "Dana Okafor")
        # Lower-cased, so the same person typing it two ways is one row.
        self.assertEqual(row.email, "dana@example.com")
        self.assertEqual(row.org_type, "business")
        self.assertEqual(row.current_platform, "footytips")
        self.assertEqual(row.source_page, "home")
        self.assertContains(resp, "You&rsquo;re on the list.")

    def test_only_name_and_email_are_required(self):
        """A person on a phone in a function room abandons a form that argues."""
        self.client.post("/", {"name": "Sam", "email": "sam@example.com"})
        row = self.LaunchSignup.objects.get()
        self.assertEqual(row.org_type, "")
        self.assertEqual(row.current_platform, "")

    def test_the_same_address_twice_is_one_row_with_the_later_answers(self):
        """The failure this actually prevents is mailing somebody twice."""
        self.client.post("/", {"name": "Sam", "email": "sam@example.com",
                               "org_type": "informal"})
        self.client.post("/", {"name": "Samira Ahmed", "email": "sam@example.com",
                               "org_type": "business"})
        self.assertEqual(self.LaunchSignup.objects.count(), 1)
        row = self.LaunchSignup.objects.get()
        self.assertEqual(row.name, "Samira Ahmed")
        self.assertEqual(row.org_type, "business")

    def test_a_junk_choice_is_dropped_not_refused(self):
        """A stale page must not cost a real lead its name and address."""
        self.client.post("/", {"name": "Sam", "email": "sam@example.com",
                               "org_type": "not-a-type",
                               "current_platform": "nonsense"})
        row = self.LaunchSignup.objects.get()
        self.assertEqual(row.org_type, "")
        self.assertEqual(row.current_platform, "")

    # --- what it refuses ---------------------------------------------------

    def test_a_bad_address_is_refused_with_the_form_still_there(self):
        resp = self.client.post("/", {"name": "Sam", "email": "not-an-email"})
        self.assertEqual(self.LaunchSignup.objects.count(), 0)
        self.assertContains(resp, "doesn&#x27;t look right")
        # The form comes back, so they can correct it in place.
        self.assertContains(resp, 'name="email"')

    def test_a_missing_name_is_refused(self):
        resp = self.client.post("/", {"name": "", "email": "sam@example.com"})
        self.assertEqual(self.LaunchSignup.objects.count(), 0)
        self.assertContains(resp, "name and an email")

    def test_the_confirmation_replaces_the_form(self):
        """A filled form still on screen under a success message is how the
        same person ends up on the list twice."""
        resp = self.client.post("/", {"name": "Sam", "email": "sam@example.com"})
        body = resp.content.decode()
        self.assertIn("You&rsquo;re on the list.", body)
        self.assertNotIn('class="tmw-form"', body)

    # --- the page still works as a page ------------------------------------

    def test_home_still_renders_its_pricing(self):
        """It stopped being a TemplateView to take the POST; the context it
        used to get from extra_context has to still arrive."""
        body = self.client.get("/").content.decode()
        self.assertIn("Most popular", body)
        self.assertIn("$799", body)
        self.assertIn("31 January 2027", body)


class LaunchSignupExportTests(TestCase):
    """The list exists to leave. Without an export it is unreadable at 200 rows."""

    def test_csv_carries_labels_not_stored_keys(self):
        from django.contrib.admin.sites import AdminSite

        from .admin import LaunchSignupAdmin
        from .models import LaunchSignup

        LaunchSignup.objects.create(
            name="Dana", email="dana@example.com",
            org_type="business", current_platform="footytips",
        )
        admin_obj = LaunchSignupAdmin(LaunchSignup, AdminSite())
        resp = admin_obj.export_csv(None, LaunchSignup.objects.all())
        body = resp.content.decode()
        self.assertEqual(resp["Content-Type"], "text/csv")
        self.assertIn("dana@example.com", body)
        # The words a person reads, not "business" / "footytips".
        self.assertIn("Business or workplace", body)
        self.assertIn("footytips (ESPN)", body)


class PublicFormReplyTests(TestCase):
    """The in-place submit path (client, 22 Sep 2026).

    gt-forms.js posts with X-Requested-With and expects JSON. The old redirect
    has to keep working for everyone else, because these forms carry the only
    leads the business gets and a browser without JavaScript must still be able
    to send one.
    """

    AJAX = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}

    def test_launch_signup_answers_json_to_the_script(self):
        resp = self.client.post("/", {"name": "Sam", "email": "sam@example.com"}, **self.AJAX)
        self.assertEqual(resp["Content-Type"], "application/json")
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["title"], "You're on the list.")
        self.assertIn("one email", data["message"])

    def test_a_refusal_is_json_too_and_is_not_an_http_error(self):
        """200 with ok:false. A 4xx here trips error reporting on a typo."""
        resp = self.client.post("/", {"name": "Sam", "email": "nope"}, **self.AJAX)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertFalse(data["ok"])
        self.assertIn("look right", data["error"])

    def test_without_the_header_the_old_redirect_path_still_renders(self):
        """No JavaScript: a full page back, with the confirmation on it."""
        resp = self.client.post("/", {"name": "Sam", "email": "sam@example.com"})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "You&rsquo;re on the list.")
        self.assertNotIn("application/json", resp["Content-Type"])

    def test_contact_form_answers_json(self):
        resp = self.client.post(reverse("contact_submit"), {
            "source": "/", "name": "Dana", "email": "dana@example.com",
            "message": "Is this right for a school?",
        }, **self.AJAX)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertIn("person reads every one", data["message"])

    def test_contact_form_without_the_header_still_redirects(self):
        resp = self.client.post(reverse("contact_submit"), {
            "source": "/", "name": "Dana", "email": "dana@example.com",
            "message": "Hello",
        })
        self.assertEqual(resp.status_code, 302)
        self.assertIn("sent=1", resp["Location"])

    def test_the_screen_and_the_email_promise_the_same_thing(self):
        """One dict drives both, so they cannot drift — which is the failure
        somebody notices: the page promises a quick reply and the email does
        not mention one, and now neither is believed."""
        from .form_replies import REPLIES
        for kind, reply in REPLIES.items():
            with self.subTest(kind=kind):
                self.assertTrue(reply["title"])
                self.assertTrue(reply["message"])
                if reply["template"]:
                    self.assertTrue(reply["subject"], f"{kind} mails without a subject")

    def test_a_signup_gets_an_acknowledgement(self):
        mail.outbox = []
        self.client.post("/", {"name": "Sam", "email": "sam@example.com",
                               "org_type": "business"})
        sent = [m for m in mail.outbox if "sam@example.com" in m.to]
        self.assertEqual(len(sent), 1)
        self.assertIn("on the list", sent[0].subject)
        # It quotes their own answer back, so it does not read as an autoresponder.
        self.assertIn("Business or workplace", sent[0].body)

    def test_a_failed_acknowledgement_never_loses_the_lead(self):
        """The row is the asset; the email is a courtesy."""
        from unittest.mock import patch

        from .models import LaunchSignup
        with patch("goodtip.mail.send_template", side_effect=RuntimeError("postmark down")):
            resp = self.client.post("/", {"name": "Sam", "email": "sam@example.com"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(LaunchSignup.objects.count(), 1)


class BossNoteAjaxTests(TestCase):
    """The tell-the-boss send, on the shared in-place submit path.

    Its form only renders for a signed-in member — an anonymous visitor gets
    the "members only" block instead — so this is the one public form whose
    new behaviour cannot be seen by fetching the page anonymously. Worth a
    test for exactly that reason.
    """

    AJAX = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}

    def setUp(self):
        self.user = User.objects.create_user(
            email="member@example.com", password="Str0ng-Passw0rd!x",
            display_name="Sam",
        )
        self.client.force_login(self.user)

    def test_the_form_is_on_the_shared_path_for_a_member(self):
        body = self.client.get(reverse("tell_the_boss")).content.decode()
        self.assertIn("data-ajax", body)
        self.assertIn("data-form-shell", body)

    def test_an_anonymous_visitor_still_gets_the_members_only_block(self):
        self.client.logout()
        body = self.client.get(reverse("tell_the_boss")).content.decode()
        self.assertIn("Members only", body)
        # No form, so nothing for the handler to wire — and that is correct.
        self.assertNotIn('class="bn-send" id="send" action', body)

    def test_a_send_answers_json(self):
        resp = self.client.post(reverse("tell_the_boss"), {
            "your_name": "Sam", "boss_name": "Alex",
            "boss_email": "alex@example.com",
        }, **self.AJAX)
        self.assertEqual(resp["Content-Type"], "application/json")
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertIn("on their desk", data["title"])

    def test_company_and_position_go_into_the_letter(self):
        from django.core import mail

        self.client.post(reverse("tell_the_boss"), {
            "your_name": "Sam", "boss_name": "Alex", "boss_email": "alex@example.com",
            "company_name": "Acme Freight", "your_position": "Accounts Manager",
        }, **self.AJAX)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("footy tips at Acme Freight", mail.outbox[0].body)
        self.assertIn("Sam, Accounts Manager", mail.outbox[0].body)

    def test_a_bad_address_is_json_and_keeps_the_page(self):
        resp = self.client.post(reverse("tell_the_boss"), {
            "your_name": "Sam", "boss_name": "Alex", "boss_email": "nope",
        }, **self.AJAX)
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.json()["ok"])

    def test_a_get_is_never_treated_as_a_submission(self):
        resp = self.client.get(reverse("tell_the_boss"), **self.AJAX)
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("application/json", resp["Content-Type"])


class UserInitialsTests(TestCase):
    def test_initials_are_first_and_last_name(self):
        from accounts.models import User

        self.assertEqual(User(display_name="Erick Test").initials, "ET")
        self.assertEqual(User(display_name="Mary Jane Smith").initials, "MS")
        self.assertEqual(User(display_name="priya").initials, "PR")
        self.assertEqual(User(display_name="", email="a.b@x.com").initials, "AB")

    def test_organisations_and_groups_use_the_same_letters(self):
        from orgs.models import Group, Organisation

        self.assertEqual(Organisation(name="GoodTip QA Test Crew").initials, "GC")
        self.assertEqual(Organisation(name="Acme").initials, "AC")
        self.assertEqual(Group(name="The Tuesday Lot").initials, "TL")


class DashboardPreviewCardTests(TestCase):
    """A member with no organisation sees the fixtures in the member card.

    The preview had its own older row design, so a newcomer's first look at
    the fixtures did not match what they would get once they joined (client,
    14 Dec 2026).
    """

    def setUp(self):
        from catalog.models import Competition, Season, Series, Sport
        from orgs.models import Organisation
        from tipping.models import Match, Round, Team

        User = get_user_model()
        self.user = User.objects.create_user(
            email="newbie@example.com", password="x", display_name="New Bie"
        )
        sport = Sport.objects.create(name="Prev Footy", slug="prev-footy")
        series = Series.objects.create(sport=sport, name="Prev Series", slug="prev-series")
        season = Season.objects.create(year=2099, label="2099")
        comp = Competition.objects.create(sport=sport, season=season, name="Prev", slug="prev")
        comp.series.add(series)
        org = Organisation.objects.create(name="Somebody Else's League", season=season)
        rnd = Round.objects.create(
            org=org, round_number=1, series=series, competition=comp,
            lockout_at=timezone.now() + timedelta(days=3),
        )
        Match.objects.create(
            round=rnd,
            home_team=Team.objects.create(name="Reds", slug="prev-reds", series=series),
            away_team=Team.objects.create(name="Blues", slug="prev-blues", series=series),
            kickoff_at=timezone.now() + timedelta(days=3), status="scheduled",
        )
        self.client.force_login(self.user)

    def test_preview_uses_the_member_fixture_card(self):
        body = self.client.get("/dashboard/").content.decode()
        self.assertIn("You're not in an organisation yet", body)
        self.assertIn('class="fxc ', body)
        self.assertNotIn('class="fxp"', body)

    def test_each_side_opens_the_join_prompt_and_posts_nothing(self):
        body = self.client.get("/dashboard/").content.decode()
        self.assertEqual(body.count('class="fxc-team" data-needs-group'), 2)
        self.assertNotIn('name="match_', body)
        self.assertNotIn("hx-post=", body.split('id="needGroup"')[0].split("Coming up on GoodTip")[1])


class ElectionToastTests(DashboardRoundNavTests):
    """A draft vote that already has its ballot is set up, not "not set up"."""

    def setUp(self):
        super().setUp()
        from orgs.models import OrgMember

        OrgMember.objects.filter(user=self.user, org=self.org).update(role=OrgMember.ROLE_MANAGER)

    def _vote(self, n):
        from catalog.models import Charity
        from orgs.models import CharityVote, CharityVoteOption

        vote = CharityVote.objects.create(org=self.org, status=CharityVote.STATUS_DRAFT)
        for i in range(n):
            CharityVoteOption.objects.create(vote=vote, charity=Charity.objects.create(name=f"Cause {i}", slug=f"cause-{i}"))

    def test_a_draft_with_a_ballot_is_ready_to_open(self):
        self._vote(3)
        body = self.client.get(f"/dashboard/?org={self.org.id}").content.decode()
        self.assertIn('data-toast-title="Charity vote ready to open"', body)
        self.assertIn("3 charities on the ballot", body)

    def test_the_vote_page_tells_the_admin_their_ballot_is_ready(self):
        self._vote(3)
        body = self.client.get(f"/leagues/{self.org.id}/charity-vote/").content.decode()
        self.assertIn("Your ballot is ready with 3 charities", body)
        self.assertNotIn("Your admin hasn", body)

    def test_a_draft_with_no_ballot_still_asks_to_be_set_up(self):
        self._vote(0)
        body = self.client.get(f"/dashboard/?org={self.org.id}").content.decode()
        self.assertIn('data-toast-title="Charity election not set up"', body)


class PhotoFallbackTests(TestCase):
    """A profile row naming a file that is not on disk shows initials, not a
    broken image (client, 14 Dec 2026)."""

    def test_missing_file_means_no_photo(self):
        from accounts.models import User

        u = User(display_name="Ian Hopkinson", email="ian@example.com")
        u.avatar.name = "avatars/not-here-at-all.jpg"
        self.assertEqual(u.photo, "")
        self.assertEqual(User(display_name="No Pic").photo, "")
