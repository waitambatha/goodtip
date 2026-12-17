"""One address per page, written the same way everywhere it is written.

Ian (17 Dec 2026): "Absolute self-canonicals on /news/, filter, paginated and
landing pages, matching the sitemap URLs exactly." Three places say a page's
address — the <link rel="canonical"> in its head, its og:url, and its <loc> in
the sitemap — and they agree only if they are built by the same code. This is
that code.

THE ORIGIN. Taken off the request rather than off a setting, the same choice
goodtip/sitemaps.py makes: staging writes staging addresses and production
writes production ones with nothing in either .env to get wrong. Two
normalisations on top: www. is dropped (www.goodtip.com.au 301s to the bare
host, so the bare host is the real address), and any goodtip.com.au host is
https whatever scheme the request arrived on.

THE QUERY. Dropped, except where a page says otherwise. A default canonical
that kept the query would make ?utm_source=... a page of its own. The news
list is the one page whose query IS the page (?code= filters, ?page= pages);
it passes its own canonical, built by admin_panel.news_deck.news_index_path,
which the sitemap uses too.
"""

#: While the coming-soon page stands in for the home page, the request's path
#: is rewritten to it (goodtip.staging_gate) and /coming-soon/ is reachable
#: directly as well. Either way the page is the home page's stand-in, so its
#: address is "/".
HOLDING_HOME_PATH = "/coming-soon/"


def canonical_origin(request) -> str:
    host = request.get_host().lower()
    if host.startswith("www."):
        host = host[4:]
    bare = host.split(":")[0]
    scheme = "https" if (request.is_secure() or bare == "goodtip.com.au" or bare.endswith(".goodtip.com.au")) else request.scheme
    return f"{scheme}://{host}"


def canonical_path(request) -> str:
    path = getattr(request, "canonical_path", None) or request.path
    if path == HOLDING_HOME_PATH:
        return "/"
    return path


def canonical_url(request, path: str | None = None) -> str:
    """Absolute canonical address. `path` may carry a query string."""
    return canonical_origin(request) + (path if path is not None else canonical_path(request))
