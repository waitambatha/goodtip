"""Landing pages: made from a template in HQ, edited, published at the site root (/<slug>/).

The round trip an admin actually takes, plus the two things that would cost
money if they broke: a published page must be reachable by an ad click while
the site is in coming-soon mode, and a draft must not be reachable at all.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from . import landing
from .models import Audience, LandingLead, LandingPage, NewsPost, Redirect, slug_taken_by_site
from .tests import sign_in_to_hq

User = get_user_model()
GATE_ON = dict(STAGING_GATE=True, STAGING_GATE_USERS="team:Team-Pass-1234")


def _edit_post(page, **extra):
    """Re-post the editor exactly as it would be drawn for `page`."""
    data = {"name": page.name, "slug": page.slug, "publish_marker": "1",
            "section_count": str(len(page.content)), "seo_fields": "1",
            "robots_index": "1", "robots_follow": "1"}
    if page.is_published:
        data["is_published"] = "1"
    for i, s in enumerate(page.content):
        data[f"s{i}_type"] = s["type"]
        if s.get("on", True):
            data[f"s{i}_on"] = "1"
        for f in landing.SECTION_TYPES[s["type"]]["fields"]:
            if f in ("image", "flip"):
                continue
            data[f"s{i}_{f}"] = s.get(f, "")
        for n, it in enumerate(s.get("items") or []):
            data[f"s{i}_i{n}_title"] = it["title"]
            data[f"s{i}_i{n}_text"] = it["text"]
    data.update(extra)
    return data


class LandingAdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            email="lp@goodtip.test", password="Str0ng!pass", display_name="LP")
        sign_in_to_hq(self.client, self.admin)

    def test_every_template_starts_with_complete_sections(self):
        for key in landing.TEMPLATES:
            content = landing.starter_content(key)
            self.assertTrue(content, key)
            self.assertEqual(content[0]["type"], "hero", key)
            for s in content:
                for f in landing.SECTION_TYPES[s["type"]]["fields"]:
                    self.assertIn(f, s, f"{key}/{s['type']} missing {f}")

    def test_create_from_template_opens_the_editor_on_a_draft(self):
        r = self.client.post(reverse("admin:hq_landing_new"),
                             {"name": "Workplaces Feb", "template": "landing"})
        page = LandingPage.objects.get()
        self.assertRedirects(r, reverse("admin:hq_landing_edit", args=[page.pk]),
                             fetch_redirect_response=False)
        self.assertEqual(page.slug, "workplaces-feb")
        self.assertFalse(page.is_published)
        self.assertEqual(page.content[0]["type"], "hero")
        self.assertEqual(self.client.get(reverse("admin:hq_landing_edit", args=[page.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:hq_landing")).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:hq_landing_new")).status_code, 200)

    def test_editing_saves_words_items_and_publish(self):
        page = LandingPage.objects.create(name="Ad", slug="ad", template="landing",
                                          content=landing.starter_content("landing"))
        data = _edit_post(page, s0_headline="Tip for a cause", is_published="1",
                          s1_i0_title="", s1_i0_text="")  # emptying a card removes it
        before = len(page.content[1]["items"])
        self.client.post(reverse("admin:hq_landing_edit", args=[page.pk]), data)
        page.refresh_from_db()
        self.assertTrue(page.is_published)
        self.assertEqual(page.content[0]["headline"], "Tip for a cause")
        self.assertEqual(len(page.content[1]["items"]), before - 1)

    def test_move_remove_and_add_sections(self):
        page = LandingPage.objects.create(name="Ad", slug="ad", template="landing",
                                          content=landing.starter_content("landing"))
        url = reverse("admin:hq_landing_edit", args=[page.pk])
        first, second = page.content[1]["type"], page.content[2]["type"]
        # The hero cannot be moved or removed.
        self.client.post(url, _edit_post(page, move="0:down"))
        self.client.post(url, _edit_post(page, remove="0"))
        page.refresh_from_db()
        self.assertEqual(page.content[0]["type"], "hero")
        self.client.post(url, _edit_post(page, move="1:down"))
        page.refresh_from_db()
        self.assertEqual([page.content[1]["type"], page.content[2]["type"]], [second, first])
        n = len(page.content)
        self.client.post(url, _edit_post(page, remove="1"))
        page.refresh_from_db()
        self.assertEqual(len(page.content), n - 1)
        self.client.post(url, _edit_post(page, add="1", add_section="callout"))
        page.refresh_from_db()
        # Added above the closing call to action, which stays last.
        self.assertEqual(page.content[-2]["type"], "callout")
        self.assertEqual(page.content[-1]["type"], "cta")

    def test_renaming_a_live_page_leaves_a_redirect(self):
        page = LandingPage.objects.create(name="Ad", slug="old-ad", template="landing",
                                          is_published=True, content=landing.starter_content("landing"))
        self.client.post(reverse("admin:hq_landing_edit", args=[page.pk]), _edit_post(page, slug="new-ad"))
        page.refresh_from_db()
        self.assertEqual(page.slug, "new-ad")
        self.assertEqual(Redirect.objects.get(old_path="/old-ad/").new_path, "/new-ad/")

    def test_unsafe_button_addresses_are_dropped(self):
        self.assertEqual(landing.clean_url("javascript:alert(1)"), "")
        self.assertEqual(landing.clean_url("#join"), "#join")
        self.assertEqual(landing.clean_url("/pricing/"), "/pricing/")
        self.assertEqual(landing.clean_url("https://example.com/x"), "https://example.com/x")

    def test_duplicate_makes_a_draft_copy(self):
        page = LandingPage.objects.create(name="Ad", slug="ad", template="landing", is_published=True,
                                          content=landing.starter_content("landing"))
        self.client.post(reverse("admin:hq_landing_duplicate", args=[page.pk]))
        copy = LandingPage.objects.exclude(pk=page.pk).get()
        self.assertFalse(copy.is_published)
        self.assertEqual(copy.content, page.content)


class LandingPublicTests(TestCase):
    def setUp(self):
        self.page = LandingPage.objects.create(
            name="Workplaces", slug="workplaces", template="landing", is_published=True,
            content=landing.starter_content("landing"), meta_title="Footy tipping for workplaces")

    def test_published_page_renders_with_seo_and_faq_schema(self):
        r = self.client.get("/workplaces/")
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn("<title>Footy tipping for workplaces</title>", html)
        self.assertIn('"@type": "FAQPage"', html)
        self.assertIn('value="landing:workplaces"', html)  # sign-ups are attributed
        self.page.refresh_from_db()
        self.assertEqual(self.page.views, 1)

    def test_draft_is_a_404_for_the_public(self):
        self.page.is_published = False
        self.page.save()
        self.assertEqual(self.client.get("/workplaces/").status_code, 404)

    def test_body_text_is_escaped(self):
        html = str(landing.render_text("## Hi\n<script>x</script>\n\n- **a**\n- [b](/pricing/)"))
        self.assertNotIn("<script>", html)
        self.assertIn("<h3>Hi</h3>", html)
        self.assertIn("<strong>a</strong>", html)
        self.assertIn('<a href="/pricing/">b</a>', html)

    def test_sitemap_lists_only_indexable_published_pages(self):
        LandingPage.objects.create(name="Hidden", slug="hidden", is_published=True, robots_index=False,
                                   content=landing.starter_content("landing"))
        xml = self.client.get("/sitemap.xml").content.decode()
        self.assertIn("/workplaces/", xml)
        self.assertNotIn("/hidden/", xml)

    @override_settings(HOLDING_PAGE=True, **GATE_ON)
    def test_ad_clicks_get_through_the_coming_soon_gate(self):
        self.assertEqual(self.client.get("/workplaces/").status_code, 200)

    @override_settings(HOLDING_PAGE=True, HOLDING_LOCKDOWN=True, **GATE_ON)
    def test_ad_clicks_get_through_lockdown(self):
        self.assertEqual(self.client.get("/workplaces/").status_code, 200)


class LandingBriefTests(TestCase):
    """Ian's template brief, 8 Dec 2026."""

    def setUp(self):
        self.admin = User.objects.create_superuser(
            email="lpb@goodtip.test", password="Str0ng!pass", display_name="LPB")
        self.work = Audience.objects.get_or_create(slug="workplaces", defaults={"name": "Workplaces"})[0]

    def _page(self, slug="workplace-footy-tipping", template="landing", **kw):
        kw.setdefault("is_published", True)
        return LandingPage.objects.create(name=slug, slug=slug, template=template, audience=self.work,
                                          content=landing.starter_content(template), **kw)

    def test_every_template_renders_at_the_root(self):
        for key in landing.TEMPLATES:
            page = self._page(slug=f"t-{key}", template=key)
            r = self.client.get(f"/t-{key}/")
            self.assertEqual(r.status_code, 200, key)
            html = r.content.decode()
            self.assertIn('"@type": "BreadcrumbList"', html, key)
            self.assertIn("data-lp-hero", html, key)
            self.assertIn("lp-close", html, key)
            self.assertNotIn("—", html.split("<main", 1)[-1].split("</main>", 1)[0], key)
            page.delete()

    def test_a_slug_never_takes_over_a_site_page(self):
        self.assertTrue(slug_taken_by_site("pricing"))
        self.assertFalse(slug_taken_by_site("workplace-footy-tipping"))
        self.assertNotEqual(LandingPage.unique_slug("pricing"), "pricing")
        self.assertEqual(self.client.get("/pricing/").resolver_match.url_name != "landing_page", True)

    def test_old_go_address_is_a_permanent_redirect(self):
        self._page()
        r = self.client.get("/go/workplace-footy-tipping/")
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r["Location"], "/workplace-footy-tipping/")

    def test_audience_hub_lists_only_live_pages(self):
        self._page()
        self._page(slug="draft-one", is_published=False)
        html = self.client.get("/footy-tipping/workplaces/").content.decode()
        self.assertIn("/workplace-footy-tipping/", html)
        self.assertNotIn("/draft-one/", html)
        self.assertEqual(self.client.get("/footy-tipping/").status_code, 200)
        self.assertEqual(self.client.get("/footy-tipping/nobody/").status_code, 404)

    def test_footer_lists_pages_marked_for_it(self):
        self._page(show_in_footer=True)
        html = self.client.get("/workplace-footy-tipping/").content.decode()
        self.assertIn("Footy tipping", html.split("<footer", 1)[-1])

    def test_pdf_request_records_the_lead_and_returns_the_link(self):
        page = self._page(slug="ultimate", template="ultimate")
        page.content = [*page.content[:-1], {**landing.blank_section("pdf"), "file": "landing/files/x.pdf"}, page.content[-1]]
        page.save()
        r = self.client.post("/landing-pdf/ultimate/", {"email": "Boss@Work.com.au", "utm_source": "google"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        lead = LandingLead.objects.get()
        self.assertEqual((lead.email, lead.utm), ("boss@work.com.au", {"utm_source": "google"}))
        self.assertEqual(self.client.post("/landing-pdf/ultimate/", {"email": "nope"}).status_code, 400)

    def test_checks_follow_the_brief(self):
        page = self._page(primary_keyword="workplace footy tipping")
        rows = {c["text"].split(" ")[0]: c["ok"] for c in landing.checks(page)}
        self.assertTrue(any(not c["ok"] for c in landing.checks(LandingPage(content=[], primary_keyword=""))))
        self.assertIn("The", rows)

    def test_build_from_a_story_redirects_its_address_on_publish(self):
        sign_in_to_hq(self.client, self.admin)
        story = NewsPost.objects.create(title="What is footy tipping?", slug="what-is-footy-tipping",
                                        body="<p>Pick the winners.</p>", is_published=False)
        self.client.post(reverse("admin:hq_landing_new"), {"template": "guide", "story": story.pk, "name": ""})
        page = LandingPage.objects.get()
        self.assertEqual(page.slug, "what-is-footy-tipping")
        self.assertEqual(page.redirect_from, story.get_absolute_url())
        self.client.post(reverse("admin:hq_landing_toggle", args=[page.pk]))
        self.assertEqual(Redirect.objects.get(old_path=story.get_absolute_url()).new_path, "/what-is-footy-tipping/")

    def test_hq_screens_open(self):
        sign_in_to_hq(self.client, self.admin)
        page = self._page()
        for name, args in (("hq_landing", []), ("hq_landing_new", []), ("hq_landing_audiences", []),
                           ("hq_landing_edit", [page.pk]), ("hq_seo", [])):
            self.assertEqual(self.client.get(reverse(f"admin:{name}", args=args)).status_code, 200, name)

    @override_settings(HOLDING_PAGE=True, **GATE_ON)
    def test_root_pages_and_hubs_get_through_the_gate(self):
        self._page()
        self.assertEqual(self.client.get("/workplace-footy-tipping/").status_code, 200)
        self.assertEqual(self.client.get("/footy-tipping/workplaces/").status_code, 200)
