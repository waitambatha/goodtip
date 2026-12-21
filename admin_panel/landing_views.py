"""Landing pages: the HQ screens that make them, and the public pages.

See admin_panel/landing.py for the templates and the blocks, and LandingPage
for the row. Public addresses (Ian's brief, 8 Dec 2026):

    /<slug>/                      the page, at the site root
    /footy-tipping/<audience>/    every live page made for one audience
    /go/<slug>/                   the first addresses (8 Dec), now a 301
"""
import json
import re
import os
import uuid

from django.contrib import messages
from django.core.files.storage import default_storage
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.db.models import Count, F
from django.http import Http404, HttpResponsePermanentRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from sysadmin import access
from sysadmin.guards import requires

from . import landing
from . import seo as seo_engine
from .models import Audience, LandingLead, LandingPage, NewsPost, Redirect, slug_taken_by_site
from .sanitize import sanitize_editor_html
from .views import _fill_seo, _hq_page

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".svg"}
IMAGE_MAX_BYTES = 10 * 1024 * 1024
PDF_MAX_BYTES = 25 * 1024 * 1024
UTM_KEYS = ("utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content")


# ---------------------------------------------------------------------------
# HQ
# ---------------------------------------------------------------------------
def _signups_by_source() -> dict:
    from accounts.models import LaunchSignup

    rows = (LaunchSignup.objects.filter(source_page__startswith="landing:")
            .values("source_page").annotate(n=Count("id")))
    return {r["source_page"]: r["n"] for r in rows}


def _template_label(key: str) -> str:
    return landing.TEMPLATES.get(key, {}).get("label", key)


@requires("landing.edit")
def landing_list(request):
    pages = list(LandingPage.objects.select_related("audience").annotate(lead_count=Count("leads")).order_by("-updated_at"))
    signups = _signups_by_source()
    for p in pages:
        p.signups = signups.get(p.source_tag, 0)
        p.share_url = request.build_absolute_uri(p.get_absolute_url())
        p.template_label = _template_label(p.template)
        p.warnings = sum(1 for c in landing.checks(p) if not c["ok"])
    return _hq_page(request, "admin/hub/hq/landing_list.html", {
        "title": "Landing pages",
        "pages": pages,
        "live": sum(1 for p in pages if p.is_published),
        "drafts": sum(1 for p in pages if not p.is_published),
        "signups": sum(p.signups for p in pages),
        "needs_look": sum(1 for p in pages if p.warnings),
        "template_choices": landing.TEMPLATE_CHOICES,
        "audiences": Audience.objects.all(),
    })


def _from_story(story: NewsPost) -> list:
    """A page's blocks made from a News & blog story, for moving the three
    early drafts across (brief: "rebuild these three in it")."""
    content = landing.starter_content("guide")
    hero = content[0]
    hero.update({"headline": story.title, "headline_accent": "", "sub": story.excerpt or "",
                 "image": story.image.name if story.image else "", "image_alt": story.image_alt or ""})
    body = landing.blank_section("html")
    body["html"] = sanitize_editor_html(story.body or "")
    return [hero, body, content[-1]]


@requires("landing.edit", lambda r: f"New landing page: {r.POST.get('name', '').strip() or 'untitled'}")
def landing_new(request):
    stories = NewsPost.objects.order_by("-updated_at")[:200]
    if request.method == "POST":
        name = (request.POST.get("name") or "").strip()[:160]
        template = request.POST.get("template")
        story = None
        if (request.POST.get("story") or "").isdigit():
            story = NewsPost.objects.filter(pk=int(request.POST["story"])).first()
        if template not in landing.TEMPLATES:
            messages.error(request, "Pick a template to start from.")
        elif not name and not story:
            messages.error(request, "Give the page a name.")
        else:
            name = name or story.title[:160]
            audience = Audience.objects.filter(pk=request.POST.get("audience") or 0).first()
            slug_source = request.POST.get("slug") or (story.slug if story else name)
            page = LandingPage.objects.create(
                name=name,
                slug=LandingPage.unique_slug(slug_source),
                template=template,
                audience=audience,
                primary_keyword=(request.POST.get("primary_keyword") or "").strip()[:120],
                # The women's competitions get the pink glow (brief, "Women's
                # competitions version").
                glow="pink" if ("aflw" in name.lower() or "nrlw" in name.lower()) else "lime",
                content=_from_story(story) if story else landing.starter_content(template),
                created_by=request.user, updated_by=request.user,
            )
            if story:
                page.redirect_from = story.get_absolute_url()
                for f in ("meta_title", "meta_description", "og_title", "og_description"):
                    setattr(page, f, getattr(story, f, "") or "")
                page.save()
                messages.success(request, f"Built from “{story.title}” as a draft. When you publish it, "
                                          f"{page.redirect_from} will send people here.")
            else:
                messages.success(request, "Page created as a draft. Replace the sample words, then publish.")
            return redirect("admin:hq_landing_edit", page.pk)
    return _hq_page(request, "admin/hub/hq/landing_new.html", {
        "title": "New landing page",
        "templates": [
            {"key": k, **v,
             "section_labels": [landing.SECTION_TYPES[s["type"]]["label"]
                                for s in v["sections"] if s.get("on", True)],
             # (type, label) pairs: the picker draws each template's shape from them.
             "shape": [(s["type"], landing.SECTION_TYPES[s["type"]]["label"])
                       for s in v["sections"] if s.get("on", True)]}
            for k, v in landing.TEMPLATES.items()
        ],
        "audiences": Audience.objects.filter(is_active=True),
        "stories": stories,
        "picked": request.POST.get("template", ""),
        "name": request.POST.get("name", ""),
        "keyword": request.POST.get("primary_keyword", ""),
        "audience_id": request.POST.get("audience", ""),
    })


def _save_file(upload, kind) -> str:
    suffix = os.path.splitext(upload.name or "")[1].lower()
    if kind == "file":
        if suffix != ".pdf":
            raise ValueError("The download must be a PDF.")
        if upload.size > PDF_MAX_BYTES:
            raise ValueError("That PDF is over 25 MB. Try a smaller one.")
        return default_storage.save(f"landing/files/{uuid.uuid4().hex[:12]}.pdf", upload)
    if suffix not in IMAGE_SUFFIXES:
        raise ValueError("Pictures must be JPG, PNG, WebP, AVIF, GIF or SVG.")
    if upload.size > IMAGE_MAX_BYTES:
        raise ValueError("That picture is over 10 MB. Try a smaller one.")
    if suffix in WEBP_FROM:
        # Brief: "served as WebP or AVIF with JPG fallback". The upload is kept
        # as the fallback, and a WebP beside it (at most 1600 px wide, the
        # hero size) is what modern browsers fetch. Only pictures under
        # landing/img/ have one, so older uploads never point at a missing file.
        name = default_storage.save(f"landing/img/{uuid.uuid4().hex[:12]}{suffix}", upload)
        try:
            _write_webp(upload, name)
        except Exception:  # noqa: BLE001 — no WebP means the original is served, not a failed save
            pass
        return name
    return default_storage.save(f"landing/{uuid.uuid4().hex[:12]}{suffix}", upload)


WEBP_FROM = {".jpg", ".jpeg", ".png"}


def _write_webp(upload, name: str) -> None:
    from io import BytesIO

    from django.core.files.base import ContentFile
    from PIL import Image, ImageOps

    upload.seek(0)
    with Image.open(upload) as im:
        im = ImageOps.exif_transpose(im)
        if im.width > 1600:
            im = im.resize((1600, round(im.height * 1600 / im.width)), Image.LANCZOS)
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
        out = BytesIO()
        im.save(out, "WEBP", quality=80, method=4)
    default_storage.save(webp_name(name), ContentFile(out.getvalue()))


def webp_name(name: str) -> str:
    return os.path.splitext(name)[0] + ".webp"


def webp_url(value: str) -> str:
    """The WebP made beside an uploaded picture, or "" when there is none."""
    if value and value.startswith("landing/img/") and os.path.splitext(value)[1].lower() in WEBP_FROM:
        return file_url(webp_name(value))
    return ""


def file_url(value: str) -> str:
    """A stored block picture or file as an address. A value that already is
    one (a picture chosen from Images & videos) is used as it is."""
    if not value:
        return ""
    if value.startswith("/") or value.startswith("http"):
        return value
    try:
        return default_storage.url(value)
    except Exception:  # noqa: BLE001 — a missing file is a missing picture, not a 500
        return ""


def _library_images() -> list:
    """Pictures from Images & videos, for the "choose from the library" list."""
    try:
        from sysadmin import media_library as lib
        assets = [a for a in lib.site_assets() + lib.uploaded_assets() if a.kind == "image" and a.url]
    except Exception:  # noqa: BLE001 — the picker is a convenience; uploading still works
        return []
    return [{"url": a.url, "label": f"{a.name}{' · ' + a.owner_label if a.owner_label else ''}"[:90]}
            for a in assets[:400]]


def _editor_rows(page) -> list:
    """Each block with what the editor needs to draw it."""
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
                "is_image": f == "image", "is_file": f == "file", "is_check": f in landing.CHECK_FIELDS,
                "is_url": f in landing.URL_FIELDS, "is_html": f == "html",
                "file_url": file_url(sec.get(f, "")) if f in ("image", "file") else "",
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
            "i": i, "type": sec["type"], "label": spec["label"], "help": spec.get("help", ""),
            "summary": _summary(sec, fields),
            "fixed": spec.get("fixed", False), "on": sec.get("on", True),
            "fields": fields, "items": items,
            "item_title": spec.get("item_title", ""), "item_text": spec.get("item_text", ""),
            "item_long": sec["type"] in ("features", "steps", "faq", "choose", "stats"),
            "has_item_text": bool(spec.get("item_text")),
        })
    return rows


def _summary(sec, fields) -> str:
    """A few words that tell one section from another in the editor's list:
    its heading if it has one, else the first words it holds."""
    for key in ("headline", "heading", "title", "eyebrow"):
        v = sec.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
    for f in fields:
        v = f["value"]
        if isinstance(v, str) and v.strip() and not (f["is_image"] or f["is_file"] or f["is_check"] or f["is_html"]):
            return v.strip()
    items = sec.get("items") or []
    if items and isinstance(items[0], dict):
        return (items[0].get("title") or "").strip()
    return ""


EDITOR_TABS = ("page", "sections", "related", "seo", "checks")


def _ids(post, key) -> list:
    return [int(x) for x in post.getlist(key) if str(x).isdigit()]


@requires("landing.edit", lambda r: f"Edit landing page: {r.POST.get('name', '').strip() or 'untitled'}")
def landing_edit(request, page_id: int):
    page = get_object_or_404(LandingPage.objects.select_related("audience"), pk=page_id)
    if request.method == "POST":
        try:
            content = landing.read_sections(request.POST, request.FILES, page.content or [],
                                            _save_file, sanitize_editor_html)
        except ValueError as e:
            messages.error(request, str(e))
            return redirect("admin:hq_landing_edit", page.pk)

        add = request.POST.get("add_section") if request.POST.get("add") else None
        if add in landing.SECTION_TYPES and not landing.SECTION_TYPES[add].get("fixed"):
            content.insert(len(content) - 1 if content and content[-1].get("type") == "cta" else len(content),
                           landing.blank_section(add))
        # Move / remove buttons post the block's on-screen index. The hero and
        # the closing call to action stay where they are (normalise below).
        jump = None
        move = (request.POST.get("move") or "").split(":")
        if len(move) == 2 and move[0].isdigit():
            i = int(move[0])
            j = i - 1 if move[1] == "up" else i + 1
            if 0 < i < len(content) - 1 and 0 < j < len(content) - 1:
                content[i], content[j] = content[j], content[i]
                jump = j
        drop = request.POST.get("remove")
        if drop and drop.isdigit() and 0 < int(drop) < len(content) - 1:
            content.pop(int(drop))
        content = landing.normalise(content)

        page.content = content
        page.name = (request.POST.get("name") or page.name).strip()[:160]
        if request.POST.get("template") in landing.TEMPLATES:
            page.template = request.POST["template"]
        if "audience" in request.POST:
            page.audience = Audience.objects.filter(pk=request.POST.get("audience") or 0).first()
        if "page_fields" in request.POST:
            page.primary_keyword = (request.POST.get("primary_keyword") or "").strip()[:120]
            page.glow = "pink" if request.POST.get("glow") == "pink" else "lime"
            page.is_app_page = bool(request.POST.get("is_app_page"))
            page.show_in_footer = bool(request.POST.get("show_in_footer"))
            page.redirect_from = (request.POST.get("redirect_from") or "").strip()[:300]
        notes = []
        wanted_raw = request.POST.get("slug") or page.slug
        wanted = LandingPage.unique_slug(wanted_raw, exclude_pk=page.pk)
        if wanted != page.slug:
            if wanted != wanted_raw.strip().lower() and slug_taken_by_site(wanted_raw.strip().lower()):
                notes.append(f"/{wanted_raw.strip().lower()}/ is already a page of the site, so this one "
                             f"is /{wanted}/.")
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
        was_live = page.is_published
        if "is_published" in request.POST or request.POST.get("publish_marker"):
            page.is_published = bool(request.POST.get("is_published"))
        if page.is_published and not was_live:
            page.published_at = timezone.now()
        _fill_seo(request, page)
        page.updated_by = request.user
        page.save()
        if "page_fields" in request.POST:
            page.related_pages.set(LandingPage.objects.filter(pk__in=_ids(request.POST, "related_pages"))
                                   .exclude(pk=page.pk)[:3])
            page.related_stories.set(NewsPost.objects.filter(pk__in=_ids(request.POST, "related_stories"))[:3])
        if page.is_published and page.redirect_from:
            note = _redirect_old_address(page, request.user)
            if note:
                notes.append(note)
        what = ("Section added above the closing call to action." if add else
                "Section removed." if drop else
                "Moved." if jump is not None else "Saved.")
        messages.success(request, " ".join([what, *notes]))
        if request.POST.get("then") == "view":
            return redirect(page.get_absolute_url())
        # Back to the same tab, and on Sections to the same section (or the
        # one just added, moved, or next to the one just removed).
        sec = request.POST.get("sec") or ""
        tab = request.POST.get("tab") or ""
        if add:
            anchor = f"s{len(content) - 2}"
        elif jump is not None:
            anchor = f"s{jump}"
        elif drop:
            anchor = f"s{max(0, min(int(drop), len(content) - 1) - 1)}"
        elif tab == "sections" and sec.isdigit():
            anchor = f"s{min(int(sec), max(len(content) - 1, 0))}"
        else:
            anchor = tab if tab in EDITOR_TABS else "page"
        return redirect(f"{request.path}#{anchor}")

    return _hq_page(request, "admin/hub/hq/landing_edit.html", {
        "title": page.name,
        "page": page,
        "rows": _editor_rows(page),
        "section_types": [(k, v["label"]) for k, v in landing.SECTION_TYPES.items() if not v.get("fixed")],
        "share_url": request.build_absolute_uri(page.get_absolute_url()),
        "templates": landing.TEMPLATE_CHOICES,
        "template_label": _template_label(page.template),
        "audiences": Audience.objects.all(),
        "other_pages": LandingPage.objects.exclude(pk=page.pk).order_by("name"),
        "stories": NewsPost.objects.order_by("-updated_at")[:200],
        "related_page_ids": set(page.related_pages.values_list("pk", flat=True)),
        "related_story_ids": set(page.related_stories.values_list("pk", flat=True)),
        "library": _library_images(),
        "checks": landing.checks(page),
        "warn_count": sum(1 for c in landing.checks(page) if not c["ok"]),
        "words": landing.word_count(page.content or []),
        "default_title": page.headline,
        "default_description": landing.first_text(page.content or []),
        "lead_count": page.leads.count(),
    })


def _redirect_old_address(page, user) -> str:
    """Point `redirect_from` (a News draft's address) here, once, when the
    page goes live. Never overwrites a redirect somebody set up by hand."""
    old = page.redirect_from.strip()
    if not old.startswith("/"):
        return ""
    if not old.endswith("/"):
        old += "/"
    if old == page.get_absolute_url():
        return ""
    _row, made = Redirect.objects.get_or_create(old_path=old, defaults={
        "new_path": page.get_absolute_url(), "is_permanent": True,
        "note": f"Moved into landing page {page.name}", "created_by": user,
    })
    # Redirects only answer a 404 (a live route always wins), so the story
    # the page was rebuilt from is taken down, or it would keep being served
    # at its old address as a duplicate of this page.
    retired = 0
    if old.startswith("/news/"):
        retired = NewsPost.objects.filter(slug=old[len("/news/"):].strip("/"), is_published=True).update(is_published=False)
    linked = _relink_stories(old, page.get_absolute_url())
    note = f"{old} now redirects here." if (made or retired) else ""
    if retired:
        note += " The old story is unpublished (kept in News & blog as a draft)."
    if linked:
        note += f" Links in {linked} other stor{'y' if linked == 1 else 'ies'} now point straight here."
    return note.strip()


def _relink_stories(old: str, new: str) -> int:
    """Brief: "Update the internal links in other stories to point straight to
    the new addresses." Rewrites href="/news/x/" (and the absolute and
    no-slash forms) in every story body, so readers skip the redirect hop."""
    from django.db.models import Value
    from django.db.models.functions import Replace

    bare = old.rstrip("/")
    forms = [(f'"{old}', f'"{new}'), (f'"{bare}"', f'"{new}"'),
             (f"goodtip.com.au{old}", f"goodtip.com.au{new}"), (f'goodtip.com.au{bare}"', f'goodtip.com.au{new}"')]
    touched = set()
    for before, after in forms:
        qs = NewsPost.objects.filter(body__contains=before)
        touched.update(qs.values_list("pk", flat=True))
        qs.update(body=Replace("body", Value(before), Value(after)))
    return len(touched)


def landing_open(request, slug: str):
    """Open a page's editor by its address, so a link in a document survives
    the page having a different id on each database."""
    page = get_object_or_404(LandingPage, slug=slug)
    return redirect("admin:hq_landing_edit", page.pk)


@requires("landing.edit", "Duplicate a landing page")
@require_POST
def landing_duplicate(request, page_id: int):
    src = get_object_or_404(LandingPage, pk=page_id)
    copy = LandingPage.objects.create(
        name=f"{src.name} (copy)"[:160],
        slug=LandingPage.unique_slug(f"{src.slug}-copy"),
        template=src.template, audience=src.audience, glow=src.glow,
        primary_keyword=src.primary_keyword, content=src.content,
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
    if page.is_published and not page.published_at:
        page.published_at = timezone.now()
    page.updated_by = request.user
    page.save(update_fields=["is_published", "published_at", "updated_by", "updated_at"])
    note = _redirect_old_address(page, request.user) if page.is_published and page.redirect_from else ""
    messages.success(request, f"{page.name} is {'live' if page.is_published else 'a draft again'}. {note}".strip())
    return redirect("admin:hq_landing")


@requires("landing.edit", "Delete a landing page")
@require_POST
def landing_delete(request, page_id: int):
    page = get_object_or_404(LandingPage, pk=page_id)
    name = page.name
    page.delete()
    messages.success(request, f"{name} deleted.")
    return redirect("admin:hq_landing")


@requires("landing.edit", lambda r: "Save landing page audiences")
def landing_audiences(request):
    """The audience list: renamed, recoloured, added to, switched off."""
    if request.method == "POST":
        from django.utils.text import slugify

        for a in Audience.objects.all():
            p = f"a{a.pk}_"
            if request.POST.get(p + "name"):
                a.name = request.POST[p + "name"].strip()[:60]
                a.colour = (request.POST.get(p + "colour") or a.colour)[:7]
                a.ink = "#072F1E" if request.POST.get(p + "ink") == "dark" else "#FFFFFF"
                a.intro = (request.POST.get(p + "intro") or "").strip()[:600]
                a.is_active = bool(request.POST.get(p + "active"))
                order = request.POST.get(p + "order") or "0"
                a.sort_order = int(order) if order.isdigit() else 0
                a.save()
        new = (request.POST.get("new_name") or "").strip()[:60]
        if new:
            base, slug, n = slugify(new)[:50] or "audience", None, 2
            slug = base
            while Audience.objects.filter(slug=slug).exists():
                slug, n = f"{base}-{n}", n + 1
            Audience.objects.create(name=new, slug=slug, colour=(request.POST.get("new_colour") or "#6B34B8")[:7],
                                    ink="#072F1E" if request.POST.get("new_ink") == "dark" else "#FFFFFF",
                                    sort_order=Audience.objects.count())
        messages.success(request, "Audiences saved.")
        return redirect("admin:hq_landing_audiences")
    return _hq_page(request, "admin/hub/hq/landing_audiences.html", {
        "title": "Audiences", "audiences": Audience.objects.annotate(n=Count("pages")).order_by("sort_order", "name"),
    })


# ---------------------------------------------------------------------------
# Public
# ---------------------------------------------------------------------------
def _json(data) -> str:
    # </ cannot close the script tag from inside a string.
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def _schema(request, page, sections, crumbs) -> list:
    """JSON-LD blocks: FAQPage, BreadcrumbList and Organization on every page,
    SoftwareApplication on the app page (brief: "Structured data")."""
    root = request.build_absolute_uri("/").rstrip("/")
    out = [{
        "@context": "https://schema.org", "@type": "BreadcrumbList",
        "itemListElement": [{"@type": "ListItem", "position": n + 1, "name": c["label"],
                             "item": root + c["url"]} for n, c in enumerate(crumbs)],
    }, {
        "@context": "https://schema.org", "@type": "Organization", "name": "Good Tip",
        "url": root + "/", "logo": root + "/static/img/goodtip-logo.png",
        "sameAs": ["https://www.linkedin.com/company/good-tip-australia/",
                   "https://www.instagram.com/goodtip_mate", "https://www.youtube.com/@GoodTip_Australia"],
    }]
    qa = [{"@type": "Question", "name": it["title"], "acceptedAnswer": {"@type": "Answer", "text": it["text"]}}
          for s in sections if s["type"] == "faq" for it in s.get("items") or []
          if it.get("title") and it.get("text")]
    if qa:
        out.append({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": qa})
    if page.is_app_page:
        out.append({"@context": "https://schema.org", "@type": "SoftwareApplication", "name": "Good Tip",
                    "applicationCategory": "SportsApplication", "operatingSystem": "Web, iOS, Android",
                    "offers": {"@type": "Offer", "price": "0", "priceCurrency": "AUD"},
                    "description": page.meta_description or landing.first_text(sections)})
    return [_json(x) for x in out]


def _prepare(sections) -> list:
    """Each live block with what its template needs worked out here."""
    out, chapter, showcase = [], 0, 0
    for i, raw in enumerate(sections):
        if not raw.get("on", True):
            continue
        s = dict(raw)
        s["i"] = i  # its place in the editor, so the admin preview can find it
        t = s["type"]
        s["template"] = f"public/landing/_{t}.html"
        if s.get("image"):
            s["image_url"] = file_url(s["image"])
            s["image_webp"] = webp_url(s["image"])
        if s.get("file"):
            s["file_url"] = file_url(s["file"])
        for key in ("body", "intro") if t not in ("steps", "chapter") else ():
            if s.get(key):
                s[key + "_html"] = landing.render_text(s[key], ordered=(t == "answer"))
        if t == "compare":
            s["rows"] = [{"title": it["title"],
                          "a": landing.cell(landing.split_row(it["text"])[0]),
                          "b": landing.cell(landing.split_row(it["text"])[1])}
                         for it in s.get("items") or []]
        if t == "chapter":
            chapter += 1
            s["number"] = f"{chapter:02d}"
            s["anchor"] = f"chapter-{chapter}"
        if t == "showcase":
            showcase += 1
            s["flip"] = s.get("flip") or showcase % 2 == 0
        if t == "html" and s.get("html"):
            s["html"], s["subtoc"] = _anchor_h2s(s["html"])
        if t in ("text", "answer", "html", "table", "faq", "steps", "compare") and s.get("heading"):
            from django.utils.text import slugify
            s["anchor"] = slugify(s["heading"])[:60] or f"s{len(out)}"
        # Empty optional blocks are not drawn at all.
        if t == "image" and not s.get("image_url"):
            continue
        if t == "quote" and not s.get("text"):
            continue
        if t in ("stats", "faq", "features", "choose", "checklist", "table", "compare") and not s.get("items"):
            continue
        out.append(s)
    # RHYTHM (brief, "Look and feel"): light sections alternate paper and
    # white, and the dark ones (showcase, the call-to-action band, chapter
    # openers) sit between them, so no two dark bands touch.
    light = 0
    dropcap_done = False
    for s in out:
        if s["type"] in DARK_BLOCKS:
            s["tone"] = "dark"
        else:
            s["tone"] = "paper" if light % 2 == 0 else "white"
            light += 1
        if s["type"] == "text" and not dropcap_done and not s.get("heading"):
            s["dropcap"] = True
            dropcap_done = True
    return out


DARK_BLOCKS = {"showcase", "midcta", "chapter"}

_H2 = re.compile(r"<h2(\s[^>]*)?>(.*?)</h2>", re.S | re.I)


def _anchor_h2s(html: str):
    """Give each H2 in imported story text an id, and list them, so a guide
    built from a story still gets its "On this page" contents."""
    from django.utils.html import strip_tags
    from django.utils.text import slugify

    found, used = [], set()

    def add_id(m):
        attrs, inner = m.group(1) or "", m.group(2)
        label = strip_tags(inner).strip()
        if not label:
            return m.group(0)
        anchor = re.search(r'\bid="([^"]+)"', attrs)
        if anchor:
            slug = anchor.group(1)
        else:
            base = slug = slugify(label)[:60] or f"part-{len(found) + 1}"
            n = 2
            while slug in used:
                slug, n = f"{base}-{n}", n + 1
            attrs += f' id="{slug}"'
        used.add(slug)
        found.append({"anchor": slug, "heading": label})
        return f"<h2{attrs}>{inner}</h2>"

    return _H2.sub(add_id, html), found


def _related(page) -> list:
    """Two or three cards: picked pages and stories, else pages for the same
    audience, else the newest live pages."""
    cards = []
    for p in page.related_pages.filter(is_published=True).select_related("audience")[:3]:
        cards.append({"label": p.card_label, "title": p.headline, "url": p.get_absolute_url()})
    for st in page.related_stories.filter(is_published=True)[:3]:
        cards.append({"label": (st.tag or "News").title(), "title": st.title, "url": st.get_absolute_url(),
                      "image": st.image.url if st.image else ""})
    if not cards:
        qs = LandingPage.objects.filter(is_published=True).exclude(pk=page.pk).select_related("audience")
        same = list(qs.filter(audience=page.audience)[:3]) if page.audience_id else []
        for p in same or list(qs[:3]):
            cards.append({"label": p.card_label, "title": p.headline, "url": p.get_absolute_url()})
    return cards[:3]


def _share_url(request, path: str) -> str:
    """The page's own address on the non-www host (brief: "Self-referencing
    canonical on non-www https://goodtip.com.au"). Built by goodtip.canonical,
    the same code that writes every other page's canonical and the sitemap."""
    from goodtip.canonical import canonical_url

    return canonical_url(request, path)


def _share_image(request, page, hero) -> str:
    url = ""
    if page.og_image:
        try:
            url = page.og_image.url
        except ValueError:
            url = ""
    url = url or hero.get("image_url") or ""
    return request.build_absolute_uri(url) if url else ""


def _toc(body) -> list:
    out = []
    for s in body:
        if s["type"] == "chapter":
            continue
        if s.get("anchor") and s.get("heading"):
            out.append({"anchor": s["anchor"], "heading": s["heading"]})
        out.extend(s.get("subtoc") or [])
    return out


def landing_page(request, slug: str):
    page = LandingPage.objects.select_related("audience").filter(slug=slug).first()
    is_admin = access.is_admin(request.user)
    if page is None or (not page.is_published and not is_admin):
        raise Http404("No such page")
    if page.is_published and not is_admin and request.method == "GET":
        LandingPage.objects.filter(pk=page.pk).update(views=F("views") + 1)
    return _render_landing(request, page)


def landing_preview(request, page_id: int):
    """The page as it will look, drawn inside the admin (the list's Preview
    and the editor's live preview, client 21 Dec 2026). GET draws what is
    saved; POST draws the editor's unsaved words. Nothing is ever saved here:
    uploads are ignored (the stored picture stays) and the page object is
    changed in memory only. Read-only, so it is not held for review."""
    if not access.is_admin(request.user) or not access.can(request.user, "landing.edit"):
        raise Http404("No such page")
    page = get_object_or_404(LandingPage.objects.select_related("audience"), pk=page_id)
    if request.method == "POST":
        from django.utils.datastructures import MultiValueDict

        try:
            page.content = landing.read_sections(request.POST, MultiValueDict(), page.content or [],
                                                 lambda *a, **k: "", sanitize_editor_html)
        except ValueError:
            pass
        page.content = landing.normalise(page.content)
        page.name = (request.POST.get("name") or page.name).strip()[:160]
        if request.POST.get("template") in landing.TEMPLATES:
            page.template = request.POST["template"]
        if "audience" in request.POST:
            page.audience = Audience.objects.filter(pk=request.POST.get("audience") or 0).first()
        if "page_fields" in request.POST:
            page.glow = "pink" if request.POST.get("glow") == "pink" else "lime"
    response = _render_landing(request, page)
    response["X-Robots-Tag"] = "noindex"
    response["Cache-Control"] = "no-store"
    return response


def _render_landing(request, page):
    sections = _prepare(page.content or [])
    hero = next((s for s in sections if s["type"] == "hero"), {"type": "hero"})
    body = [s for s in sections if s["type"] not in ("hero", "cta")]
    closing = next((s for s in sections if s["type"] == "cta"), None)
    stats = next((s for s in body if s["type"] == "stats"), None) if page.template in ("landing", "guide") else None
    choose = next((s for s in body if s["type"] == "choose"), None) if page.template == "comparison" else None
    if page.audience_id and page.audience.slug == "workplaces":
        # Brief, page structure 10: "Workplace pages add the founding rate line."
        for s in body:
            if s["type"] == "midcta" and "founding" not in (s.get("text") or "").lower():
                s["founding"] = landing.FOUNDING_LINE
    if stats:
        body.remove(stats)
    if choose:
        body.remove(choose)

    crumbs = [{"label": "Home", "url": "/"}]
    if page.template in ("guide", "ultimate"):
        crumbs.append({"label": "Guides", "url": "/footy-tipping/"})
    elif page.template == "comparison":
        crumbs.append({"label": "Compare", "url": "/footy-tipping/"})
    if page.audience_id and page.template != "landing":
        crumbs.append({"label": page.audience.name, "url": page.audience.get_absolute_url()})
    crumbs.append({"label": page.name, "url": page.get_absolute_url()})

    from accounts import waitlist
    from accounts.views import launch_signup_context

    response = render(request, "public/landing_page.html", {
        "page": page,
        "kind": page.template,
        "hero": hero,
        "stats": stats,
        "choose": choose,
        "body": body,
        "closing": closing,
        # Brief: the closing band always ends "This season, a charity tops the
        # ladder." Added under the button unless the band already says it.
        "closing_says_charity": bool(closing) and "charity tops the ladder" in " ".join(
            str(closing.get(k, "")) for k in ("heading", "headline_accent", "text")).lower(),
        "crumbs": crumbs,
        "audiences": Audience.objects.filter(is_active=True),
        "related": _related(page),
        "toc": _toc(body),
        "chapters": [s for s in body if s["type"] == "chapter"],
        "read_minutes": landing.read_minutes(page.content or []),
        "updated": page.updated_at,
        "join": landing.JOIN,
        "schema": _schema(request, page, sections, crumbs),
        "meta_title": page.meta_title or page.headline,
        "meta_description": page.meta_description or landing.first_text(page.content or []),
        "is_preview": not page.is_published,
        "share_url": _share_url(request, page.get_absolute_url()),
        "share_image_url": _share_image(request, page, hero),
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


def landing_go(request, slug: str):
    """The first addresses (/go/<slug>/, 8 Dec 2026) now live at the root."""
    return HttpResponsePermanentRedirect(f"/{slug}/")


def audience_hub(request, slug: str = ""):
    """/footy-tipping/<audience>/: every live page in that category (brief:
    "Audience hub pages ... should list every page in that category").
    /footy-tipping/ lists them all, grouped."""
    audiences = Audience.objects.filter(is_active=True)
    audience = None
    if slug:
        audience = get_object_or_404(Audience, slug=slug, is_active=True)
    pages = LandingPage.objects.filter(is_published=True).select_related("audience").order_by("name")
    if audience:
        pages = pages.filter(audience=audience)
    pages = list(pages)
    for p in pages:
        p.kind_label = _template_label(p.template)
    from accounts import waitlist
    from accounts.views import launch_signup_context

    return render(request, "public/landing_hub.html", {
        "audience": audience, "audiences": audiences, "pages": pages,
        "wl_source": f"landing-hub:{audience.slug if audience else 'all'}",
        "wl_member": waitlist.current_member(request),
        **launch_signup_context(),
    })


@require_POST
def landing_pdf(request, slug: str):
    """The ultimate guide's PDF: an email in, the download link out, on the
    same page (brief: "a thank-you state on the same page, not a redirect")."""
    page = LandingPage.objects.filter(slug=slug, is_published=True).first()
    if page is None and not access.is_admin(request.user):
        raise Http404
    page = page or get_object_or_404(LandingPage, slug=slug)
    email = (request.POST.get("email") or "").strip().lower()[:254]
    try:
        validate_email(email)
    except ValidationError:
        return JsonResponse({"ok": False, "error": "That email address doesn't look right."}, status=400)
    pdf = next((s.get("file") for s in page.content or [] if s.get("type") == "pdf" and s.get("file")), "")
    utm = {k: (request.POST.get(k) or "")[:120] for k in UTM_KEYS if request.POST.get(k)}
    LandingLead.objects.create(page=page, email=email, utm=utm)
    return JsonResponse({"ok": True, "url": file_url(pdf)})
