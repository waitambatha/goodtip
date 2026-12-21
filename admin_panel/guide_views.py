"""HQ > Guides (Ian, 18 Dec 2026): each guide's PDF, words and
ActiveCampaign tag, and who has signed up. Uploading a new PDF swaps it behind
the same /guides/<slug>/ address. Public side: admin_panel.guides."""
import csv

from django.contrib import messages
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from sysadmin.guards import requires

from . import activecampaign
from .models import Guide, GuideSignup
from .views import _hq_page

MAX_PDF = 40 * 1024 * 1024
TEXT_FIELDS = ("title", "heading", "blurb", "button_label", "thanks", "file_name")


def _public_origin(request):
    """The address people are sent: the live site's, whichever host HQ is on,
    except on staging, where the staging copy is the one that works."""
    from django.conf import settings

    if getattr(settings, "GOODTIP_ENV", "") == "staging":
        return request.build_absolute_uri("/").rstrip("/")
    return "https://goodtip.com.au"


def _size(n):
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(1, round(n / 1024))} KB"


def _shown_on(guide):
    from .models import NewsPost

    return list(
        NewsPost.objects.filter(
            Q(body__contains=f"[[guide:{guide.slug}]]") | Q(body__contains=f"utm_campaign={guide.ac_tag}")
        ).order_by("-published_at").values("title", "slug", "is_published")[:12]
    )


@requires("landing.edit")
def guides_list(request):
    from .guides import render_form

    guides = list(Guide.objects.annotate(
        n=Count("signups"),
        waiting=Count("signups", filter=Q(signups__synced_at__isnull=True)),
        failing=Count("signups", filter=Q(signups__synced_at__isnull=True) & ~Q(signups__last_error="")),
    ))
    origin = _public_origin(request)
    for g in guides:
        # The link that goes in the email is always the live site's; "Open"
        # opens the copy on whichever site this is (staging's, when testing).
        g.public_url = f"https://goodtip.com.au/guides/{g.slug}/"
        g.open_url = f"{origin}/guides/{g.slug}/"
        g.preview_html = render_form(request, g, "", preview=True)
        g.stories = _shown_on(g)
        g.size = ""
        if g.file:
            try:
                g.size = _size(g.file.size)
            except (FileNotFoundError, OSError):
                g.missing = True
    # One guide at a time (?guide=<slug>); the first when none is asked for.
    want = request.GET.get("guide")
    current = next((g for g in guides if g.slug == want), guides[0] if guides else None)
    recent = GuideSignup.objects.select_related("guide")
    if current:
        recent = recent.filter(guide=current)
    recent = recent[:200]
    samples = request.GET.get("samples") == "1" and current is not None
    if samples:
        recent = _sample_signups(current)
    return _hq_page(request, "admin/hub/hq/guides.html", {
        "title": "Guides", "guides": guides, "g": current, "recent": recent,
        "total": GuideSignup.objects.count(),
        "waiting": GuideSignup.objects.filter(synced_at__isnull=True).count(),
        "configured": activecampaign.is_configured(),
        "origin": origin, "on_staging": origin != "https://goodtip.com.au", "samples": samples,
    })


# Made-up people for ?samples=1: how the table reads once sign-ups arrive.
# Never saved, so never counted and never sent to ActiveCampaign.
SAMPLES = [
    ("Sam", "sam.taylor@example.com", "yes", "news:the-biggest-nrl-signings-for-2027-and-2028", 4, "sent"),
    ("Priya", "priya.n@example.com", "no", "coming-soon", 18, "sent"),
    ("", "footyfan88@example.com", "", "news:the-biggest-nrl-signings-for-2027-and-2028", 45, "saved"),
    ("Big Dave", "dave@example.com.au", "yes", "coming-soon", 95, "retry"),
    ("Mia", "mia.wong@example.com", "yes", "news:the-biggest-nrl-signings-for-2027-and-2028", 60 * 5, "sent"),
    ("Tom", "tom.h@example.com", "no", "news:the-biggest-nrl-signings-for-2027-and-2028", 60 * 26, "sent"),
    ("Lena", "lena.k@example.com", "", "coming-soon", 60 * 50, "sent"),
]


def _sample_signups(guide):
    from datetime import timedelta

    now = timezone.now()
    rows = []
    for name, email, comp, source, mins, state in SAMPLES:
        at = now - timedelta(minutes=mins)
        rows.append(GuideSignup(
            guide=guide, first_name=name, email=email, runs_comp=comp, source=source, created_at=at,
            synced_at=at + timedelta(seconds=2) if state == "sent" else None,
            last_error="ActiveCampaign said 503 (sample)" if state == "retry" else "",
        ))
    return rows


def _apply(request, guide: Guide) -> str:
    """Copy the form onto `guide`; returns an error, or ""."""
    for f in TEXT_FIELDS:
        if f in request.POST:
            setattr(guide, f, request.POST.get(f, "").strip()[: Guide._meta.get_field(f).max_length or 2000])
    if "ac_tag" in request.POST:
        guide.ac_tag = slugify(request.POST.get("ac_tag", ""))[:120]
    guide.form_on = request.POST.get("form_on") == "1"
    guide.on_coming_soon = request.POST.get("on_coming_soon") == "1"
    if not guide.title or not guide.ac_tag:
        return "A guide needs a title and an ActiveCampaign tag."
    pdf = request.FILES.get("file")
    if pdf:
        head = pdf.read(1024)
        pdf.seek(0)
        if b"%PDF-" not in head:
            return "That file is not a PDF."
        if pdf.size > MAX_PDF:
            return "That PDF is over 40 MB."
        old = guide.file.name if guide.file else ""
        guide.file.save(f"{guide.slug}.pdf", pdf, save=False)
        guide.file_updated_at = timezone.now()
        if not guide.file_name:
            guide.file_name = pdf.name[:200]
        if old and old != guide.file.name:
            guide.file.storage.delete(old)
    return ""


@require_POST
@requires("landing.edit")
def guide_save(request, guide_id: int):
    guide = get_object_or_404(Guide, pk=guide_id)
    error = _apply(request, guide)
    if error:
        messages.error(request, error)
    else:
        if guide.on_coming_soon:
            Guide.objects.exclude(pk=guide.pk).update(on_coming_soon=False)
        guide.save()
        messages.success(request, "New PDF is live at the same link." if request.FILES.get("file")
                         else f"Saved {guide.title}.")
    tab = request.POST.get("tab")
    tab = tab if tab in ("pdf", "form", "where", "settings") else "pdf"
    return redirect(reverse("admin:hq_guides") + f"?guide={guide.slug}#{tab}")


@require_POST
@requires("landing.edit")
def guide_new(request):
    slug = slugify(request.POST.get("slug") or request.POST.get("title") or "")[:80]
    if not slug or Guide.objects.filter(slug=slug).exists():
        messages.error(request, "Pick an address that no other guide uses.")
        return redirect("admin:hq_guides")
    guide = Guide(slug=slug, form_on=False)
    error = _apply(request, guide)
    if error:
        messages.error(request, error)
        return redirect("admin:hq_guides")
    if guide.on_coming_soon:
        Guide.objects.update(on_coming_soon=False)
    guide.save()
    messages.success(request, f"Added {guide.title}. Its PDF lives at /guides/{guide.slug}/.")
    return redirect(reverse("admin:hq_guides") + f"?guide={guide.slug}#pdf")


@require_POST
@requires("landing.edit")
def guide_retry(request):
    """Send every waiting sign-up again now, failures included."""
    if not activecampaign.is_configured():
        messages.error(request, "ActiveCampaign is not connected yet.")
        return redirect("admin:hq_guides")
    GuideSignup.objects.filter(synced_at__isnull=True).update(next_try_at=None, attempts=0)
    sent, failed = activecampaign.send_due()
    if failed:
        messages.error(request, f"{sent} sent, {failed} still failing. The reason is on each row.")
    else:
        messages.success(request, f"{sent} sent to ActiveCampaign.")
    return redirect("admin:hq_guides")


@requires("landing.edit")
def guide_export(request):
    rows = GuideSignup.objects.select_related("guide")
    slug = request.GET.get("guide")
    if slug:
        rows = rows.filter(guide__slug=slug)
    resp = HttpResponse(content_type="text/csv")
    resp["Content-Disposition"] = f'attachment; filename="guide-signups{"-" + slug if slug else ""}.csv"'
    w = csv.writer(resp)
    w.writerow(["Signed up", "Guide", "Email", "First name", "Runs a tipping comp", "Where", "Sent to ActiveCampaign"])
    for s in rows:
        w.writerow([
            timezone.localtime(s.created_at).strftime("%Y-%m-%d %H:%M"), s.guide.title, s.email, s.first_name,
            s.get_runs_comp_display() if s.runs_comp else "", s.source,
            timezone.localtime(s.synced_at).strftime("%Y-%m-%d %H:%M") if s.synced_at else "",
        ])
    return resp
