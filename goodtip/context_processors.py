"""Template context that is not tied to any one view."""

from django.conf import settings


def analytics(request):
    """Expose the GA measurement id to every template.

    A context processor rather than a hardcoded id in the base template, so
    the tag can be switched off (locally, on staging, for a client demo) by
    changing one environment variable instead of editing markup.
    """
    return {"GA_MEASUREMENT_ID": getattr(settings, "GA_MEASUREMENT_ID", "")}


def environment(request):
    """Expose which environment this is, for chrome that has to say so.

    The admin wears it as a tag beside the wordmark. On staging that badge is
    the difference between "I am testing something" and "I have just edited
    the live database" — the admin's own chrome is identical in both, and the
    two checkouts are told apart by working directory rather than by anything
    a human sees on screen.

    ``is_holding`` is the other thing every public template may need to ask:
    whether THIS visitor is the one lockdown or holding mode is standing in
    front of the real site for (goodtip.staging_gate.is_holding_visitor). Only
    a handful of pages are ever let through to render at all while that is
    true (About, Terms, Privacy, Pricing, the blog — see staging_gate.py's
    HOLDING_REAL_PAGES), and when one is, it wears the coming-soon pages'
    own menu rather than the full site map.

    ``holding_menu`` is that menu — one list for the trailer's bar, its
    footer, the showcases and every real page let through (client, 23 Oct
    2026: "need one clear menu for the coming soon pages"). Built lazily, so
    the many pages that never show it do not pay for it.
    """
    from django.utils.functional import SimpleLazyObject

    from .holding_menu import holding_menu
    from .staging_gate import is_holding_visitor

    return {
        "is_staging": getattr(settings, "IS_STAGING", False),
        "is_holding": is_holding_visitor(request),
        "holding_menu": SimpleLazyObject(lambda: holding_menu(request)),
    }


def seo_head(request):
    """The page's canonical address, and the home page's WebSite schema.

    A view that knows better (the news list, whose query string IS the page)
    passes its own `canonical_href`; a view's context wins over a context
    processor's. See goodtip.canonical.
    """
    from goodtip.canonical import canonical_path, canonical_url
    from goodtip.structured_data import website

    out = {"canonical_href": canonical_url(request)}
    if canonical_path(request) == "/":
        out["website_schema"] = website(request)
    return out
