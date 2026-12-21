"""Guides: the PDF at a fixed address, and the reusable sign-up form
(Ian, 18 Dec 2026). Models: admin_panel.models.Guide, GuideSignup.

    /guides/<slug>/          the PDF, inline, noindex, never in the sitemap
    /guides/<slug>/signup/   the form's POST

Both are open behind the coming-soon trailer (goodtip.staging_gate): the
email's download link and the form on the coming-soon page must work for
people without the gate password.
"""
from __future__ import annotations

import re

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.http import FileResponse, Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .models import Guide, GuideSignup

CONSENT = "Send me the guide and Good Tip updates"
UTM_KEYS = ("utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content")
NOINDEX = "noindex, nofollow"


def guide_file(request, slug: str):
    guide = get_object_or_404(Guide, slug=slug)
    if not guide.file:
        raise Http404("No file uploaded yet")
    try:
        fh = guide.file.open("rb")
    except FileNotFoundError:
        raise Http404("File missing") from None
    name = guide.file_name or f"{guide.slug}.pdf"
    resp = FileResponse(fh, content_type="application/pdf", as_attachment=False, filename=name)
    resp["X-Robots-Tag"] = NOINDEX
    # The file behind the address changes; a browser or proxy must ask again
    # rather than hand out last month's signings.
    resp["Cache-Control"] = "no-cache"
    return resp


def _reply(request, ok: bool, guide: Guide | None, error: str = ""):
    from accounts.form_replies import wants_json

    if wants_json(request):
        from django.http import JsonResponse

        if ok:
            return JsonResponse({"ok": True, "title": "You're in.", "message": guide.thanks_message})
        return JsonResponse({"ok": False, "error": error})
    # Without script: back to the page, which shows the thank-you (or the
    # error) where the form was.
    back = request.POST.get("next") or "/"
    if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        back = "/"
    back = back.split("#")[0]
    sep = "&" if "?" in back else "?"
    state = "thanks" if ok else "error"
    return HttpResponseRedirect(f"{back}{sep}guide_{state}={guide.slug if guide else ''}#guide-{guide.slug if guide else ''}")


@require_POST
def guide_signup(request, slug: str):
    guide = Guide.objects.filter(slug=slug, form_on=True).first()
    if guide is None:
        raise Http404
    if (request.POST.get("website") or "").strip():
        # The hidden field only a bot fills in. Thank it and keep nothing.
        return _reply(request, True, guide)
    email = (request.POST.get("email") or "").strip().lower()[:254]
    try:
        validate_email(email)
    except ValidationError:
        return _reply(request, False, guide, "That email address doesn't look right.")
    if request.POST.get("consent") != "yes":
        return _reply(request, False, guide, "Tick the box so we can send you the guide.")
    runs = request.POST.get("runs_comp") or ""
    signup = GuideSignup.objects.create(
        guide=guide,
        email=email,
        first_name=" ".join((request.POST.get("first_name") or "").split())[:80],
        runs_comp=runs if runs in ("yes", "no") else "",
        consent_text=CONSENT,
        source=(request.POST.get("source") or "")[:200],
        utm={k: (request.POST.get(k) or "")[:120] for k in UTM_KEYS if request.POST.get(k)},
    )
    # Straight away when ActiveCampaign is set up, so the email lands within
    # the minute; if it is slow or down, the job sends it later.
    from . import activecampaign

    activecampaign.send_one(signup)
    return _reply(request, True, guide)


# ---------------------------------------------------------------------------
# Showing the form
# ---------------------------------------------------------------------------

def render_form(request, guide: Guide, source: str, preview: bool = False) -> str:
    state = ""
    if preview:
        pass
    elif request.GET.get("guide_thanks") == guide.slug:
        state = "thanks"
    elif request.GET.get("guide_error") == guide.slug:
        state = "error"
    return render_to_string("partials/_guide_form.html", {
        "guide": guide, "source": source, "state": state, "consent": CONSENT, "preview": preview,
        "next": request.get_full_path().split("?")[0],
        "utm": {k: request.GET.get(k, "")[:120] for k in UTM_KEYS if request.GET.get(k)},
    }, request=request)


MARKER = re.compile(r"(?:<p>\s*)?\[\[guide:([a-z0-9-]+)\]\](?:\s*</p>)?")
# A hand-made callout box with no box inside it, whose link carries the
# guide's campaign: Ian's signings story ends with exactly this.
CALLOUT = re.compile(
    r'<div class="gt-callout"[^>]*>(?:(?!<div\b).)*?utm_campaign=([a-z0-9-]+)(?:(?!<div\b).)*?</div>',
    re.S | re.I,
)


def weave_guide_forms(html: str, request, source: str = "") -> str:
    """Put the guide form where a story asks for it: [[guide:<slug>]], or in
    place of a .gt-callout box linked with utm_campaign=<the guide's tag>."""
    if not html or ("[[guide:" not in html and "gt-callout" not in html):
        return html
    guides = {g.slug: g for g in Guide.objects.filter(form_on=True)}
    by_tag = {g.ac_tag: g for g in guides.values()}

    def marker(m):
        g = guides.get(m.group(1))
        return render_form(request, g, source) if g else ""

    def callout(m):
        g = by_tag.get(m.group(1)) or guides.get(m.group(1))
        return render_form(request, g, source) if g else m.group(0)

    html = MARKER.sub(marker, html)
    return CALLOUT.sub(callout, html)


def coming_soon_form(request) -> str:
    g = Guide.objects.filter(form_on=True, on_coming_soon=True).first()
    return render_form(request, g, "coming-soon") if g else ""
