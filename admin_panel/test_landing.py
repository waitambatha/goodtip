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
from goodtip.testing import temp_media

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
            if f in ("image", "flip", "daytime"):
                continue
            data[f"s{i}_{f}"] = s.get(f, "")
        for n, it in enumerate(s.get("items") or []):
            data[f"s{i}_i{n}_title"] = it["title"]
            data[f"s{i}_i{n}_text"] = it["text"]
    data.update(extra)
    return data


class LandingAdminTests(TestCase):
    def setUp(self):
        LandingPage.objects.all().delete()  # the page-map drafts seeded by migration 0018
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

    def test_save_returns_to_the_same_tab_and_section(self):
        page = LandingPage.objects.create(name="Ad", slug="ad", template="landing",
                                          content=landing.starter_content("landing"))
        url = reverse("admin:hq_landing_edit", args=[page.pk])
        r = self.client.post(url, _edit_post(page, tab="seo"))
        self.assertTrue(r["Location"].endswith("#seo"))
        r = self.client.post(url, _edit_post(page, tab="sections", sec="2"))
        self.assertTrue(r["Location"].endswith("#s2"))
        r = self.client.post(url, _edit_post(page, move="2:up", tab="sections", sec="2"))
        self.assertTrue(r["Location"].endswith("#s1"))
        r = self.client.post(url, _edit_post(page, tab="nonsense"))
        self.assertTrue(r["Location"].endswith("#page"))
        html = self.client.get(url).content.decode()
        self.assertIn('data-lpe-pick="1"', html)
        self.assertEqual(html.count("<form"), html.count("</form>"))

    def test_preview_draws_unsaved_words_and_saves_nothing(self):
        page = LandingPage.objects.create(name="Ad", slug="ad", template="landing",
                                          content=landing.starter_content("landing"))
        url = reverse("admin:hq_landing_preview", args=[page.pk])
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertIn('data-lp-i="2"', r.content.decode())
        r = self.client.post(url, _edit_post(page, s0_headline="Never saved headline"))
        self.assertEqual(r.status_code, 200)
        self.assertIn("Never saved headline", r.content.decode())
        self.assertEqual(r["X-Robots-Tag"], "noindex")
        page.refresh_from_db()
        self.assertNotEqual(page.content[0].get("headline"), "Never saved headline")
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_list_and_editor_carry_the_preview(self):
        page = LandingPage.objects.create(name="Ad", slug="ad", template="landing",
                                          content=landing.starter_content("landing"))
        preview = reverse("admin:hq_landing_preview", args=[page.pk])
        html = self.client.get(reverse("admin:hq_landing")).content.decode()
        self.assertIn(f'data-lpl-preview data-src="{preview}"', html)
        self.assertIn('data-gx-pane="preview"', html)
        self.assertIn("Open in new tab", html)
        html = self.client.get(reverse("admin:hq_landing_edit", args=[page.pk])).content.decode()
        self.assertIn(f'data-lpv-src="{preview}" data-lpv-form="[data-lpe-form]"', html)
        self.assertIn('data-gx-tab="preview"', html)
        self.assertEqual(html.count("<form"), html.count("</form>"))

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
        LandingPage.objects.all().delete()  # the page-map drafts seeded by migration 0018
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


@override_settings(MEDIA_ROOT=temp_media())
class LandingBriefFollowUpTests(TestCase):
    """The rest of the brief (10 Dec 2026)."""

    def setUp(self):
        LandingPage.objects.all().delete()  # the page-map drafts seeded by migration 0018
        self.admin = User.objects.create_superuser(
            email="lpc@goodtip.test", password="Str0ng!pass", display_name="LPC")
        self.work = Audience.objects.get_or_create(slug="workplaces", defaults={"name": "Workplaces"})[0]

    def test_no_splash_loader_on_landing_pages(self):
        LandingPage.objects.create(name="a", slug="a-page", is_published=True, content=landing.starter_content("landing"))
        html = self.client.get("/a-page/").content.decode()
        self.assertNotIn('id="loader"', html)
        self.assertIn("fonts.googleapis.com/css2?family=Archivo+Black", html.split("</head>")[0])
        self.assertIn('id="loader"', self.client.get("/").content.decode())

    def test_workplace_pages_carry_the_founding_line(self):
        content = landing.starter_content("landing")
        for s in content:
            if s["type"] == "midcta":
                s["text"] = "One line."
        LandingPage.objects.create(name="w", slug="w-page", audience=self.work, is_published=True, content=content)
        self.assertIn(landing.FOUNDING_LINE, self.client.get("/w-page/").content.decode())

    def test_uploaded_jpg_gets_a_webp_beside_it(self):
        from io import BytesIO

        from django.core.files.storage import default_storage
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        from . import landing_views

        buf = BytesIO()
        Image.new("RGB", (2000, 1000), "green").save(buf, "JPEG")
        name = landing_views._save_file(SimpleUploadedFile("hero.jpg", buf.getvalue(), "image/jpeg"), "image")
        self.assertTrue(name.startswith("landing/img/"))
        self.assertTrue(default_storage.exists(landing_views.webp_name(name)))
        with default_storage.open(landing_views.webp_name(name)) as f, Image.open(f) as im:
            self.assertEqual((im.format, im.width), ("WEBP", 1600))
        self.assertTrue(landing_views.webp_url(name).endswith(".webp"))
        self.assertEqual(landing_views.webp_url("landing/old.jpg"), "")

    def test_publishing_a_rebuilt_story_retires_it_and_relinks_others(self):
        sign_in_to_hq(self.client, self.admin)
        story = NewsPost.objects.create(title="Footy tipping app", slug="footy-tipping-app", body="<p>x</p>",
                                        is_published=True)
        other = NewsPost.objects.create(title="Other", slug="other", is_published=True,
                                        body='<p><a href="/news/footy-tipping-app/">app</a> and '
                                             '<a href="https://goodtip.com.au/news/footy-tipping-app">app</a></p>')
        page = LandingPage.objects.create(name="App", slug="footy-tipping-app", redirect_from="/news/footy-tipping-app/",
                                          content=landing.starter_content("landing"))
        self.client.post(reverse("admin:hq_landing_toggle", args=[page.pk]))
        story.refresh_from_db()
        other.refresh_from_db()
        self.assertFalse(story.is_published)
        self.assertNotIn("/news/footy-tipping-app", other.body)
        self.assertEqual(other.body.count("/footy-tipping-app/"), 2)
        r = self.client.get("/news/footy-tipping-app/")
        self.client.logout()
        r = self.client.get("/news/footy-tipping-app/")
        self.assertEqual((r.status_code, r["Location"]), (301, "/footy-tipping-app/"))

    def test_migration_moves_the_three_drafts_once(self):
        import importlib

        from django.apps import apps

        mod = importlib.import_module("admin_panel.migrations.0017_move_news_drafts")
        NewsPost.objects.create(title="Workplace footy tipping", slug="workplace-footy-tipping",
                                body="<p>Run it at work.</p>", is_published=True)
        mod.move(apps, None)
        mod.move(apps, None)
        page = LandingPage.objects.get()
        self.assertEqual((page.slug, page.template, page.audience, page.is_published, page.redirect_from),
                         ("workplace-footy-tipping", "landing", self.work, False, "/news/workplace-footy-tipping/"))
        self.assertIn("Run it at work.", page.content[1]["html"])

    def test_daytime_band_is_a_tick_box(self):
        page = LandingPage.objects.create(name="d", slug="d-page", is_published=True,
                                          content=landing.starter_content("landing"))
        i = next(n for n, s in enumerate(page.content) if s["type"] == "midcta")
        sign_in_to_hq(self.client, self.admin)
        self.client.post(reverse("admin:hq_landing_edit", args=[page.pk]), _edit_post(page, **{f"s{i}_daytime": "1"}))
        page.refresh_from_db()
        self.assertIs(page.content[i]["daytime"], True)
        self.assertIn("lp-glow is-day", self.client.get("/d-page/").content.decode())


class ImportedStoryContentsTests(TestCase):
    def test_imported_h2s_become_the_guide_contents(self):
        content = landing.starter_content("guide")
        body = landing.blank_section("html")
        body["html"] = "<h2>How it works</h2><p>a</p><h2>How it works</h2><h2 id='x'>Kept</h2>"
        LandingPage.objects.create(name="g", slug="g-page", template="guide", is_published=True,
                                   content=[content[0], body, content[-1]])
        html = self.client.get("/g-page/").content.decode()
        self.assertIn('<h2 id="how-it-works">', html)
        self.assertIn('<h2 id="how-it-works-2">', html)
        self.assertIn('href="#how-it-works-2"', html)


class LandingShareTagsTests(TestCase):
    @override_settings(ALLOWED_HOSTS=["www.goodtip.com.au", "goodtip.com.au", "testserver"])
    def test_canonical_and_share_card(self):
        content = landing.starter_content("landing")
        content[0]["image"] = "/static/img/x.png"
        LandingPage.objects.create(name="s", slug="s-page", is_published=True, content=content,
                                   meta_title="Share me")
        html = self.client.get("/s-page/", HTTP_HOST="goodtip.com.au", secure=True).content.decode()
        self.assertEqual(html.count('rel="canonical"'), 1)
        self.assertIn('<link rel="canonical" href="https://goodtip.com.au/s-page/">', html)
        self.assertIn('property="og:image" content="https://goodtip.com.au/static/img/x.png"', html)
        self.assertIn('name="twitter:card" content="summary_large_image"', html)


class StickyBarTests(TestCase):
    def test_sticky_bar_is_always_join_and_not_hidden_for_good(self):
        LandingPage.objects.create(name="u", slug="u-page", template="ultimate", is_published=True,
                                   content=landing.starter_content("ultimate"))
        html = self.client.get("/u-page/").content.decode()
        bar = html.split("data-lp-sticky", 1)[1].split("</div>", 1)[0]
        self.assertNotIn(" hidden>", bar[:40])
        self.assertIn("Join the waiting list", bar)


class PageMapDraftsTests(TestCase):
    """Migration 0018: every page in Ian's page map exists as an editable draft."""

    def test_drafts_are_unpublished_pass_the_checks_and_are_not_doubled(self):
        import importlib

        from django.apps import apps

        mod = importlib.import_module("admin_panel.migrations.0018_page_map_drafts")
        mod.make(apps, None)  # already ran with the migrations; a second run adds nothing
        pages = LandingPage.objects.filter(slug__in=[p["slug"] for p in mod.PAGES])
        self.assertEqual(pages.count(), len(mod.PAGES))
        for page in pages:
            self.assertFalse(page.is_published, page.slug)
            self.assertNotIn("phase", page.name.lower(), page.slug)
            self.assertLessEqual(len(page.meta_title), 60, page.slug)
            self.assertTrue(70 <= len(page.meta_description) <= 155, page.slug)
            self.assertEqual(page.content[0]["type"], "hero", page.slug)

    def test_a_draft_is_not_reachable_by_the_public(self):
        r = self.client.get("/afl-tipping/")
        self.assertEqual(r.status_code, 404)

    def test_a_document_link_opens_the_editor_by_address(self):
        admin = User.objects.create_superuser(
            email="pm@goodtip.test", password="Str0ng!pass", display_name="PM")
        sign_in_to_hq(self.client, admin)
        page = LandingPage.objects.get(slug="afl-tipping")
        r = self.client.get(reverse("admin:hq_landing_open", args=["afl-tipping"]))
        self.assertRedirects(r, reverse("admin:hq_landing_edit", args=[page.pk]))
        r = self.client.get(f"/afl-tipping/")
        self.assertEqual(r.status_code, 200)  # an admin sees the draft as a preview
