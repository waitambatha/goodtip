"""Ian's brief, "Moving the current drafts across": the three keyword pages
that went out early as News & blog stories are rebuilt as landing pages.

Each becomes a DRAFT landing page at its new root address, carrying the
story's words, picture and search settings, with `redirect_from` set to the
story's address. Nothing changes for visitors until someone publishes it in
HQ; publishing then adds the 301 from /news/<slug>/ and points other
stories' links straight at the new address (landing_views._redirect_old_address).

Skipped for a story that does not exist (a fresh database) or an address a
landing page already holds, so it is safe to run anywhere, more than once.
"""
from django.db import migrations

MOVES = [
    # news slug, template, audience slug, primary keyword, app page
    ("workplace-footy-tipping", "landing", "workplaces", "workplace footy tipping", False),
    ("footy-tipping-app", "landing", None, "footy tipping app", True),
    ("what-is-footy-tipping", "guide", None, "what is footy tipping", False),
]


def move(apps, schema_editor):
    from admin_panel import landing
    from admin_panel.sanitize import sanitize_editor_html

    NewsPost = apps.get_model("admin_panel", "NewsPost")
    LandingPage = apps.get_model("admin_panel", "LandingPage")
    Audience = apps.get_model("admin_panel", "Audience")
    for slug, template, audience_slug, keyword, is_app in MOVES:
        story = NewsPost.objects.filter(slug=slug).first()
        if story is None or LandingPage.objects.filter(slug=slug).exists():
            continue
        starter = landing.starter_content(template)
        hero = dict(starter[0])
        hero.update({"headline": story.title, "headline_accent": "", "sub": story.excerpt or "",
                     "image": story.image.name if story.image else "", "image_alt": story.image_alt or ""})
        body = landing.blank_section("html")
        body["html"] = sanitize_editor_html(story.body or "")
        LandingPage.objects.create(
            name=story.title[:160], slug=slug, template=template,
            audience=Audience.objects.filter(slug=audience_slug).first() if audience_slug else None,
            primary_keyword=keyword, is_app_page=is_app, show_in_footer=True,
            redirect_from=f"/news/{slug}/",
            content=[hero, body, starter[-1]],
            meta_title=story.meta_title, meta_description=story.meta_description,
            og_title=story.og_title, og_description=story.og_description, og_image=story.og_image.name if story.og_image else None,
            is_published=False,
        )


class Migration(migrations.Migration):
    dependencies = [("admin_panel", "0016_landing_brief")]
    operations = [migrations.RunPython(move, migrations.RunPython.noop)]
