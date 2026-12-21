"""Guides (Ian, 18 Dec 2026): the PDF at a fixed, unindexed address, and
the reusable sign-up form that sends contacts to ActiveCampaign."""
import shutil
import tempfile
from unittest import mock

from django.core.files.base import ContentFile
from django.test import TestCase, override_settings

from . import activecampaign
from .guides import weave_guide_forms
from .models import Guide, GuideSignup

MEDIA = tempfile.mkdtemp()
PDF = b"%PDF-1.4\n%fake\n"


class FakeResp:
    def __init__(self, status, data):
        self.status_code, self._d, self.text = status, data, str(data)

    def json(self):
        return self._d


class FakeAC:
    """Records calls; answers like ActiveCampaign's v3 API."""

    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def request(self, method, url, headers=None, timeout=None, params=None, json=None):
        path = url.split("/api/3/")[1]
        self.calls.append((method, path, json))
        if self.fail:
            return FakeResp(500, {"message": "down"})
        if path == "lists":
            return FakeResp(200, {"lists": [{"id": "7", "name": "Good Tip footy fans / waiting list"}]})
        if path == "fields":
            return FakeResp(200, {"fields": [{"id": "3", "title": "Runs a tipping comp", "perstag": "RUNS_COMP"}]})
        if path == "tags" and method == "GET":
            return FakeResp(200, {"tags": [{"id": "11", "tag": "nrl-signings-guide"}]})
        if path == "tags":
            return FakeResp(201, {"tag": {"id": "12"}})
        if path == "contact/sync":
            return FakeResp(200, {"contact": {"id": "99"}})
        return FakeResp(201, {})


@override_settings(MEDIA_ROOT=MEDIA, ACTIVECAMPAIGN_URL="", ACTIVECAMPAIGN_KEY="")
class GuideTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.g = Guide.objects.get(slug="nrl-signings")  # seeded by the migration

    def test_seeded_guide_matches_ians_brief(self):
        self.assertEqual(self.g.ac_tag, "nrl-signings-guide")
        self.assertEqual(self.g.thanks_message, "Thanks! Your NRL signings field guide is on its way to your inbox.")

    def test_pdf_404_until_uploaded_then_inline_and_noindex(self):
        self.assertEqual(self.client.get("/guides/nrl-signings/").status_code, 404)
        self.g.file.save("nrl-signings.pdf", ContentFile(PDF))
        r = self.client.get("/guides/nrl-signings/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertIn("noindex", r["X-Robots-Tag"])
        self.assertTrue(r["Content-Disposition"].startswith("inline"))
        self.assertEqual(b"".join(r.streaming_content), PDF)

    def test_pdf_not_in_sitemap(self):
        self.g.file.save("nrl-signings.pdf", ContentFile(PDF))
        self.assertNotIn(b"/guides/", self.client.get("/sitemap.xml").content)

    def test_signup_saves_and_answers_json(self):
        r = self.client.post("/guides/nrl-signings/signup/", {
            "email": "Fan@Example.com", "first_name": " Sam ", "runs_comp": "yes", "consent": "yes",
            "source": "news:the-biggest", "utm_campaign": "nrl-signings-guide",
        }, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(r.json()["message"], "Thanks! Your NRL signings field guide is on its way to your inbox.")
        s = GuideSignup.objects.get()
        self.assertEqual((s.email, s.first_name, s.runs_comp), ("fan@example.com", "Sam", "yes"))
        self.assertEqual(s.utm, {"utm_campaign": "nrl-signings-guide"})
        self.assertIsNone(s.synced_at)  # kept until ActiveCampaign is set up

    def test_signup_needs_email_and_tick(self):
        bad = self.client.post("/guides/nrl-signings/signup/", {"email": "nope", "consent": "yes"},
                               HTTP_X_REQUESTED_WITH="XMLHttpRequest").json()
        self.assertFalse(bad["ok"])
        no_tick = self.client.post("/guides/nrl-signings/signup/", {"email": "a@b.com"},
                                   HTTP_X_REQUESTED_WITH="XMLHttpRequest").json()
        self.assertFalse(no_tick["ok"])
        self.assertFalse(GuideSignup.objects.exists())

    def test_honeypot_keeps_nothing(self):
        self.client.post("/guides/nrl-signings/signup/", {"email": "a@b.com", "consent": "yes", "website": "x"})
        self.assertFalse(GuideSignup.objects.exists())

    def test_without_script_redirects_back_with_thanks(self):
        r = self.client.post("/guides/nrl-signings/signup/", {
            "email": "a@b.com", "consent": "yes", "next": "/news/some-story/"})
        self.assertEqual(r["Location"], "/news/some-story/?guide_thanks=nrl-signings#guide-nrl-signings")
        r = self.client.post("/guides/nrl-signings/signup/", {
            "email": "a@b.com", "consent": "yes", "next": "https://evil.example/"})
        self.assertTrue(r["Location"].startswith("/?guide_thanks="))

    def test_form_off_is_404(self):
        Guide.objects.filter(pk=self.g.pk).update(form_on=False)
        self.assertEqual(self.client.post("/guides/nrl-signings/signup/", {"email": "a@b.com"}).status_code, 404)

    def test_weave_replaces_marker_and_ians_callout(self):
        req = self.client.get("/").wsgi_request
        out = weave_guide_forms("<p>Hi</p><p>[[guide:nrl-signings]]</p>", req)
        self.assertIn('action="/guides/nrl-signings/signup/"', out)
        self.assertNotIn("[[guide", out)
        callout = ('<p>Before</p><div class="gt-callout" style="x"><p>Get it</p><p><a href="https://goodtip.com.au/'
                   'coming-soon/?utm_source=blog&amp;utm_campaign=nrl-signings-guide#join">Join</a></p></div><p>After</p>')
        out = weave_guide_forms(callout, req)
        self.assertNotIn("gt-callout", out)
        self.assertIn("Before", out)
        self.assertIn("After", out)
        self.assertIn("Do you run a tipping comp", out)
        other = '<div class="gt-callout"><a href="/?utm_campaign=something-else">x</a></div>'
        self.assertEqual(weave_guide_forms(other, req), other)

    def test_coming_soon_shows_the_form(self):
        from accounts.views import coming_soon_view

        req = self.client.get("/").wsgi_request
        req.method = "GET"
        with mock.patch("accounts.views.render") as render:
            coming_soon_view(req)
        self.assertIn("guide-nrl-signings", render.call_args[0][2]["guide_form"])


@override_settings(MEDIA_ROOT=MEDIA, ACTIVECAMPAIGN_URL="https://acct.api-us1.com", ACTIVECAMPAIGN_KEY="k",
                   ACTIVECAMPAIGN_LIST="Good Tip footy fans / waiting list", ACTIVECAMPAIGN_COMP_FIELD="Runs a tipping comp")
class ActiveCampaignTests(TestCase):
    def setUp(self):
        self.g = Guide.objects.get(slug="nrl-signings")

    def _signup(self, **kw):
        return GuideSignup.objects.create(guide=self.g, email="fan@example.com", consent_text="x", **kw)

    def test_contact_list_and_tag(self):
        s = self._signup(first_name="Sam", runs_comp="no")
        fake = FakeAC()
        self.assertEqual(activecampaign.send_due(http=fake), (1, 0))
        sync = next(c for c in fake.calls if c[1] == "contact/sync")[2]["contact"]
        self.assertEqual(sync, {"email": "fan@example.com", "firstName": "Sam",
                                "fieldValues": [{"field": "3", "value": "No"}]})
        self.assertIn(("POST", "contactLists", {"contactList": {"list": "7", "contact": "99", "status": 1}}), fake.calls)
        self.assertIn(("POST", "contactTags", {"contactTag": {"contact": "99", "tag": "11"}}), fake.calls)
        s.refresh_from_db()
        self.assertIsNotNone(s.synced_at)
        self.assertEqual(s.ac_contact_id, "99")

    @override_settings(ACTIVECAMPAIGN_COMP_FIELD="")
    def test_no_field_means_answer_as_a_tag(self):
        self._signup(runs_comp="yes")
        fake = FakeAC()
        activecampaign.send_due(http=fake)
        self.assertIn(("POST", "tags", {"tag": {"tag": "runs-a-comp-yes", "tagType": "contact",
                                                "description": "Added by goodtip.com.au"}}), fake.calls)

    def test_failure_is_kept_and_retried_later(self):
        s = self._signup()
        self.assertEqual(activecampaign.send_due(http=FakeAC(fail=True)), (0, 1))
        s.refresh_from_db()
        self.assertIsNone(s.synced_at)
        self.assertIn("500", s.last_error)
        self.assertIsNotNone(s.next_try_at)
        # Not due again straight away.
        self.assertEqual(activecampaign.send_due(http=FakeAC()), (0, 0))


@override_settings(MEDIA_ROOT=MEDIA, ACTIVECAMPAIGN_URL="", ACTIVECAMPAIGN_KEY="")
class GuidesScreenTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model

        from .tests import sign_in_to_hq

        User = get_user_model()

        self.admin = User.objects.create_superuser(email="s@goodtip.test", password="Str0ng!pass", display_name="S")
        sign_in_to_hq(self.client, self.admin)

    def test_screen_shows_link_preview_and_steps(self):
        r = self.client.get("/admin/guides/")
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn("https://goodtip.com.au/guides/nrl-signings/", html)
        self.assertIn("data-gq-preview", html)
        self.assertIn("Get the NRL signings field guide first", html)
        self.assertIn("No PDF uploaded yet", html)

    def test_every_save_field_sits_inside_the_one_save_form(self):
        # The preview used to carry its own <form>, which closed the Save form
        # early and left Where-it-shows and Settings outside it.
        html = self.client.get("/admin/guides/").content.decode()
        start = html.index("data-gq-form")
        end = html.index("</form>", start)
        inside = html[start:end]
        self.assertNotIn("<form", inside)
        for name in ('name="ac_tag"', 'name="file_name"', 'name="on_coming_soon"', 'class="gq-save'):
            self.assertIn(name, inside)

    def test_upload_swaps_file_behind_same_link(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        g = Guide.objects.get(slug="nrl-signings")
        data = {"title": g.title, "ac_tag": g.ac_tag, "heading": g.heading, "blurb": g.blurb,
                "button_label": g.button_label, "thanks": g.thanks, "file_name": g.file_name, "form_on": "1"}
        self.client.post(f"/admin/guides/{g.id}/", {**data, "file": SimpleUploadedFile("v1.pdf", PDF + b"one")})
        self.client.post(f"/admin/guides/{g.id}/", {**data, "file": SimpleUploadedFile("v2.pdf", PDF + b"two")})
        r = self.client.get("/guides/nrl-signings/")
        self.assertTrue(b"".join(r.streaming_content).endswith(b"two"))
        bad = self.client.post(f"/admin/guides/{g.id}/", {**data, "file": SimpleUploadedFile("x.pdf", b"not a pdf")})
        self.assertEqual(bad.status_code, 302)
        r = self.client.get("/guides/nrl-signings/")
        self.assertTrue(b"".join(r.streaming_content).endswith(b"two"))


class GuideSampleTests(GuidesScreenTests):
    def test_samples_show_but_save_nothing(self):
        html = self.client.get("/admin/guides/?samples=1").content.decode()
        self.assertIn("Sample people, not real sign-ups.", html)
        self.assertIn("sam.taylor@example.com", html)
        self.assertFalse(GuideSignup.objects.exists())
