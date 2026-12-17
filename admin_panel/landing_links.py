"""Links from stories to landing pages, live only once the page is (Ian,
17 Dec 2026): "Those in-text and read-more links need to be plain a href
links, shown only once the page is live."

A story can be written, and published, before the landing page it points at.
Until that page is published its address is a 404, and a link to a 404 is a
broken link to a crawler and a dead end to a reader. So when a story is
served, every <a> whose address is one of OUR landing pages is checked: a
published page keeps its link exactly as written (a plain <a href>, nothing
added), an unpublished one has the <a> taken off and its words left standing
in the sentence. Publishing the page brings every link to it back at once,
because nothing was changed in the story itself; this happens on the way out.

What counts as one of our landing pages: an address on this site (relative,
or on goodtip.com.au / www. / staging.) that is either at the root and
answered by the landing-page catch-all (/footy-tipping-app/), or the old
/go/<slug>/ form, which 301s to the root one. Links anywhere else are left
alone.
"""
import re
from urllib.parse import urlsplit

_A_RE = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.IGNORECASE | re.DOTALL)
_HREF_RE = re.compile(r"""\bhref\s*=\s*(["'])(.*?)\1""", re.IGNORECASE | re.DOTALL)
_OUR_HOSTS = {"goodtip.com.au", "www.goodtip.com.au", "staging.goodtip.com.au", "gradient.goodtip.com.au"}
_GO_RE = re.compile(r"^/go/([a-z0-9][a-z0-9-]*)/?$")


def landing_slug(href: str) -> str | None:
    """The landing-page slug `href` points at, or None if it is not one."""
    from django.urls import Resolver404, resolve

    parts = urlsplit(href.strip())
    if parts.scheme not in ("", "http", "https"):
        return None
    if parts.netloc and parts.netloc.lower().split(":")[0] not in _OUR_HOSTS:
        return None
    path = parts.path or ""
    if not path.startswith("/"):
        return None
    m = _GO_RE.match(path)
    if m:
        return m.group(1)
    if not path.endswith("/"):
        path += "/"
    try:
        match = resolve(path)
    except Resolver404:
        return None
    if match.url_name != "landing_page":
        return None
    return match.kwargs.get("slug")


def unlink_unpublished_landings(html: str) -> str:
    if not html or "<a" not in html.lower():
        return html
    from .models import LandingPage

    live = None

    def fix(m):
        nonlocal live
        href = _HREF_RE.search(m.group(1))
        if not href:
            return m.group(0)
        slug = landing_slug(href.group(2))
        if slug is None:
            return m.group(0)
        if live is None:
            live = set(LandingPage.objects.filter(is_published=True).values_list("slug", flat=True))
        return m.group(0) if slug in live else m.group(2)

    return _A_RE.sub(fix, html)
