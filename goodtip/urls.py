from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path
from django.views.generic import TemplateView
from django.views.static import serve as static_serve

from accounts import waitlist_views
from accounts.forms import RegisteredEmailPasswordResetForm
from accounts.views import (
    boss_progress_view, coming_soon_view, contact_submit_view, dashboard_view,
    home_view, how_it_works_view, tell_the_boss_view,
)
from admin_panel.feeds import news_feed
from admin_panel.views import news_detail, news_index
from admin_panel import guides as guide_views
from admin_panel.landing_views import audience_hub, landing_go, landing_page, landing_pdf
from goodtip.sitemaps import SITEMAPS
from data_sync.public_board import ladder_board_view
from billing.views import good_list_view, pricing_view, sponsorship_view, stripe_webhook
from billing.pricing import FOUNDING_WINDOW_CLOSES, founding_seasons, founding_stub_ends
from goodtip.legal import TERMS_TOP_THREE, TERMS_VERSION
from goodtip.staging_gate import gate_view, robots_view
from orgs.views import join_view, public_wall_reply, public_wall_view
from sysadmin.invite_views import accept as admin_invite_accept
from tipping.views import tipping_ladder_view


# THE PRICING FACTS, ONCE, FOR EVERY PAGE THAT QUOTES THEM.
#
# Client, 22 Sep 2026: "just have to match the changes to the pricing page."
# The home teaser and /pricing/ had been hand-typed copies of each other, so
# corrections landed on one and not the other — see billing.pricing.public_cards
# for the full account. Both routes now read the same dict.
#
# Safe as import-time state: every value is module-level configuration. The one
# thing that genuinely varies with the date — whether the founding window is
# still open — is deliberately NOT here, because extra_context is evaluated
# once per process and a process that outlives 31 January would keep saying yes.
PRICING_FACTS = {
    "founding_closes": FOUNDING_WINDOW_CLOSES,
    "founding_stub_ends": founding_stub_ends(),
    "founding_seasons": founding_seasons(),
}

urlpatterns = [
    path("gate/", gate_view, name="staging_gate"),
    # BEFORE admin.site.urls — the admin catches everything under its prefix,
    # so a gate mounted after it would never be reached.
    path("admin/", include("sysadmin.urls", namespace="sysadmin")),
    path("admin/", admin.site.urls),
    # Accepting an administrator invitation. Outside /admin/ on purpose: the
    # person following this link has no password yet and no session, so every
    # guard in there would bounce them to a login they cannot pass.
    path("admin-invite/<str:token>/", admin_invite_accept, name="admin_invite_accept"),
    # Public marketing pages (no login required)
    # A real view now, not a TemplateView: the home page takes POSTs from the
    # "Tell me when it's ready" form (client, 22 Sep 2026). It reads the same
    # PRICING_FACTS below — see accounts.views.home_view.
    path("", home_view, name="landing"),
    path("ladder-board/", ladder_board_view, name="ladder_board"),
    path("how-it-works/", how_it_works_view, name="how_it_works"),
    # The Wall — live cross-group feed of posts members chose to share.
    path("wall/", public_wall_view, name="wall"),
    path("wall/<int:post_id>/reply/", public_wall_reply, name="public_wall_reply"),
    # The Good List — live, privacy-gated data (no placeholder figures).
    path("leaderboard/", good_list_view, name="good_list"),
    # The Industry / National tipping ladder — the org-vs-org counterpart to
    # the Good List above, same opt-in pool, ranked on points instead of $.
    path("tipping-ladder/", tipping_ladder_view, name="tipping_ladder"),
    # About and Privacy are ordinary TemplateViews like their neighbours —
    # every word on them is a CMS slot, so the client edits the copy from
    # Manage → Public pages and the view never has to know. See
    # admin_panel.templatetags.pagecms.
    path("about/", TemplateView.as_view(
        template_name="public/about.html",
        extra_context={"active": "about"},
    ), name="about"),
    path("privacy/", TemplateView.as_view(
        template_name="public/privacy.html",
        extra_context={"active": "privacy"},
    ), name="privacy"),
    # The Terms, which the org sign-up's agreement checkbox links to. Same
    # shape as Privacy: a template view with the clause wording editable from
    # the Pages screen, and the summary printed from goodtip.legal so the page
    # and the checkbox cannot come to say different things.
    path("terms/", TemplateView.as_view(
        template_name="public/terms.html",
        extra_context={
            "active": "terms",
            "terms_top_three": TERMS_TOP_THREE,
            "terms_version": TERMS_VERSION,
        },
    ), name="terms"),
    # Charities, a page of its own rather than the home page's section
    # (client, 6 Oct 2026). The partner plate is shared with home.
    path("charities/", TemplateView.as_view(
        template_name="public/charities.html",
        extra_context={"active": "charities"},
    ), name="charities"),
    # A real view, not a TemplateView — see billing.views.pricing_view for why
    # (Ian's PlanOverride edits have to be read fresh on every request).
    path("pricing/", pricing_view, name="pricing"),
    # A PUBLIC path, not one under /billing/. Somebody applying for a sponsored
    # place has usually just read /pricing/ and stopped, and may have no account
    # at all — so it sits with the other pages a visitor can reach rather than
    # behind the billing prefix, which everything else in that app requires a
    # login and an org id for.
    path("sponsorship/", sponsorship_view, name="sponsorship"),
    path("coming-soon/", coming_soon_view, name="coming_soon"),
    # The waiting list's own account. Under /coming-soon/ so the staging gate's
    # holding mode lets it through as it does the page itself.
    path("coming-soon/join/", waitlist_views.join, name="waitlist_join"),
    path("coming-soon/verify/", waitlist_views.verify, name="waitlist_verify"),
    path("coming-soon/resend/", waitlist_views.resend, name="waitlist_resend"),
    path("coming-soon/signin/", waitlist_views.signin, name="waitlist_signin"),
    path("coming-soon/signout/", waitlist_views.signout, name="waitlist_signout"),
    path("coming-soon/me/", waitlist_views.home, name="waitlist_home"),
    path("contact/", contact_submit_view, name="contact_submit"),
    path("tell-the-boss/", tell_the_boss_view, name="tell_the_boss"),
    path("tell-the-boss/progress/", boss_progress_view, name="boss_progress"),
    path("dashboard/", dashboard_view, name="dashboard"),
    # News & blog (members) — full-story pages behind the dashboard cards
    path("news/", news_index, name="news_index"),
    # Before <slug>, or "feed" would be read as a story's slug.
    path("news/feed/", news_feed, name="news_feed"),
    path("news/<slug:slug>/", news_detail, name="news_detail"),
    # Landing pages built in HQ from a template (admin_panel/landing.py).
    # The first addresses (8 Dec 2026); pages now live at the site root (see
    # the end of this file).
    path("go/<slug:slug>/", landing_go, name="landing_go"),
    # Audience hubs: every live page for Workplaces, Schools, ... (Ian's brief).
    path("footy-tipping/", audience_hub, name="landing_hub_all"),
    path("footy-tipping/<slug:slug>/", audience_hub, name="landing_hub"),
    path("landing-pdf/<slug:slug>/", landing_pdf, name="landing_pdf"),
    # Ian, 18 Dec 2026: a guide's PDF at an address that never changes, and its form.
    path("guides/<slug:slug>/", guide_views.guide_file, name="guide_file"),
    path("guides/<slug:slug>/signup/", guide_views.guide_signup, name="guide_signup"),
    path("", include("accounts.urls", namespace="accounts")),
    path("password-reset/", auth_views.PasswordResetView.as_view(
        template_name="auth/password_reset.html",
        # Tells the member when the address isn't registered instead of
        # accepting anything silently — see the form for the trade-off.
        form_class=RegisteredEmailPasswordResetForm,
        email_template_name="auth/password_reset_email.txt",
        # Branded HTML alongside the text part, so the reset email matches
        # every other message rather than arriving as bare text.
        html_email_template_name="auth/password_reset_email.html",
        subject_template_name="auth/password_reset_subject.txt",
        success_url="/password-reset/done/",
    ), name="password_reset"),
    path("password-reset/done/", auth_views.PasswordResetDoneView.as_view(
        template_name="auth/password_reset_done.html"
    ), name="password_reset_done"),
    path("password-reset/<uidb64>/<token>/", auth_views.PasswordResetConfirmView.as_view(
        template_name="auth/password_reset_confirm.html",
        success_url="/password-reset/complete/",
    ), name="password_reset_confirm"),
    path("password-reset/complete/", auth_views.PasswordResetCompleteView.as_view(
        template_name="auth/password_reset_complete.html"
    ), name="password_reset_complete"),
    path("profile/", include("accounts.profile_urls")),
    path("join/<int:org_id>/<str:token>/", join_view, name="join_org"),
    path("leagues/", include("orgs.urls", namespace="orgs")),
    path("billing/", include("billing.urls", namespace="billing")),
    path("stripe/webhook/", stripe_webhook, name="stripe_webhook"),
    path("org/", include("tipping.urls", namespace="tipping")),
    path("manage/", include("admin_panel.urls", namespace="manage")),
    # User uploads (profile photos). Served by Django regardless of DEBUG —
    # fine at avatar scale; move behind nginx/S3 if uploads ever grow.
    path("media/<path:path>", static_serve, {"document_root": settings.MEDIA_ROOT}, name="media"),
    # Generated from admin_panel.pages and the published stories — nothing to
    # keep in step by hand. See goodtip/sitemaps.py.
    path("sitemap.xml", sitemap, {"sitemaps": SITEMAPS}, name="sitemap"),
]


# robots.txt: staging blocks everything; production allows crawling and names
# the sitemap.
if getattr(settings, "IS_STAGING", False):
    urlpatterns += [path("robots.txt", robots_view, name="robots")]
else:
    # Production (Ian's landing brief, 8 Dec 2026): "robots.txt on production
    # allows crawling and points to the sitemap. Staging stays blocked." Nginx
    # was meant to serve one and served a 404, which crawlers read as "allow
    # everything" but which never names the sitemap.
    from goodtip.staging_gate import live_robots_view

    urlpatterns += [path("robots.txt", live_robots_view, name="robots")]


# LANDING PAGES AT THE ROOT (Ian's brief, 8 Dec 2026: "Root level, for example
# /footy-tipping-app/. Must not clash with existing routes"). LAST, after every
# other pattern including robots.txt, so a real page of the site always wins;
# HQ refuses a slug that some earlier pattern already answers
# (admin_panel.models.slug_taken_by_site). Anything else is a 404 as before.
urlpatterns += [path("<slug:slug>/", landing_page, name="landing_page")]
