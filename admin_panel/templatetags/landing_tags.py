"""Landing-page links for the site footer (Ian's brief: "Link landing pages
from the footer, under a Footy tipping column")."""
from django import template
from django.core.cache import cache

register = template.Library()

FOOTER_KEY = "landing:footer-links"


@register.simple_tag
def landing_footer_links():
    """[(title, url)] for live pages ticked "show in footer". Cached; any
    landing-page save clears it (admin_panel.models)."""
    links = cache.get(FOOTER_KEY)
    if links is None:
        from admin_panel.models import LandingPage
        try:
            links = [(p.name, p.get_absolute_url()) for p in
                     LandingPage.objects.filter(is_published=True, show_in_footer=True).order_by("name")[:8]]
        except Exception:  # noqa: BLE001 — a footer never fails a page
            links = []
        cache.set(FOOTER_KEY, links, 600)
    return links
