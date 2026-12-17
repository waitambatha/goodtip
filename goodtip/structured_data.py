"""JSON-LD for the pages Google reads it on (Ian, 17 Dec 2026).

  * WebSite on the home page: name "Good Tip", alternateName "GoodTip" — the
    brand is written both ways and this tells Google they are one name.
  * NewsArticle on every story: headline, image, datePublished and
    dateModified with their timezone, author, publisher.

Each function returns a string ready to sit inside
<script type="application/ld+json">. json.dumps does the quoting; the one
thing it does not do is stop a "</script>" inside a headline from closing the
tag early, so "</" is escaped as "<\\/", which JSON reads as the same text.

AUTHOR. Stories have no author of their own yet; until they do, the author is
the organisation, which Google accepts ("Organization" is a valid author type)
and which is true. A per-story author is a new column on NewsPost, and news
posts are copied between live and staging by sysadmin's sync_newsposts, so
that column has to exist on both databases first: it goes in with the next
release to live, not before.
"""
import json

from django.templatetags.static import static
from django.utils import timezone
from django.utils.safestring import mark_safe

from goodtip.canonical import canonical_origin

SITE_NAME = "Good Tip"
SITE_ALT_NAME = "GoodTip"


def _dump(data) -> str:
    return mark_safe(json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))


def _stamp(dt):
    """ISO 8601 with the offset, in the site's own timezone."""
    if dt is None:
        return None
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt)
    return timezone.localtime(dt).isoformat(timespec="seconds")


def organisation(request) -> dict:
    origin = canonical_origin(request)
    return {
        "@type": "Organization",
        "name": SITE_NAME,
        "alternateName": SITE_ALT_NAME,
        "url": origin + "/",
        "logo": {"@type": "ImageObject", "url": origin + static("img/goodtip-logo.png")},
    }


def website(request) -> str:
    origin = canonical_origin(request)
    return _dump({
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": SITE_NAME,
        "alternateName": SITE_ALT_NAME,
        "url": origin + "/",
        "publisher": organisation(request),
    })


def news_article(request, post, *, url: str, image_url: str = "") -> str:
    data = {
        "@context": "https://schema.org",
        "@type": "NewsArticle",
        "mainEntityOfPage": {"@type": "WebPage", "@id": url},
        "url": url,
        # Google truncates past 110 characters; say it whole anyway when it is
        # longer — the visible headline is the same text, and a cut one reads
        # as a different title.
        "headline": post.title,
        "datePublished": _stamp(post.published_at),
        "dateModified": _stamp(post.updated_at or post.published_at),
        "author": [{"@type": "Organization", "name": SITE_NAME, "url": canonical_origin(request) + "/"}],
        "publisher": organisation(request),
        "inLanguage": "en-AU",
    }
    if image_url:
        data["image"] = [image_url]
    desc = (post.meta_description or post.excerpt or "").strip()
    if desc:
        data["description"] = desc[:300]
    labels = list(getattr(post, "tag_labels", []) or [])
    if labels:
        data["articleSection"] = labels[0]
        data["keywords"] = ", ".join(labels)
    return _dump(data)
