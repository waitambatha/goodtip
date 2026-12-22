"""Site-wide staging gate.

Replaces nginx ``auth_basic`` (the unstyleable browser popup) with a branded
lock page. While ``STAGING_GATE=true``, every request must carry a signed
gate cookie; without one the visitor is redirected to the gate login. Once
unlocked they use the site normally (log in, sign up, everything).

Credentials come from the ``STAGING_GATE_USERS`` env var as
``name:password,name:password`` — one pair for the dev team, one for the
client. Flip ``STAGING_GATE=false`` (or unset it) at launch to open the site;
no code change needed.
"""
import re

import hmac

from django.conf import settings
from django.core import signing
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache

GATE_PATH = "/gate/"
COOKIE_NAME = "gt_gate"
COOKIE_MAX_AGE = 14 * 24 * 3600  # re-prompt after a fortnight
SIGNING_SALT = "goodtip.staging_gate"

ROBOTS_PATH = "/robots.txt"

# Paths that must work without the cookie: the gate itself, static assets,
# the Stripe webhook (Stripe's servers can't answer a login page), and
# robots.txt.
#
# robots.txt is exempt because a crawler that gets redirected to the gate never
# reads the Disallow. In practice the redirect target carries `noindex` and the
# staging vhost sets X-Robots-Tag on every response, so staging stays out of
# the index either way -- but "our robots.txt says Disallow" is the check
# anyone auditing this will actually run, and it should give a straight answer
# rather than a 302 to a login page.
EXEMPT_PREFIXES = (GATE_PATH, settings.STATIC_URL, "/stripe/webhook/", ROBOTS_PATH)

# HOLDING MODE (HOLDING_PAGE=true, only ever alongside STAGING_GATE).
#
# The gate hides the whole product; the client wants the public to be able to
# see a trailer of it at events while it is finished (24 Sep 2026). So a visitor
# WITHOUT gate access gets: "/" answered by the trailer page, and the trailer
# page itself with its waiting-list form. Everything else still goes to the
# gate. A visitor WITH access sees the real site as before.
#
# The trailer's menu and footer named six pages (How It Works, Blog, The
# Wall, About Us, Terms, Privacy) that did not lead to those pages at first:
# each opened a showcase on the trailer page instead, a filmed tour and
# stills, so the visitor saw what it was but could not click around inside it
# (client, 25 Sep 2026). A visitor who arrived at one of the real addresses
# (a shared link, an old bookmark, the back button) was sent to its showcase
# rather than to the password box.
#
# FIVE OF THE SIX ARE REAL NOW (client, 12 Oct 2026) — see HOLDING_REAL_PAGES
# below. Only How It Works and The Wall are still a filmed stand-in.
#
# Deliberately nothing else is opened: no /media/, no login, signup or
# dashboard. Message attachments and change-request uploads live under /media/.
HOLDING_HOME_PATH = "/coming-soon/"
HOLDING_SHOWCASES = (
    ("/how-it-works/", "how-it-works"),
    ("/wall/", "wall"),
)

# THE REAL PAGES (client, 12 Oct 2026): "they can see the real about us
# page... the real terms and condition and the privacy page... the real
# pricing page" — and the blog, specifically, rather than the trailer's
# filmed stand-in for it: "when I click the blogs I currently see... videos
# ... it has to be real... as Ian keeps on posting." Everything else named in
# HOLDING_SHOWCASES above stays a video; these five instead let the request
# through to the actual view. is_holding_visitor still reads true for that
# request (goodtip.context_processors.environment), which is what tells
# public/base.html to wear the stripped lockdown nav rather than the site's
# full menu — the one way out of a real page is back to the trailer, not
# sideways into News while actually looking at Pricing.
GUIDES_PREFIX = "/guides/"
HOLDING_REAL_PAGES = ("/about/", "/terms/", "/privacy/", "/pricing/", "/news/", "/go/", "/footy-tipping/", "/sitemap.xml")
# "/sitemap.xml" (Ian, 17 Dec 2026): the map of what IS public while the
# trailer stands in front of the site, so it lists only those pages (see
# goodtip.sitemaps and is_public_while_holding below). The RSS feed is under
# /news/ and is open with it.
# "/go/" (8 Dec 2026): landing pages built in HQ for ads and search. An ad that
# lands on a password box or the trailer is money spent on nothing, so a
# PUBLISHED landing page is public whenever the coming-soon pages are. Drafts
# 404 for anyone who is not an admin (admin_panel.landing_views.landing_page).

# A story's own pictures live under /media/news/, which "no /media/" (above)
# otherwise blocks outright — the blog rendering for real and then showing a
# blank box for every picture is a bug, not a second layer of the same rule
# (client, 15 Oct 2026: goodtip.com.au/news/ not looking like the real
# thing). Scoped to just this one subfolder: everything else under /media/
# — message attachments, avatars, org logos — is exactly the private
# material "no /media/" was written to keep closed, and stays closed.
NEWS_MEDIA_PREFIX = ("/media/news/", "/media/landing/")

# THE BLOG'S OTHER PICTURES (Ian, 22 Dec 2026: his author photo broken and
# Facebook showing an old screenshot instead of the share card). A story also
# shows its author's photo and names a share card under /media/seo/; both
# were sent to the trailer like any private upload. Share cards exist to be
# fetched by anyone (Facebook, Google), so that folder opens. Profile photos
# stay closed except the few that sign a published story.
SEO_MEDIA_PREFIX = "/media/seo/"
AVATAR_MEDIA_PREFIX = "/media/avatars/"
AUTHOR_PHOTOS_KEY = "holding:author-photos"


def _is_author_photo(path: str) -> bool:
    """Whether `path` is the photo of someone who wrote a published story.
    The set is cached for five minutes, so this is no query per request."""
    if not path.startswith(AVATAR_MEDIA_PREFIX):
        return False
    from django.core.cache import cache

    photos = cache.get(AUTHOR_PHOTOS_KEY)
    if photos is None:
        from admin_panel.models import NewsPost

        photos = set(
            NewsPost.objects.filter(is_published=True, created_by__isnull=False)
            .exclude(created_by__avatar="")
            .values_list("created_by__avatar", flat=True)
        )
        cache.set(AUTHOR_PHOTOS_KEY, photos, 300)
    return path[len("/media/"):] in photos

# LOCKDOWN (HOLDING_LOCKDOWN=true): the trailer and nothing else, for everyone.
#
# Holding mode still lets anyone with the gate password through to the real
# site. The client wants goodtip.com.au to show the trailer only until launch
# (25 Sep 2026): a visitor who watches the trailer's tours and then types an
# address they saw must not reach a page the client has not opened, and must
# not be shown a password box either. So under lockdown the gate cookie opens
# nothing, /gate/ itself is closed, and every path outside /coming-soon/ and
# HOLDING_REAL_PAGES is sent to the trailer. The team works on staging, which
# has no lockdown.
#
# Static files stay open (the trailer's videos and styles are there), as do
# robots.txt and the Stripe webhook, which is server-to-server, not a page.
LOCKDOWN_EXEMPT_PREFIXES = (settings.STATIC_URL, "/stripe/webhook/", ROBOTS_PATH)


def _locked_down():
    return getattr(settings, "HOLDING_LOCKDOWN", False)


def is_holding_visitor(request):
    """True for someone the trailer is standing in front of the site for."""
    return _locked_down() or (
        getattr(settings, "STAGING_GATE", False)
        and getattr(settings, "HOLDING_PAGE", False)
        and not has_gate_access(request)
    )


def holding_is_on():
    """Whether the trailer stands in front of the site for the public."""
    return _locked_down() or (
        getattr(settings, "STAGING_GATE", False) and getattr(settings, "HOLDING_PAGE", False)
    )


def is_public_while_holding(path: str) -> bool:
    """Whether someone without the gate password gets `path` itself, rather
    than being sent to the trailer. The sitemap lists only these while
    holding_is_on(): a <loc> that redirects to the coming-soon page is an
    error in Search Console, and a crawl spent on it is a crawl wasted."""
    return (
        path == "/"
        or path.startswith(HOLDING_REAL_PAGES)
        or is_live_landing(path)
    )


def _is_missing(path: str) -> bool:
    """No page of the site answers at `path`: no URL pattern matches it, or
    only the landing-page catch-all does and no published page has that slug.

    Ian (17 Dec 2026): missing URLs return a real 404. Under the trailer they
    used to be sent to the coming-soon page with a 302, which tells a crawler
    the address exists and lives somewhere else. Letting them through to
    Django instead gives the branded 404 (templates/404.html) with a 404
    status, or, if the redirect table knows the address, its 301
    (admin_panel.middleware.RedirectFallbackMiddleware). Nothing private is
    opened: a path that resolves to a real view still goes to the trailer.
    """
    from django.urls import Resolver404, resolve

    try:
        match = resolve(path)
    except Resolver404:
        return True
    return match.url_name == "landing_page" and not is_live_landing(path)


def _showcase_for(path):
    """The showcase that stands in for `path`, or None."""
    for prefix, slug in HOLDING_SHOWCASES:
        if path.startswith(prefix):
            return slug
    return None


def _credentials():
    """Parse STAGING_GATE_USERS ('name:pass,name:pass') into a dict."""
    creds = {}
    for pair in getattr(settings, "STAGING_GATE_USERS", "").split(","):
        name, sep, password = pair.strip().partition(":")
        if sep and name and password:
            creds[name] = password
    return creds


def has_gate_access(request):
    try:
        name = signing.loads(
            request.COOKIES.get(COOKIE_NAME, ""),
            salt=SIGNING_SALT,
            max_age=COOKIE_MAX_AGE,
        )
    except signing.BadSignature:
        return False
    return name in _credentials()


_ROOT_SLUG = re.compile(r"^/([a-z0-9][a-z0-9-]*)/$")
LIVE_LANDING_KEY = "landing:live-slugs"


def is_live_landing(path: str) -> bool:
    """Whether `path` is a published landing page at the site root. The set
    of live slugs is cached for a minute and dropped whenever a landing page
    is saved or deleted (admin_panel.signals), so this costs no query per
    request and a page is reachable the moment it is published."""
    m = _ROOT_SLUG.match(path or "")
    if not m:
        return False
    from django.core.cache import cache

    live = cache.get(LIVE_LANDING_KEY)
    if live is None:
        from admin_panel.models import LandingPage
        live = set(LandingPage.objects.filter(is_published=True).values_list("slug", flat=True))
        cache.set(LIVE_LANDING_KEY, live, 60)
    return m.group(1) in live


class StagingGateMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if _locked_down():
            if request.path.startswith(LOCKDOWN_EXEMPT_PREFIXES):
                return self.get_response(request)
            return self._holding(request) or redirect(HOLDING_HOME_PATH)
        if (
            getattr(settings, "STAGING_GATE", False)
            and not request.path.startswith(EXEMPT_PREFIXES)
            and not has_gate_access(request)
        ):
            if getattr(settings, "HOLDING_PAGE", False):
                response = self._holding(request)
                if response is not None:
                    return response
            return redirect(f"{GATE_PATH}?next={request.path}")
        return self.get_response(request)

    def _holding(self, request):
        """The trailer's answer to `request`, or None when it has none."""
        if request.path == "/" and request.method in ("GET", "HEAD"):
            # Re-route, don't render: session, CSRF and the template
            # context all still run in their normal place after us.
            request.path = request.path_info = HOLDING_HOME_PATH
            return self.get_response(request)
        if request.path.startswith(HOLDING_HOME_PATH):
            return self.get_response(request)
        # The five real pages (client, 12 Oct 2026) — let the actual view
        # render. is_holding_visitor still reads true for this same request,
        # so public/base.html wears the stripped lockdown nav rather than
        # the site's full menu; nothing here has to know that to get it right.
        if request.path.startswith(HOLDING_REAL_PAGES) and request.method in ("GET", "HEAD"):
            return self.get_response(request)
        if request.path.startswith(NEWS_MEDIA_PREFIX) and request.method in ("GET", "HEAD"):
            return self.get_response(request)
        if request.method in ("GET", "HEAD") and (
            request.path.startswith(SEO_MEDIA_PREFIX) or _is_author_photo(request.path)
        ):
            return self.get_response(request)
        # Landing pages at the root (Ian's brief: "Live on production, not
        # behind coming soon ... return their own content with a 200"), and
        # the email form on the ultimate guide's PDF block.
        if is_live_landing(request.path) and request.method in ("GET", "HEAD"):
            return self.get_response(request)
        if request.path.startswith("/landing-pdf/") and request.method == "POST":
            return self.get_response(request)
        # A guide's PDF and its sign-up form (Ian, 18 Dec 2026): the emailed
        # download link and the form on the coming-soon page work for everyone.
        # Not in HOLDING_REAL_PAGES on purpose: that is also the sitemap's
        # list, and the PDF stays out of the sitemap.
        if request.path.startswith(GUIDES_PREFIX):
            return self.get_response(request)
        if request.method in ("GET", "HEAD") and _is_missing(request.path_info):
            return self.get_response(request)
        slug = _showcase_for(request.path)
        if slug and request.method in ("GET", "HEAD"):
            return redirect(f"{HOLDING_HOME_PATH}#{slug}")
        return None


@never_cache
def gate_view(request):
    next_url = request.POST.get("next") or request.GET.get("next") or "/"
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        next_url = "/"

    if not getattr(settings, "STAGING_GATE", False) or has_gate_access(request):
        return redirect(next_url)

    error = False
    if request.method == "POST":
        name = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        expected = _credentials().get(name)
        if expected is not None and hmac.compare_digest(password, expected):
            response = redirect(next_url)
            response.set_cookie(
                COOKIE_NAME,
                signing.dumps(name, salt=SIGNING_SALT),
                max_age=COOKIE_MAX_AGE,
                httponly=True,
                secure=request.is_secure(),
                samesite="Lax",
            )
            return response
        error = True

    return render(request, "staging_gate.html", {"error": error, "next": next_url}, status=401)


@never_cache
def robots_view(request):
    """``Disallow: /`` for the whole staging site.

    Registered in urls.py only when IS_STAGING, so production is untouched and
    keeps whatever its own nginx serves. Belt and braces alongside the
    X-Robots-Tag header in deploy/nginx/: the header is what actually binds a
    crawler that has already fetched a page, this is what stops it fetching.
    """
    return HttpResponse(
        "# staging.goodtip.com.au is a pre-release copy of goodtip.com.au.\n"
        "# Nothing here should be indexed. The live site is https://goodtip.com.au\n"
        "User-agent: *\n"
        "Disallow: /\n",
        content_type="text/plain",
    )



def live_robots_view(request):
    """Production's robots.txt: crawl everything public, here is the map."""
    return HttpResponse(
        "User-agent: *\n"
        "Disallow: /admin/\n"
        "Allow: /\n\n"
        "Sitemap: https://goodtip.com.au/sitemap.xml\n",
        content_type="text/plain",
    )
