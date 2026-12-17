"""Ian's indexing list (17 Dec 2026): canonicals, structured data, the news
pages, the feed, the sitemap behind the trailer, real 404s, and links to
landing pages that are not live yet."""
import json
import re
from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from admin_panel.models import LandingPage, NewsPost
from admin_panel.news_deck import NEWS_PAGE_STORIES

LIVE = dict(ALLOWED_HOSTS=["goodtip.com.au", "www.goodtip.com.au", "testserver"])
LOCKDOWN = dict(HOLDING_LOCKDOWN=True, STAGING_GATE=True, HOLDING_PAGE=True, STAGING_GATE_USERS="team:Team-Pass-1234")


def _canonicals(html):
    from html import unescape

    return [unescape(u) for u in re.findall(r'<link rel="canonical" href="([^"]+)">', html)]


def _schemas(html):
    return [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)]


def _posts(n, tag="AFL"):
    now = timezone.now()
    for i in range(n):
        NewsPost.objects.create(
            title=f"Story {i}", slug=f"story-{i}", tag=tag, tags=[tag], is_published=True,
            published_at=now - timedelta(hours=i), body="<p>Words.</p>",
        )


@override_settings(**LIVE)
class CanonicalTests(TestCase):
    def test_a_page_is_its_own_canonical_on_the_bare_https_host(self):
        html = self.client.get("/pricing/?utm_source=ad", HTTP_HOST="goodtip.com.au").content.decode()
        self.assertEqual(_canonicals(html), ["https://goodtip.com.au/pricing/"])
        self.assertIn('<meta property="og:url" content="https://goodtip.com.au/pricing/">', html)

    def test_site_name_is_good_tip(self):
        html = self.client.get("/pricing/", HTTP_HOST="goodtip.com.au").content.decode()
        self.assertIn('<meta property="og:site_name" content="Good Tip">', html)

    def test_news_list_filter_and_page_each_canonical_to_themselves(self):
        _posts(NEWS_PAGE_STORIES + 1)
        for url in ("/news/", "/news/?code=AFL", "/news/?page=2", "/news/?code=AFL&page=2"):
            html = self.client.get(url, HTTP_HOST="goodtip.com.au").content.decode()
            self.assertEqual(_canonicals(html), ["https://goodtip.com.au" + url], url)

    def test_page_one_written_out_is_page_one(self):
        _posts(2)
        html = self.client.get("/news/?page=1&utm_x=1", HTTP_HOST="goodtip.com.au").content.decode()
        self.assertEqual(_canonicals(html), ["https://goodtip.com.au/news/"])

    def test_a_page_past_the_end_is_a_404(self):
        _posts(2)
        self.assertEqual(self.client.get("/news/?page=2").status_code, 404)
        self.assertEqual(self.client.get("/news/?page=x").status_code, 404)

    def test_older_stories_are_a_plain_link(self):
        _posts(NEWS_PAGE_STORIES + 1)
        html = self.client.get("/news/").content.decode()
        self.assertIn('href="/news/?page=2#stories"', html)

    def test_sitemap_lists_the_same_addresses(self):
        _posts(NEWS_PAGE_STORIES + 1)
        xml = self.client.get("/sitemap.xml", HTTP_HOST="goodtip.com.au", secure=True).content.decode()
        for url in ("/news/", "/news/?code=AFL", "/news/?page=2", "/news/?code=AFL&amp;page=2"):
            self.assertIn(f"<loc>https://goodtip.com.au{url}</loc>", xml)
        self.assertNotIn("/coming-soon/", xml)


@override_settings(**LIVE)
class StructuredDataTests(TestCase):
    def test_home_says_website_good_tip_also_goodtip(self):
        html = self.client.get("/", HTTP_HOST="goodtip.com.au").content.decode()
        site = [s for s in _schemas(html) if s.get("@type") == "WebSite"]
        self.assertEqual(len(site), 1)
        self.assertEqual((site[0]["name"], site[0]["alternateName"]), ("Good Tip", "GoodTip"))

    def test_a_story_is_a_news_article_with_dates_and_offsets(self):
        _posts(1)
        html = self.client.get("/news/story-0/", HTTP_HOST="goodtip.com.au").content.decode()
        art = [s for s in _schemas(html) if s.get("@type") == "NewsArticle"]
        self.assertEqual(len(art), 1)
        a = art[0]
        self.assertEqual(a["headline"], "Story 0")
        self.assertRegex(a["datePublished"], r"[+-]\d\d:\d\d$")
        self.assertRegex(a["dateModified"], r"[+-]\d\d:\d\d$")
        self.assertEqual(a["author"][0]["name"], "Good Tip")
        self.assertEqual(a["url"], "https://goodtip.com.au/news/story-0/")
        self.assertEqual(_canonicals(html), ["https://goodtip.com.au/news/story-0/"])
        self.assertIn('<meta property="og:site_name" content="Good Tip">', html)

    def test_a_headline_cannot_close_the_script(self):
        NewsPost.objects.create(title="A </script> B", slug="x", is_published=True, published_at=timezone.now())
        html = self.client.get("/news/x/").content.decode()
        self.assertNotIn("A </script>", html)


class FeedTests(TestCase):
    def test_the_feed_lists_live_stories(self):
        _posts(2)
        NewsPost.objects.create(title="Queued", slug="queued", is_published=True,
                                published_at=timezone.now() + timedelta(days=1))
        r = self.client.get("/news/feed/")
        self.assertEqual(r.status_code, 200)
        body = r.content.decode()
        self.assertIn("<rss", body)
        self.assertIn("/news/story-0/", body)
        self.assertNotIn("queued", body)


@override_settings(**LOCKDOWN)
class BehindTheTrailerTests(TestCase):
    def setUp(self):
        cache.delete("landing:live-slugs")

    def test_sitemap_and_feed_get_through(self):
        self.assertEqual(self.client.get("/sitemap.xml").status_code, 200)
        self.assertEqual(self.client.get("/news/feed/").status_code, 200)
        self.assertEqual(self.client.get("/robots.txt").status_code, 200)

    def test_sitemap_lists_only_what_is_public(self):
        xml = self.client.get("/sitemap.xml").content.decode()
        self.assertIn("/news/</loc>", xml)
        self.assertIn("/pricing/</loc>", xml)
        self.assertNotIn("/how-it-works/", xml)
        self.assertNotIn("/wall/", xml)

    def test_a_missing_address_is_a_real_404(self):
        r = self.client.get("/no-such-page-anywhere/")
        self.assertEqual(r.status_code, 404)
        self.assertNotIn("Page not found at", r.content.decode())
        self.assertEqual(self.client.get("/news/no-such-story/").status_code, 404)
        self.assertEqual(self.client.get("/a/b/c/").status_code, 404)

    def test_a_real_private_page_still_goes_to_the_trailer(self):
        r = self.client.get("/dashboard/")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r["Location"].startswith("/coming-soon/"))


class LandingLinkTests(TestCase):
    def _story(self, body):
        return NewsPost.objects.create(title="T", slug="t", is_published=True,
                                       published_at=timezone.now(), body=body)

    def test_a_link_to_a_page_not_yet_live_is_words_only(self):
        LandingPage.objects.create(slug="footy-tipping-app", name="H", is_published=False)
        self._story('<p>Try <a href="/footy-tipping-app/">our app</a> today.</p>')
        html = self.client.get("/news/t/").content.decode()
        self.assertIn("Try our app today.", html)
        self.assertNotIn('href="/footy-tipping-app/"', html)

    def test_once_live_the_link_is_a_plain_link(self):
        LandingPage.objects.create(slug="footy-tipping-app", name="H", is_published=True)
        self._story('<p>Try <a href="https://goodtip.com.au/footy-tipping-app/">our app</a>.</p>')
        html = self.client.get("/news/t/").content.decode()
        self.assertIn('<a href="https://goodtip.com.au/footy-tipping-app/">our app</a>', html)

    def test_other_links_are_untouched(self):
        self._story('<p><a href="/pricing/">Pricing</a> and <a href="https://afl.com.au/x/">AFL</a></p>')
        html = self.client.get("/news/t/").content.decode()
        self.assertIn('<a href="/pricing/">Pricing</a>', html)
        self.assertIn('<a href="https://afl.com.au/x/">AFL</a>', html)
