"""Landing pages: the HQ screens that make them, and the public page itself.

See admin_panel/landing.py for the templates and the section model, and
LandingPage for the row. Public address: /go/<slug>/.
"""
import json
import os
import uuid

from django.contrib import messages
from django.core.files.storage import default_storage
from django.db.models import Count, F
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from sysadmin import access
from sysadmin.guards import requires

from . import landing
from . import seo as seo_engine
from .models import LandingPage, Redirect
from .views import _fill_seo, _hq_page

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
IMAGE_MAX_BYTES = 10 * 1024 * 1024


# ---------------------------------------------------------------------------
# HQ
# ---------------------------------------------------------------------------
def _signups_by_source() -> dict:
    from accounts.models import LaunchSignup

    rows = (LaunchSignup.objects.filter(source_page__startswith="landing:")
            .values("source_page").annotate(n=Count("id")))
    return {r["source_page"]: r["n"] for r in rows}


@requires("landing.edit")
def landing_list(request):
    pages = list(LandingPage.objects.all())
    signups = _signups_by_source()
    for p in pages:
        p.signups = signups.get(p.source_tag, 0)
        p.share_url = request.build_absolute_uri(p.get_absolute_url())
        p.template_label = landing.TEMPLATES.get(p.template, {}).get("label", p.template)
    return _hq_page(request, "admin/hub/hq/landing_list.html", {
        "title": "Landing pages",
        "pages": pages,
        "live": sum(1 for p in pages if p.is_published),
        "drafts": sum(1 for p in pages if not p.is_published),
        "signups": sum(p.signups for p in pages),
    })


@requires("landing.edit", lambda r: f"New landing page: {r.POST.get('name', '').strip() or 'untitled'}")
def landing_new(request):
    if request.method == "POST":
        name = (request.POST.get("name") or "").strip()[:160]
        template = request.POST.get("template")
        if template not in landing.TEMPLATES:
            messages.error(request, "Pick a template to start from.")
        elif not name:
            messages.error(request, "Give the page a name.")
        else:
            page = LandingPage.objects.create(
                name=name,
                slug=LandingPage.unique_slug(request.POST.get("slug") or name),
                template=template,
                content=landing.starter_content(template),
                created_by=request.user, updated_by=request.user,
            )
            messages.success(request, "Page created as a draft. Replace the sample words, then publish.")
            return redirect("admin:hq_landing_edit", page.pk)
    return _hq_page(request, "admin/hub/hq/landing_new.html", {
        "title": "New landing page",
        "templates": [
            {"key": k, **v, "section_labels": [landing.SECTION_TYPES[s["type"]]["label"]
                                               for s in v["sections"] if s.get("on", True)]}
            for k, v in landing.TEMPLATES.items()
        ],
        "picked": request.POST.get("template", ""),
        "name": request.POST.get("name", ""),
    })


def _save_image(upload) -> str:
    suffix = os.path.splitext(upload.name or "")[1].lower()
    if suffix not in IMAGE_SUFFIXES:
        raise ValueError("Pictures must be JPG, PNG, WebP or GIF.")
    if upload.size > IMAGE_MAX_BYTES:
        raise ValueError("That picture is over 10 MB. Try a smaller one.")
    return default_storage.save(f"landing/{uuid.uuid4().hex[:12]}{suffix}", upload)


def _editor_rows(page) -> list:
    """Each section with what the editor needs to draw it."""
    rows = []
    for i, sec in enumerate(page.content or []):
        spec = landing.SECTION_TYPES.get(sec.get("type"))
        if not spec:
            continue
        fields = []
        for f in spec["fields"]:
            fields.append({
                "key": f, "label": landing.FIELD_LABELS.get(f, f),
                "value": sec.get(f, ""), "long": f in landing.LONG_FIELDS,
                "is_image": f == "image", "is_check": f == "flip",
                "is_url": f == "cta_url",
                "image_url": default_storage.url(sec["image"]) if f == "image" and sec.get("image") else "",
            })
        items = []
        if spec["items"]:
            have = sec.get("items") or []
            # The ones in use, then two spare rows (never past the cap), so
            # adding one needs no script.
            n = min(spec["items"], max(len(have) + 2, 3))
            for k in range(n):
                it = have[k] if k < len(have) else {"title": "", "text": ""}
                items.append({"n": k, **it})
        rows.append({
            "i": i, "type": sec["type"], "label": spec["label"], "on": sec.get("on", True),
            "fields": fields, "items": items,
            "item_title": spec.get("item_title", ""), "item_text": spec.get("item_text", ""),
            "item_long": sec["type"] in ("cards", "steps", "faq"),
        })
    return rows


@requires("landing.edit", lambda r: f"Edit landing page: {r.POST.get('name', '').strip() or 'untitled'}")
def landing_edit(request, page_id: int):
    page = get_object_or_404(LandingPage, pk=page_id)
    if request.method == "POST":
        try:
            content = landing.read_sections(request.POST, request.FILES, page.content or [], _save_image)
        except ValueError as e:
            messages.error(request, str(e))
            return redirect("admin:hq_landing_edit", page.pk)

        add = request.POST.get("add_section") if request.POST.get("add") else None
        if add in landing.SECTION_TYPES:
            content.append(landing.blank_section(add))
        # Move / remove buttons post the section's on-screen index.
        jump = None
        move = (request.POST.get("move") or "").split(":")
        if len(move) == 2 and move[0].isdigit():
            i = int(move[0])
            j = i - 1 if move[1] == "up" else i + 1
            if 0 <= i < len(content) and 0 <= j < len(content):
                content[i], content[j] = content[j], content[i]
                jump = j
        drop = request.POST.get("remove")
        if drop and drop.isdigit() and int(drop) < len(content):
            content.pop(int(drop))

        page.content = content
        page.name = (request.POST.get("name") or page.name).strip()[:160]
        notes = []
        wanted = LandingPage.unique_slug(request.POST.get("slug") or page.slug, exclude_pk=page.pk)
        if wanted != page.slug:
            old_path = page.get_absolute_url()
            page.slug = wanted
            if page.is_published:
                # Anything already pointing at the old address — an ad, a
                # shared link — keeps landing.
                Redirect.objects.update_or_create(old_path=old_path, defaults={
                    "new_path": page.get_absolute_url(), "is_permanent": True,
                    "note": f"Landing page {page.name} moved", "created_by": request.user,
                })
                notes.append(f"{old_path} now redirects here.")
        if "is_published" in request.POST or request.POST.get("publish_marker"):
            page.is_published = bool(request.POST.get("is_published"))
        _fill_seo(request, page)
        page.updated_by = request.user
        page.save()
        what = ("Section added at the bottom." if add else
                 "Section removed." if drop else
                 "Moved." if jump is not None else "Saved.")
        messages.success(request, " ".join([what, *notes]))
        if request.POST.get("then") == "view":
            return redirect(page.get_absolute_url())
        anchor = f"s{len(content) - 1}" if add else (f"s{jump}" if jump is not None else "top")
        return redirect(f"{request.path}#{anchor}")

    return _hq_page(request, "admin/hub/hq/landing_edit.html", {
        "title": page.name,
        "page": page,
        "rows": _editor_rows(page),
        "section_types": [(k, v["label"]) for k, v in landing.SECTION_TYPES.items()],
        "share_url": request.build_absolute_uri(page.get_absolute_url()),
        "template_label": landing.TEMPLATES.get(page.template, {}).get("label", page.template),
        "default_title": page.headline,
        "default_description": landing.first_text(page.content or []),
    })


@requires("landing.edit", "Duplicate a landing page")
@require_POST
def landing_duplicate(request, page_id: int):
    src = get_object_or_404(LandingPage, pk=page_id)
    copy = LandingPage.objects.create(
        name=f"{src.name} (copy)"[:160],
        slug=LandingPage.unique_slug(f"{src.slug}-copy"),
        template=src.template, content=src.content,
        meta_title=src.meta_title, meta_description=src.meta_description,
        og_title=src.og_title, og_description=src.og_description, og_image=src.og_image,
        robots_index=src.robots_index, robots_follow=src.robots_follow,
        created_by=request.user, updated_by=request.user,
    )
    messages.success(request, "Copied as a draft. Change what differs, then publish.")
    return redirect("admin:hq_landing_edit", copy.pk)


@requires("landing.edit", "Publish or unpublish a landing page")
@require_POST
def landing_toggle(request, page_id: int):
    page = get_object_or_404(LandingPage, pk=page_id)
    page.is_published = not page.is_published
    page.updated_by = request.user
    page.save(update_fields=["is_published", "updated_by", "updated_at"])
    messages.success(request, f"{page.name} is {'live' if page.is_published else 'a draft again'}.")
    return redirect("admin:hq_landing")


@requires("landing.edit", "Delete a landing page")
@require_POST
def landing_delete(request, page_id: int):
    page = get_object_or_404(LandingPage, pk=page_id)
    name = page.name
    page.delete()
    messages.success(request, f"{name} deleted.")
    return redirect("admin:hq_landing")


# ---------------------------------------------------------------------------
# Public
# ---------------------------------------------------------------------------
def _faq_schema(sections) -> str:
    """FAQPage structured data, so Google can show the questions under the
    result. Built from the same rows the page draws."""
    qa = []
    for s in sections:
        if s.get("type") == "faq" and s.get("on"):
            for it in s.get("items") or []:
                if it.get("title") and it.get("text"):
                    qa.append({"@type": "Question", "name": it["title"],
                               "acceptedAnswer": {"@type": "Answer", "text": it["text"]}})
    if not qa:
        return ""
    data = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": qa}
    # </ cannot close the script tag from inside a string.
    return json.dumps(data).replace("</", "<\\/")


def landing_page(request, slug: str):
    page = LandingPage.objects.filter(slug=slug).first()
    is_admin = access.is_admin(request.user)
    if page is None or (not page.is_published and not is_admin):
        raise Http404("No such page")

    sections = []
    for s in page.content or []:
        if not s.get("on", True):
            continue
        s = dict(s)
        if s.get("image"):
            try:
                s["image_url"] = default_storage.url(s["image"])
            except Exception:  # noqa: BLE001 — a missing file is a missing picture, not a 500
                s["image_url"] = ""
        for key in ("body",):
            if s.get(key):
                s[key + "_html"] = landing.render_text(s[key])
        sections.append(s)

    if page.is_published and not is_admin and request.method == "GET":
        LandingPage.objects.filter(pk=page.pk).update(views=F("views") + 1)

    from accounts.views import launch_signup_context
    from accounts import waitlist

    tpl = landing.TEMPLATES.get(page.template, {})
    response = render(request, "public/landing_page.html", {
        "page": page,
        "sections": sections,
        "join": landing.JOIN,
        "minimal_nav": tpl.get("minimal_nav", False),
        "faq_schema": _faq_schema(sections),
        "meta_title": page.meta_title or page.headline,
        "meta_description": page.meta_description or landing.first_text(page.content or []),
        "is_preview": not page.is_published,
        "wl_source": page.source_tag,
        "wl_member": waitlist.current_member(request),
        **launch_signup_context(),
    })
    response.content = seo_engine.apply_to_html(
        response.content.decode(), page, request=request,
    ).encode()
    if not page.is_published:
        response["X-Robots-Tag"] = "noindex"
    return response
