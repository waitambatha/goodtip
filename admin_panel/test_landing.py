"""Landing pages: made from a template in HQ, edited, published at /go/.

The round trip an admin actually takes, plus the two things that would cost
money if they broke: a published page must be reachable by an ad click while
the site is in coming-soon mode, and a draft must not be reachable at all.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from . import landing
from .models import LandingPage, Redirect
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
                             {"name": "Workplaces Feb", "template": "audience"})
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
        page = LandingPage.objects.create(name="Ad", slug="ad", template="campaign",
                                          content=landing.starter_content("campaign"))
        data = _edit_post(page, s0_headline="Tip for a cause", is_published="1",
                          s1_i0_title="", s1_i0_text="")  # emptying a card removes it
        before = len(page.content[1]["items"])
        self.client.post(reverse("admin:hq_landing_edit", args=[page.pk]), data)
        page.refresh_from_db()
        self.assertTrue(page.is_published)
        self.assertEqual(page.content[0]["headline"], "Tip for a cause")
        self.assertEqual(len(page.content[1]["items"]), before - 1)

    def test_move_remove_and_add_sections(self):
        page = LandingPage.objects.create(name="Ad", slug="ad", template="campaign",
                                          content=landing.starter_content("campaign"))
        url = reverse("admin:hq_landing_edit", args=[page.pk])
        first, second = page.content[1]["type"], page.content[2]["type"]
        self.client.post(url, _edit_post(page, move="1:down"))
        page.refresh_from_db()
        self.assertEqual([page.content[1]["type"], page.content[2]["type"]], [second, first])
        n = len(page.content)
        self.client.post(url, _edit_post(page, remove="1"))
        page.refresh_from_db()
        self.assertEqual(len(page.content), n - 1)
        self.client.post(url, _edit_post(page, add="1", add_section="story"))
        page.refresh_from_db()
        self.assertEqual(page.content[-1]["type"], "story")

    def test_renaming_a_live_page_leaves_a_redirect(self):
        page = LandingPage.objects.create(name="Ad", slug="old-ad", template="campaign",
                                          is_published=True, content=landing.starter_content("campaign"))
        self.client.post(reverse("admin:hq_landing_edit", args=[page.pk]), _edit_post(page, slug="new-ad"))
        page.refresh_from_db()
        self.assertEqual(page.slug, "new-ad")
        self.assertEqual(Redirect.objects.get(old_path="/go/old-ad/").new_path, "/go/new-ad/")

    def test_unsafe_button_addresses_are_dropped(self):
        self.assertEqual(landing.clean_url("javascript:alert(1)"), "")
        self.assertEqual(landing.clean_url("#join"), "#join")
        self.assertEqual(landing.clean_url("/pricing/"), "/pricing/")
        self.assertEqual(landing.clean_url("https://example.com/x"), "https://example.com/x")

    def test_duplicate_makes_a_draft_copy(self):
        page = LandingPage.objects.create(name="Ad", slug="ad", template="campaign", is_published=True,
                                          content=landing.starter_content("campaign"))
        self.client.post(reverse("admin:hq_landing_duplicate", args=[page.pk]))
        copy = LandingPage.objects.exclude(pk=page.pk).get()
        self.assertFalse(copy.is_published)
        self.assertEqual(copy.content, page.content)


class LandingPublicTests(TestCase):
    def setUp(self):
        self.page = LandingPage.objects.create(
            name="Workplaces", slug="workplaces", template="audience", is_published=True,
            content=landing.starter_content("audience"), meta_title="Footy tipping for workplaces")

    def test_published_page_renders_with_seo_and_faq_schema(self):
        r = self.client.get("/go/workplaces/")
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
        self.assertEqual(self.client.get("/go/workplaces/").status_code, 404)

    def test_body_text_is_escaped(self):
        html = str(landing.render_text("## Hi\n<script>x</script>\n\n- **a**\n- [b](/pricing/)"))
        self.assertNotIn("<script>", html)
        self.assertIn("<h2>Hi</h2>", html)
        self.assertIn("<strong>a</strong>", html)
        self.assertIn('<a href="/pricing/">b</a>', html)

    def test_sitemap_lists_only_indexable_published_pages(self):
        LandingPage.objects.create(name="Hidden", slug="hidden", is_published=True, robots_index=False,
                                   content=landing.starter_content("campaign"))
        xml = self.client.get("/sitemap.xml").content.decode()
        self.assertIn("/go/workplaces/", xml)
        self.assertNotIn("/go/hidden/", xml)

    @override_settings(HOLDING_PAGE=True, **GATE_ON)
    def test_ad_clicks_get_through_the_coming_soon_gate(self):
        self.assertEqual(self.client.get("/go/workplaces/").status_code, 200)

    @override_settings(HOLDING_PAGE=True, HOLDING_LOCKDOWN=True, **GATE_ON)
    def test_ad_clicks_get_through_lockdown(self):
        self.assertEqual(self.client.get("/go/workplaces/").status_code, 200)
