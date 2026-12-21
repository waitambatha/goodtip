from pathlib import Path
import os
import sys
import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.environ["SECRET_KEY"]
DEBUG = os.environ.get("DEBUG", "False").lower() == "true"
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip()]

# Which deployment this process is. Two non-DEBUG environments now run the same
# code off the same box — goodtip.com.au from `main`, staging.goodtip.com.au
# from `staging` — and a handful of settings below have to tell them apart.
# It is deliberately not derived from the hostname or the checkout path: those
# are things that get moved, and a staging box that silently decides it is
# production is exactly the failure this whole arrangement exists to prevent.
GOODTIP_ENV = os.environ.get("GOODTIP_ENV", "production").strip().lower()
IS_STAGING = GOODTIP_ENV == "staging"

INSTALLED_APPS = [
    # BEFORE django.contrib.staticfiles, and it has to be.
    #
    # `runserver` normally wraps the WSGI handler in StaticFilesHandler, which
    # intercepts /static/ before Django's middleware runs at all — so in DEBUG
    # neither WhiteNoise nor anything else gets a say in the headers, and the
    # dev server sends a Last-Modified with no Cache-Control. A browser then
    # applies heuristic caching and can hold a stylesheet for a whole session
    # without asking whether it changed, which presents as an edit that is on
    # disk, in staticfiles/, correct over curl, and simply not on the page.
    #
    # This app turns that handler off, so WhiteNoise serves static in
    # development the same way it does in production — and WHITENOISE_MAX_AGE
    # and WHITENOISE_AUTOREFRESH below become real rather than ignored.
    "whitenoise.runserver_nostatic",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    # For the XML sitemap's templates only. The Sites framework is NOT
    # installed with it on purpose: sitemaps falls back to RequestSite, which
    # reads the host off the request — so staging writes staging URLs and
    # production writes production ones, with no SITE_ID to get wrong in an
    # .env. See goodtip/sitemaps.py.
    "django.contrib.sitemaps",
    "accounts",
    "catalog",
    "orgs",
    "tipping",
    "data_sync",
    "matchreader",
    "admin_panel",
    "billing",
    "sysadmin",
]

MIDDLEWARE = [
    # First, so its clock covers everything below. Staff-only header.
    "goodtip.middleware.ServerTimingMiddleware",
    "django.middleware.security.SecurityMiddleware",
    # www.goodtip.com.au -> goodtip.com.au, 301 (Ian's landing brief).
    "goodtip.middleware.WwwToApexMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "goodtip.staging_gate.StagingGateMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "goodtip.middleware.ForceCsrfCookieMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # After AuthenticationMiddleware (it reads request.user) and before the
    # view runs. The Django admin is the control plane; a password alone is
    # the same single factor a member's tipping account has, so it asks for an
    # emailed code too. See sysadmin.otp.
    "sysadmin.middleware.AdminOTPMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Traffic-driven fallback, enabled only by opting in — see AUTOSYNC_ENABLED.
    "data_sync.autosync.AutoSyncMiddleware",
    # Last, so it sees the finished HTML. Passes everything straight through
    # except the handful of pages named in admin_panel.pages.
    "admin_panel.middleware.PageEditMiddleware",
    # Last, which on the way back out means FIRST: it sees the view's 404
    # before anything else has a chance to dress it up as a page. Everything
    # above it passes a 404 straight through, so nothing is lost by that.
    "admin_panel.middleware.RedirectFallbackMiddleware",
]

# Syncing runs on the server's clock via goodtip-matchsync.timer, NOT on site
# traffic: data has to be current when a visitor arrives, not fetched because
# one did. This flag turns on a traffic-driven fallback and exists only for an
# environment with no timer (a bare container, a staging box). Off by default —
# on, it would sync only while someone happened to be browsing, and its work
# would die with the web worker on every restart.
AUTOSYNC_ENABLED = os.environ.get("AUTOSYNC_ENABLED", "False").lower() == "true"

ROOT_URLCONF = "goodtip.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "orgs.context_processors.user_orgs",
                "accounts.context_processors.onboarding",
                "orgs.context_processors.contact_form",
                "goodtip.context_processors.analytics",
                "goodtip.context_processors.environment",
                "goodtip.context_processors.seo_head",
            ],
        },
    },
]

# --- Google Analytics 4 -----------------------------------------------------
# Empty means the tag does not render at all. Defaulted OFF in development so
# that building the site does not fill the property with your own page views;
# put GA_MEASUREMENT_ID in .env to force it on anywhere. Off on staging for the
# same reason it is off in development, and a stronger one: a client clicking
# through a demo is not site traffic, and those sessions landing in the real
# property would quietly corrupt the only numbers anyone reports on.
GA_MEASUREMENT_ID = os.environ.get(
    "GA_MEASUREMENT_ID",
    "" if (DEBUG or IS_STAGING) else "G-ESB1RHRW49",
)

WSGI_APPLICATION = "goodtip.wsgi.application"

DATABASES = {
    "default": dj_database_url.parse(
        os.environ["DATABASE_URL"],
        conn_max_age=600,
        # Validate a reused connection before handing it out, and reconnect if
        # it has died. Without this, a persistent connection killed at the far
        # end — a database restart, an idle timeout, a firewall reaping a quiet
        # TCP session — is handed to the next request anyway and fails with
        # "the connection is closed". conn_max_age=600 makes that MORE likely,
        # not less: the longer a connection is kept, the more chance it is
        # dead by the time it is next used.
        conn_health_checks=True,
    )
}

AUTH_USER_MODEL = "accounts.User"

AUTHENTICATION_BACKENDS = [
    "accounts.backends.EmailBackend",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
    {"NAME": "accounts.validators.PasswordComplexityValidator"},
]

LANGUAGE_CODE = "en-au"
TIME_ZONE = "Australia/Sydney"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# Certificates are emailed automatically only for seasons whose last match is
# on or after this date (tipping/certificate_mail.py): seasons that had already
# finished when the feature shipped are left to the admin's "Send to winner".
CERTIFICATE_AUTOSEND_SINCE = os.environ.get("CERTIFICATE_AUTOSEND_SINCE", "2026-11-17")

# "Sam is typing…" (16 Nov 2026). Short-lived signals every worker must see:
# the default cache is per process, and gunicorn runs several, so a typist
# heard by one worker would be invisible to a reader polling another. A file
# cache is shared by every process on the box and needs no service; each
# checkout keeps its own, so staging's typists never show on live.
CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
    # Drawn certificates (tipping.certificates.cached_file): a PNG takes about
    # a second to draw, so each is drawn once and kept — keyed on everything
    # printed on it, so a changed name or photo draws a new one.
    "certs": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": str(BASE_DIR / ".cache" / "certs"),
        "TIMEOUT": 60 * 60 * 24 * 60,
        "OPTIONS": {"MAX_ENTRIES": 6000},
    },
    "typing": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": str(BASE_DIR / ".cache" / "typing"),
        "TIMEOUT": 10,
        "OPTIONS": {"MAX_ENTRIES": 2000},
    },
}
STATICFILES_DIRS = [BASE_DIR / "static"]
# Django 5.1+ only reads STORAGES (the old STATICFILES_STORAGE is ignored).
# Manifest storage gives content-hashed filenames, so nginx's long-lived
# "immutable" caching of /static/ can never serve a stale file after a deploy.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}

# User uploads (profile photos). Served by Django via the /media/ route in
# goodtip/urls.py — fine at this scale, swap for nginx/S3 if uploads grow.
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "landing"

# --- Sports data -------------------------------------------------------------
# There are no keys here on purpose. Fixtures, live scores and results come
# from nrl.com and afl.com.au directly (data_sync/scrapers/), and the ladder is
# derived from those results rather than fetched. Sportradar's trial key,
# Squiggle and API-SPORTS were all removed on 14 Aug 2026 — see
# data_sync/services.get_sync_service for why each one went.

# Postmark is the transactional email provider. The token lives only in .env.
POSTMARK_SERVER_TOKEN = os.environ.get("POSTMARK_SERVER_TOKEN", "")
POSTMARK_MESSAGE_STREAM = os.environ.get("POSTMARK_MESSAGE_STREAM", "outbound")

# Print one-time sign-in codes to the terminal. This was the stand-in while
# Postmark approval was pending; now that mail really sends it defaults off, so
# a code lives in an inbox rather than in a terminal anyone can scroll back
# through. Turn it on in .env when working offline. Only ever consulted when
# DEBUG is on (see accounts.notifications), so a live server can't leak one.
SHOW_OTP_IN_CONSOLE = os.environ.get("SHOW_OTP_IN_CONSOLE", "False").lower() == "true"

if DEBUG:
    # Postmark when EMAIL_SEND_FOR_REAL says so, console otherwise. Both paths
    # are kept: the console one is what to fall back to offline, or when you
    # don't want dev traffic counted against the Postmark quota.
    #
    # SMTP sits between them, and exists because Postmark's free plan is 100
    # messages a calendar month with no overage — past that it still answers
    # OK with a MessageID and silently drops the mail, which is impossible to
    # tell from success inside the app. Dev had no way around that: the only
    # two choices here were the exhausted account or a console backend that
    # never reaches an inbox. Clear POSTMARK_SERVER_TOKEN and set EMAIL_HOST
    # (any SMTP provider, or Gmail with an app password) to actually receive
    # mail while the quota is gone. Mirrors what the non-DEBUG branch below
    # has always done.
    if os.environ.get("EMAIL_SEND_FOR_REAL", "False").lower() == "true":
        if POSTMARK_SERVER_TOKEN:
            EMAIL_BACKEND = "goodtip.email_backends.PostmarkEmailBackend"
        elif os.environ.get("EMAIL_HOST", ""):
            EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
        else:
            EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
    else:
        EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
    # Browsers treat localhost and 127.0.0.1 as different sites with separate
    # cookie stores. Trust both so invite links work regardless of which the
    # admin used when generating the link.
    ALLOWED_HOSTS += ["localhost", "127.0.0.1"]
    CSRF_TRUSTED_ORIGINS = [
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]
else:
    # Postmark when there's a token, SMTP as the fallback so an environment
    # without one behaves exactly as it did before.
    _delivery_backend = (
        "goodtip.email_backends.PostmarkEmailBackend" if POSTMARK_SERVER_TOKEN
        else "django.core.mail.backends.smtp.EmailBackend"
    )
    if IS_STAGING:
        # Never a bare delivery backend on staging. See AllowlistEmailBackend:
        # staging runs on scrubbed production data, so "mail every member of
        # this org" is a live code path over thousands of real-shaped rows.
        # Empty allowlist == nothing goes out, which is the correct behaviour
        # for a forgotten env var.
        EMAIL_ALLOWLIST_DELEGATE = _delivery_backend
        EMAIL_BACKEND = "goodtip.email_backends.AllowlistEmailBackend"
    else:
        EMAIL_BACKEND = _delivery_backend
    # Site domain for this environment. Extra hosts can still be added via the
    # ALLOWED_HOSTS env var; these are the ones that are always right so a
    # missing env var cannot take the site off the air.
    if IS_STAGING:
        ALLOWED_HOSTS += ["staging.goodtip.com.au"]
        CSRF_TRUSTED_ORIGINS = ["https://staging.goodtip.com.au"]
    else:
        ALLOWED_HOSTS += ["goodtip.com.au", "www.goodtip.com.au"]
        CSRF_TRUSTED_ORIGINS = [
            "https://goodtip.com.au",
            "https://www.goodtip.com.au",
        ]

if IS_STAGING:
    # Staging sits behind the nginx vhost in deploy/nginx/, which sets
    # X-Forwarded-Proto on every proxied request unconditionally -- so trusting
    # it here is safe, and without it request.is_secure() is False behind the
    # TLS terminator and the gate cookie never gets its Secure flag.
    #
    # Scoped to staging on purpose. Production's vhost is managed by hand on
    # the box and is not in this repo, so whether it sets that header on every
    # path is not something this file can verify -- and trusting a header the
    # proxy might not always overwrite is worth more care than a config change
    # made in passing. Production behaves exactly as it did before.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# CSRF origins had no env escape hatch while production was the only deployment
# and the list could be a literal. It needs one now: an origin missing from this
# list fails every POST on the site with a 403 referer check, and that is not a
# thing to discover by shipping a code change to add a domain.
CSRF_TRUSTED_ORIGINS += [
    o.strip() for o in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",")
    if o.strip() and o.strip() not in CSRF_TRUSTED_ORIGINS
]

# Comma-separated addresses ("me@x.com") or whole domains ("@client.com") that
# staging is allowed to mail. Consulted only by AllowlistEmailBackend.
EMAIL_ALLOWLIST = os.environ.get("EMAIL_ALLOWLIST", "")

# Who hears about the system itself (2 Dec 2026): the developer, and only the
# developer. Comma-separated, kept in .env. System alerts (the feed check:
# "this needs fixing") go here on every environment and nowhere else. Mail
# meant for people -- codes, invites, results, certificates, enquiries to the
# team -- is not affected. Unset means alerts go to nobody, never to staff.
OPS_ALERT_EMAILS = [
    a.strip() for a in os.environ.get("OPS_ALERT_EMAILS", "").split(",") if a.strip()
]

EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "True").lower() == "true"
# Never let a slow/unconfigured SMTP host hang a request.
EMAIL_TIMEOUT = int(os.environ.get("EMAIL_TIMEOUT", "10"))
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "GoodTip <no-reply@goodtip.com.au>")
# Where "suggest a charity" notifications go for manual review (deck slide 10).
GOODTIP_TEAM_EMAIL = os.environ.get("GOODTIP_TEAM_EMAIL", "team@goodtip.com.au")
# Google Search Console, read-only (admin_panel.search_console). The key file
# lives on the server, outside the checkout; only its path is set here.
GSC_CREDENTIALS_FILE = os.environ.get("GSC_CREDENTIALS_FILE", "")
GSC_SITE = os.environ.get("GSC_SITE", "sc-domain:goodtip.com.au")
GSC_PUBLIC_ORIGIN = os.environ.get("GSC_PUBLIC_ORIGIN", "https://goodtip.com.au")

# ActiveCampaign (Ian, 18 Dec 2026): the guide sign-up form adds the contact
# to a list and tags them; the tag starts the email with the download link.
# Account URL and API key come from ActiveCampaign > Settings > Developer and
# live in .env only. Until both are set, sign-ups are kept here and sent the
# moment they are (sync_guide_signups, inside run_due_jobs).
ACTIVECAMPAIGN_URL = os.environ.get("ACTIVECAMPAIGN_URL", "").rstrip("/")
ACTIVECAMPAIGN_KEY = os.environ.get("ACTIVECAMPAIGN_KEY", "")
# The list, by its exact name or its numeric id.
ACTIVECAMPAIGN_LIST = os.environ.get("ACTIVECAMPAIGN_LIST", "Good Tip footy fans / waiting list")
# The custom field for "Do you run a tipping comp at work or a club?", by its
# title, personalisation tag or id. Blank: the answer goes on as a tag instead
# (runs-a-comp-yes / runs-a-comp-no).
ACTIVECAMPAIGN_COMP_FIELD = os.environ.get("ACTIVECAMPAIGN_COMP_FIELD", "")

# Absolute base URL used in outbound email links. Defaults per environment so a
# staging invite cannot hand someone a link into production, which would look
# like it worked right up until they acted on live data.
SITE_BASE_URL = os.environ.get(
    "SITE_BASE_URL",
    "https://staging.goodtip.com.au" if IS_STAGING else "https://goodtip.com.au",
)

# Group Recap (docs/ai-group-recap-spec.md) needs no configuration: the
# writer lives in orgs/recaps.py and runs off the database. Nothing to key,
# nothing to bill, nothing to be down.

# NRL fixtures, scores and results come from nrl.com's own draw page — see
# data_sync/scrapers/nrl.py. There is no key and no API-SPORTS settings block
# any more: that client needed a paid key that was never issued, so it never
# ran once, and it was removed on 14 Aug 2026 along with Sportradar and
# Squiggle.

# Stripe (Phase 1: single-destination platform-fee charges via Checkout).
# Left blank until test/live keys are supplied — billing stays dormant if unset.
STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "")
STRIPE_PUBLISHABLE_KEY = os.environ.get("STRIPE_PUBLISHABLE_KEY", "")
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")

JOIN_LINK_MAX_AGE_DAYS = 7

# ---------------------------------------------------------------------------
# STATIC FILES IN DEVELOPMENT: always revalidate.
#
# WhiteNoise serves /static/ with a Last-Modified and no Cache-Control at all,
# which leaves the browser to apply HEURISTIC caching — and Chrome will then
# hold a stylesheet in its memory cache for the rest of a session without ever
# asking whether it changed. The result is a CSS edit that is on disk, in
# staticfiles/, served correctly by curl, and simply not what the page is
# using. It cost two rounds of "the loaders did not change" on 20 Sep 2026
# before the cause was found, and it looks exactly like the code not working.
#
# AUTOREFRESH also matters: WhiteNoise builds its index of files at startup, so
# without it a file added after the server booted is a 404 until a restart.
#
# Both are DEBUG-only. In production the manifest storage hashes every filename
# and the long-lived immutable caching is the entire point of that.
if DEBUG:
    WHITENOISE_AUTOREFRESH = True
    WHITENOISE_MAX_AGE = 0

# Pre-launch staging gate (branded replacement for nginx auth_basic).
# STAGING_GATE=true locks the whole site behind /gate/; credentials are
# "name:password,name:password" pairs (one for the team, one for the client).
# Unset or set to false at launch to open the site.
STAGING_GATE = os.environ.get("STAGING_GATE", "False").lower() == "true"
STAGING_GATE_USERS = os.environ.get("STAGING_GATE_USERS", "")
# Holding mode: with the gate on, show visitors WITHOUT gate access the trailer
# page at "/" plus the public pages on its menu, instead of a bare login wall.
# Off unless asked for; does nothing when STAGING_GATE is off. See staging_gate.
HOLDING_PAGE = os.environ.get("HOLDING_PAGE", "False").lower() == "true"
# Lockdown: the trailer and nothing else, for everyone -- the gate password
# opens nothing and /gate/ itself is closed. Works with or without the gate.
HOLDING_LOCKDOWN = os.environ.get("HOLDING_LOCKDOWN", "False").lower() == "true"
if "test" in sys.argv:
    # Never let a developer's .env lock the test client out of every view;
    # gate tests enable the gate explicitly via override_settings.
    STAGING_GATE = False
    HOLDING_LOCKDOWN = False
    # Manifest storage requires a collectstatic-built manifest, which the test
    # environment doesn't have; hashed URLs aren't what tests assert on anyway.
    STORAGES["staticfiles"] = {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
    }
    # A second database standing in for LIVE, for sysadmin.test_backup only:
    # the generic backup copies from it into the default one. Tests only —
    # nothing outside a test run ever sees this alias.
    DATABASES["backup_source"] = {
        **DATABASES["default"],
        # Tables straight from the models, not the migration history: some
        # data migrations write without naming a database, and would land in
        # the default one.
        "TEST": {"NAME": "test_goodtip_backup_source", "MIGRATE": False},
    }

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        "django": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "data_sync": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}


# Charity logo fetching reaches out to a third-party web server on a daemon
# thread (see catalog.logos.backfill_in_background). That is right in
# production and wrong under `manage.py test`: the thread outlives the test's
# transaction, so it wakes to find the charity row rolled away and logs a
# DatabaseError traceback into every run — and each one is a real network call
# to a stranger's site from CI. Off during tests, on everywhere else.
CHARITY_LOGO_FETCH = "test" not in sys.argv
