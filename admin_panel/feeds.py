"""The news RSS feed, /news/feed/ (Ian, 17 Dec 2026).

The same stories, in the same order, as the news list and the sitemap: live
(NewsPost.live, so nothing scheduled shows early) and indexable (a story an
admin has set to noindex, or pointed elsewhere with a canonical, is not
announced here either). Addresses come from goodtip.canonical, so a feed
reader and Google see the address the page itself claims.
"""
from django.contrib.syndication.views import Feed
from django.utils.feedgenerator import Rss201rev2Feed
from django.utils.html import strip_tags

from goodtip.canonical import canonical_url

from .models import NewsPost

FEED_SIZE = 50


class NewsFeed(Feed):
    feed_type = Rss201rev2Feed
    title = "Good Tip news"
    description = "Footy tipping news and stories from Good Tip, the tipping comp that gives to charity."

    def __call__(self, request, *args, **kwargs):
        self._request = request
        return super().__call__(request, *args, **kwargs)

    def link(self):
        return canonical_url(self._request, "/news/")

    def feed_url(self):
        return canonical_url(self._request, "/news/feed/")

    def items(self):
        return [p for p in NewsPost.live.all()[: FEED_SIZE * 2] if p.is_indexable][:FEED_SIZE]

    def item_title(self, item):
        return item.title

    def item_description(self, item):
        text = item.meta_description or item.excerpt or strip_tags(item.body or "")
        return text.strip()[:400]

    def item_link(self, item):
        return canonical_url(self._request, item.get_absolute_url())

    def item_guid(self, item):
        return self.item_link(item)

    item_guid_is_permalink = True

    def item_pubdate(self, item):
        return item.published_at

    def item_updateddate(self, item):
        return item.updated_at

    def item_categories(self, item):
        return list(item.tag_labels)


def news_feed(request):
    """A fresh feed object per request: NewsFeed keeps the request on itself
    to build absolute addresses, and one shared instance would hand one
    request's host to another's feed under a threaded server."""
    return NewsFeed()(request)
