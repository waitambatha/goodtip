"""Every page on Ian's page map, made as a DRAFT landing page (15 Dec 2026).

Ian's brief (8 Dec 2026) lists the pages to build across three phases. The
three that already existed as News stories came across in 0017. This makes
the rest, so the team opens HQ › Landing pages and finds every planned page
waiting: the right template, audience, keyword and address, a first draft of
the hero, intro, questions and search settings, and the template's own blocks
under them. Ian and his team rewrite and publish; nothing is public until then.

WHAT IS NOT WRITTEN HERE. Claims about other products. The comparison pages
carry "To check" in the other product's column, because the brief requires
every such claim to be factual, dated and legally reviewed before it goes
live. Round tips pages are blog posts, and city or state pages are skipped by
the brief, so neither is made.

Skipped for any address a page (or another part of the site) already holds,
so it is safe on any database and safe to run twice. The reverse removes only
pages this made that are still unpublished drafts.
"""
from django.db import migrations

TO_CHECK = "To check"

# slug, template, audience, keyword, glow, eyebrow, headline, accent, sub,
# intro, faqs, meta title (60 max), meta description (70 to 155), phase
PAGES = [
    # ---- Keyword landing pages: audiences -------------------------------
    dict(slug="school-footy-tipping", name="School footy tipping", template="landing", audience="schools",
         keyword="school footy tipping", phase=1,
         eyebrow="For schools", headline="School footy tipping", accent="the whole staffroom can join.",
         sub="Run a tipping comp for staff, parents or the P&F. Tipping is free for everyone, "
             "and your school picks the charity that tops the ladder.",
         intro="School footy tipping brings the staffroom, the front office and the parent community "
               "into one comp. Everyone tips from their phone, results and the ladder update by "
               "themselves, and nobody has to chase entries on a Friday afternoon.\n\n"
               "At the end of the season, a charity your school votes for tops the ladder.",
         faqs=[("Is school footy tipping free for staff and parents?",
                "Yes. Tipping is free for everyone who plays. The school pays one flat annual fee to run the comp."),
               ("Can parents and staff tip in the same comp?",
                "Yes. Invite whoever you like with one link, and keep separate ladders if you want them."),
               ("How long does it take to set up?",
                "A few minutes. Name your comp, pick your competitions and share the invite link.")],
         title="School footy tipping, free for everyone who tips | Good Tip",
         desc="Run a school footy tipping comp for staff and parents. Free for everyone who tips, "
              "with results, reminders and the ladder done for you."),
    dict(slug="footy-tipping-for-sports-clubs", name="Footy tipping for sports clubs", template="landing", audience="sports-clubs",
         keyword="club footy tipping", phase=1,
         eyebrow="For sports clubs", headline="Club footy tipping", accent="for members, players and supporters.",
         sub="One comp for the whole club. Free for everyone who tips, with a charity your club "
             "chooses at the top of the ladder.",
         intro="Club footy tipping keeps members, players and supporters talking all season. Good Tip "
               "runs the comp for you: everyone tips from their phone, results come in on their own, "
               "and the ladder is there for the whole club to see.\n\n"
               "Your club votes on the charity, and Good Tip gives.",
         faqs=[("Can every member of our club join?",
                "Yes. Share one invite link with members, players, families and supporters."),
               ("Is it free for club members?",
                "Yes. Tipping is free for everyone who plays. The club pays one flat annual fee."),
               ("Can we run separate ladders for teams or grades?",
                "Yes. Groups give each team or grade its own ladder inside the club comp, on the plans that include groups.")],
         title="Club footy tipping for sports clubs | Good Tip",
         desc="Footy tipping for sports clubs: one comp for members, players and supporters, free for "
              "everyone who tips, with the ladder done for you."),
    dict(slug="family-footy-tipping", name="Family footy tipping", template="landing", audience="families",
         keyword="family footy tipping", phase=2,
         eyebrow="For families", headline="Family footy tipping", accent="bragging rights at the dinner table.",
         sub="Take the family group chat comp out of the spreadsheet. Free for everyone who tips, "
             "with a charity your family picks at the top of the ladder.",
         intro="Family footy tipping is the easiest comp to start and the hardest to stop talking about. "
               "Everyone tips from their phone, the ladder updates after every game, and the banter "
               "has a home that isn't the group chat.\n\n"
               "Grandparents, cousins and the one who tips on jersey colours all have the same shot.",
         faqs=[("Is family footy tipping free?",
                "Yes. Tipping is free for everyone who plays."),
               ("Do you need to know footy to tip?",
                "No. Plenty of comps are won by people who tip on colours."),
               ("Can we tip the AFL and the NRL?",
                "Yes. AFLW, AFL, NRLW and NRL are all in the one app. Tip one or all four.")],
         title="Family footy tipping, free for everyone | Good Tip",
         desc="Start a family footy tipping comp in minutes. Free for everyone who tips, with the ladder, "
              "results and reminders done for you."),
    dict(slug="community-footy-tipping", name="Community footy tipping comps", template="landing", audience="community-groups",
         keyword="footy tipping comp", phase=2,
         eyebrow="For community groups", headline="A footy tipping comp", accent="for your whole community.",
         sub="Run a comp for your Rotary club, your pub, your church or your street. Free for everyone "
             "who tips, and your group picks the charity.",
         intro="A footy tipping comp is a simple way to bring a community group together every week of the "
               "season. Good Tip does the running: tips from any phone, results and the ladder automatic, "
               "and one place for the banter.\n\n"
               "Your group votes on a charity, and that charity tops the ladder.",
         faqs=[("What kind of groups run a comp on Good Tip?",
                "Any group with people who like the footy: service clubs, pubs, churches, streets and more."),
               ("Is it free for the people tipping?",
                "Yes. Tipping is free for everyone who plays. The group pays one flat annual fee."),
               ("How long does it take to set up?",
                "A few minutes. Name your comp, pick your competitions and share the link.")],
         title="Footy tipping comp for community groups | Good Tip",
         desc="Run a footy tipping comp for your community group. Free for everyone who tips, with a "
              "charity your group chooses at the top of the ladder."),
    # ---- Keyword landing pages: competitions ----------------------------
    dict(slug="aflw-tipping", name="AFLW tipping", template="landing", audience=None, glow="pink",
         keyword="AFLW tipping", phase=1,
         eyebrow="AFLW tipping", headline="AFLW tipping", accent="with its own ladder.",
         sub="Tip every AFLW game in the same app as the men's comps. Free for everyone who tips, "
             "with a ladder of its own so the women's season never gets lost.",
         intro="AFLW tipping on Good Tip works exactly like the men's comps: pick a winner for every game, "
               "tips lock at the bounce, and the ladder updates as the results come in. The AFLW has its "
               "own ladder, so it gets the attention it deserves rather than sitting in an off-season gap.",
         faqs=[("Can I tip AFLW and AFL in the same comp?",
                "Yes. Every competition is in the one app, each with its own ladder."),
               ("Is AFLW tipping free?",
                "Yes. Tipping is free for everyone who plays."),
               ("How are AFLW tips scored?",
                "One point for every correct tip, two in the finals.")],
         title="AFLW tipping, with its own ladder | Good Tip",
         desc="Tip every AFLW game in one app with the men's comps. Free for everyone who tips, with an "
              "AFLW ladder of its own."),
    dict(slug="afl-tipping", name="AFL tipping", template="landing", audience=None,
         keyword="AFL tipping", phase=1,
         eyebrow="AFL tipping", headline="AFL tipping", accent="every round, from your phone.",
         sub="Tip every AFL game, watch the ladder move as results land, and finish the season with a "
             "charity at the top. Free for everyone who tips.",
         intro="AFL tipping on Good Tip takes the work out of the comp. Fixtures load by themselves, tips "
               "lock when each game starts, and results and the ladder update the moment a game ends.\n\n"
               "Run it for your office, your club or your family, alongside the AFLW, NRL and NRLW if you like.",
         faqs=[("How does AFL tipping work?",
                "Pick a winner for every game each round. You score a point for every correct tip."),
               ("Are the finals worth more?",
                "Yes. Correct tips in the finals are worth two points."),
               ("Is AFL tipping free?",
                "Yes. Tipping is free for everyone who plays.")],
         title="AFL tipping app, free for everyone who tips | Good Tip",
         desc="AFL tipping made easy: tip every game from your phone, with automatic results and a live "
              "ladder. Free for everyone who tips."),
    dict(slug="nrlw-tipping", name="NRLW tipping", template="landing", audience=None, glow="pink",
         keyword="NRLW tipping", phase=1,
         eyebrow="NRLW tipping", headline="NRLW tipping", accent="with its own ladder.",
         sub="Tip every NRLW game in the same app as the NRL. Free for everyone who tips, with a ladder "
             "of its own.",
         intro="NRLW tipping on Good Tip sits right beside the NRL. Pick a winner for every game, tips lock "
               "at kick-off, and results and the ladder update by themselves. The NRLW keeps its own ladder "
               "so it is never an afterthought.",
         faqs=[("Can I tip NRLW and NRL in one comp?",
                "Yes. Every competition is in the one app, each with its own ladder."),
               ("Is NRLW tipping free?",
                "Yes. Tipping is free for everyone who plays."),
               ("How are NRLW tips scored?",
                "One point for every correct tip, two in the finals.")],
         title="NRLW tipping, with its own ladder | Good Tip",
         desc="Tip every NRLW game in one app with the NRL. Free for everyone who tips, with an NRLW "
              "ladder of its own."),
    dict(slug="nrl-tipping", name="NRL tipping", template="landing", audience=None,
         keyword="NRL tipping", phase=1,
         eyebrow="NRL tipping", headline="NRL tipping", accent="every round, from your phone.",
         sub="Tip every NRL game, follow the ladder live, and finish the season with a charity at the top. "
             "Free for everyone who tips.",
         intro="NRL tipping on Good Tip is set-and-forget for whoever runs the comp. Fixtures load on their "
               "own, tips lock at kick-off, and results and the ladder update when each game ends.\n\n"
               "State of Origin is in there too, worth four points a correct tip.",
         faqs=[("How does NRL tipping work?",
                "Pick a winner for every game each round and score a point for every correct tip."),
               ("Is State of Origin included?",
                "Yes. Origin games are worth four points a correct tip."),
               ("Is NRL tipping free?",
                "Yes. Tipping is free for everyone who plays.")],
         title="NRL tipping app, free for everyone who tips | Good Tip",
         desc="NRL tipping made easy: tip every game from your phone, with automatic results, a live "
              "ladder and State of Origin included."),
    dict(slug="state-of-origin-tipping", name="State of Origin tipping", template="landing", audience=None,
         keyword="State of Origin tipping", phase=2,
         eyebrow="State of Origin tipping", headline="State of Origin tipping", accent="worth four points a game.",
         sub="Origin is the biggest game of the year, so it counts the most. Tip all three in the same "
             "comp as the NRL. Free for everyone who tips.",
         intro="State of Origin tipping on Good Tip is built into the NRL comp. Each Origin game is worth "
               "four points for a correct tip, so the series can shake up the whole ladder.\n\n"
               "Tips lock at kick-off and the ladder updates the moment the full-time siren goes.",
         faqs=[("How many points is a State of Origin tip worth?",
                "Four points for every correct tip."),
               ("Do I need a separate comp for Origin?",
                "No. Origin sits inside your NRL comp."),
               ("Is it free to tip?",
                "Yes. Tipping is free for everyone who plays.")],
         title="State of Origin tipping, worth four points | Good Tip",
         desc="Tip State of Origin in your NRL comp. Every correct Origin tip is worth four points, and "
              "tipping is free for everyone who plays."),
    dict(slug="premier-league-tipping", name="Premier League tipping", template="landing", audience=None,
         keyword="Premier League tipping", phase=2,
         eyebrow="Premier League tipping", headline="Premier League tipping", accent="for the whole season.",
         sub="Tip every English Premier League game in the same app as the footy. Free for everyone who "
             "tips, with a charity your group picks at the top.",
         intro="Premier League tipping on Good Tip runs on the same rules as the footy: pick a result for "
               "every match, tips lock at kick-off, and the ladder updates as results come in. It keeps "
               "the comp going through the Australian summer.",
         faqs=[("Can I tip the Premier League and the AFL in one comp?",
                "Yes. Each competition has its own ladder in the same app."),
               ("Can I tip a draw?",
                "Yes. In competitions where draws happen, a draw is one of the picks."),
               ("Is it free?",
                "Yes. Tipping is free for everyone who plays.")],
         title="Premier League tipping comp | Good Tip",
         desc="Tip every English Premier League match in the same app as your footy comp. Free for "
              "everyone who tips, with a live ladder."),
    # ---- Evergreen guides -----------------------------------------------
    dict(slug="how-footy-tipping-scoring-works", name="How footy tipping scoring works", template="guide", audience=None,
         keyword="footy tipping scoring", phase=1,
         eyebrow="The complete guide", headline="How footy tipping", accent="scoring works.",
         sub="Points per tip, finals, State of Origin, margins and tiebreakers, explained in one place.",
         intro="Footy tipping scoring is simple at heart: a point for every correct tip, added up on a "
               "ladder across the season. The details are where comps differ, so here is how the points "
               "work on Good Tip and in most comps.",
         faqs=[("How many points is a correct tip worth?",
                "One point in the home and away rounds, two in the finals and four in State of Origin."),
               ("What happens in a draw?",
                "Where draws can happen, tipping the draw scores; otherwise nobody scores for that game."),
               ("How are ties on the ladder settled?",
                "Most comps use a margin tip: the closest guesses over the season win the tie.")],
         title="How footy tipping scoring works | Good Tip",
         desc="How footy tipping scoring works: points per correct tip, finals, State of Origin, margins "
              "and tiebreakers, explained simply."),
    dict(slug="how-to-run-a-footy-tipping-comp", name="How to run a footy tipping comp", template="guide", audience="workplaces",
         keyword="how to run a footy tipping comp", phase=1,
         eyebrow="The complete guide", headline="How to run", accent="a footy tipping comp.",
         sub="Setup, rules, invites and keeping people tipping all the way to the grand final.",
         intro="Running a footy tipping comp comes down to three things: clear rules before round one, "
               "as little chasing as possible, and a reason for people to keep tipping in round 20. "
               "This guide walks through each one.",
         faqs=[("When should I set up the comp?",
                "About two weeks before round one, so everyone has the invite and the rules in time."),
               ("How do I stop people dropping out?",
                "Automatic reminders, a ladder everyone can see, and something worth playing for."),
               ("Who should run it?",
                "Anyone. With results and the ladder automatic, the admin's job is mostly sending the invite.")],
         title="How to run a footy tipping comp | Good Tip",
         desc="How to run a footy tipping comp people finish: setup, rules, invites and keeping everyone "
              "tipping until the grand final."),
    dict(slug="footy-tipping-rules-template", name="Footy tipping rules template", template="guide", audience="workplaces",
         keyword="footy tipping rules", phase=1,
         eyebrow="Free template", headline="Footy tipping", accent="rules template.",
         sub="A plain, fair set of rules you can copy for your comp, with notes on the choices you need to make.",
         intro="A short set of written rules settles most arguments before they start. This template covers "
               "scoring, missed rounds, finals, tiebreakers and the prize, with a note on each choice.",
         faqs=[("Do we need written rules?",
                "Yes. A short page shared before round one saves a lot of Monday-morning debate."),
               ("What if someone forgets to tip?",
                "They score nothing for the games they missed and can pick up again next round."),
               ("Can we change the rules mid-season?",
                "It's best not to. Agree them before round one.")],
         title="Footy tipping rules template | Good Tip",
         desc="A free footy tipping rules template for your comp: scoring, missed rounds, finals, "
              "tiebreakers and prizes, ready to copy."),
    dict(slug="printable-footy-tipping-sheet", name="Printable footy tipping sheet", template="guide", audience=None,
         keyword="footy tipping sheet", phase=2,
         eyebrow="Free download", headline="Printable footy", accent="tipping sheet.",
         sub="A clean sheet for each round, ready to print, plus a simpler way to run the comp when "
             "paper gets too much.",
         intro="A printable footy tipping sheet is the classic way to run a comp at work or the club. "
               "Download a sheet for the round, and when collecting and marking them gets old, move the "
               "comp to an app that does the marking for you.",
         faqs=[("Is the tipping sheet free?",
                "Yes. Download and print as many as you need."),
               ("Does it cover every game in the round?",
                "Yes. Each sheet lists the round's games with a box to tick for your winner."),
               ("Can I run the comp without paper?",
                "Yes. Good Tip takes tips from phones and marks them for you.")],
         title="Printable footy tipping sheet | Good Tip",
         desc="Download a free printable footy tipping sheet for each round, or run your comp on your "
              "phone with results marked for you."),
    dict(slug="footy-tipping-for-beginners", name="Footy tipping for beginners", template="guide", audience="families",
         keyword="footy tipping tips", phase=2,
         eyebrow="For beginners", headline="Footy tipping", accent="for beginners.",
         sub="Never tipped before? Here is everything you need for your first season, and a few tips "
             "for picking winners.",
         intro="Footy tipping for beginners is easier than it looks. Each round you pick who you think will "
               "win each game, and you score a point for every one you get right. You don't need to know "
               "the players or follow every match to be competitive.",
         faqs=[("Do I need to watch every game?",
                "No. Many tippers check the ladder and the home ground, and go from there."),
               ("What's a good first-season strategy?",
                "Tip the home team when you're unsure, and the higher team on the ladder when they meet."),
               ("Is it free to join a comp?",
                "Yes. Tipping on Good Tip is free for everyone who plays.")],
         title="Footy tipping for beginners | Good Tip",
         desc="New to footy tipping? A simple guide for your first season: how it works, how scoring adds "
              "up, and easy ways to pick winners."),
    dict(slug="how-to-tip-in-the-finals", name="How to tip in the finals", template="guide", audience=None,
         keyword="finals tipping", phase=3,
         eyebrow="Finals", headline="How to tip", accent="in the finals.",
         sub="Finals tips are worth double. How finals scoring works, and how to think about each week.",
         intro="Finals tipping is where comps are won and lost. Each correct finals tip is worth two points, "
               "so a good September can lift you past people who led all season.",
         faqs=[("How many points is a finals tip worth?",
                "Two points for every correct tip."),
               ("Do finals tips lock the same way?",
                "Yes. Each tip locks when that game starts."),
               ("Can I still catch up in the finals?",
                "Often, yes. Double points make the finals a real chance to climb.")],
         title="How to tip in the finals | Good Tip",
         desc="How finals tipping works: double points for every correct tip, how tips lock, and how to "
              "make up ground in September."),
    dict(slug="footy-tipping-glossary", name="Footy tipping glossary", template="guide", audience=None,
         keyword="footy tipping terms", phase=2,
         eyebrow="Glossary", headline="Footy tipping", accent="glossary.",
         sub="Lockout, margin, upset, bye and the rest: every footy tipping term in plain English.",
         intro="New to the comp, or arguing about what a term means? This footy tipping glossary explains "
               "the words you'll hear around the office, the club and the group chat.",
         faqs=[("What is lockout?",
                "The moment tips close for a game, usually when it starts."),
               ("What is a margin tip?",
                "A guess at the winning margin of a set game, used to break ties."),
               ("What is a bye?",
                "A round where a team doesn't play. There's nothing to tip for that team.")],
         title="Footy tipping glossary: terms explained | Good Tip",
         desc="Every footy tipping term in plain English: lockout, margin, upset, bye and more, so "
              "everyone in your comp speaks the same language."),
    # ---- Comparison pages -----------------------------------------------
    dict(slug="good-tip-vs-espn-footytips", name="Good Tip vs ESPN Footytips", template="comparison", audience=None,
         keyword="ESPN Footytips alternative", phase=1, other="ESPN Footytips",
         eyebrow="Comparison", headline="Good Tip vs", accent="ESPN Footytips.",
         sub="An honest look at both, so you can choose the one that suits your comp.",
         intro="", faqs=[],
         title="Good Tip vs ESPN Footytips | Good Tip",
         desc="Good Tip and ESPN Footytips compared side by side: who each suits, what's different, and "
              "how switching works."),
    dict(slug="good-tip-vs-mberx", name="Good Tip vs MberX", template="comparison", audience="workplaces",
         keyword="MberX alternative", phase=1, other="MberX",
         eyebrow="Comparison", headline="Good Tip vs", accent="MberX.",
         sub="An honest look at both, so you can choose the one that suits your workplace comp.",
         intro="", faqs=[],
         title="Good Tip vs MberX | Good Tip",
         desc="Good Tip and MberX compared side by side for workplace comps: who each suits, what's "
              "different, and how switching works."),
    dict(slug="best-footy-tipping-apps-2027", name="Best footy tipping apps 2027", template="comparison", audience=None,
         keyword="best footy tipping app", phase=2, other="Other apps",
         eyebrow="Comparison", headline="The best footy", accent="tipping apps for 2027.",
         sub="The main footy tipping apps compared fairly, with who each one suits.",
         intro="", faqs=[],
         title="Best footy tipping apps 2027 | Good Tip",
         desc="The best footy tipping apps for 2027 compared fairly: features, who each suits, and what "
              "to look for when you choose."),
    # ---- Ultimate guide -------------------------------------------------
    dict(slug="ultimate-guide-to-workplace-footy-tipping", name="The ultimate guide to workplace footy tipping", template="ultimate", audience="workplaces",
         keyword="workplace footy tipping guide", phase=1,
         eyebrow=None, headline=None, accent=None, sub=None, intro="", faqs=[],
         title="The ultimate guide to workplace footy tipping",
         desc="Everything you need to run a workplace footy tipping comp people still care about in "
              "round 20: setup, rules, fairness, fun and the finish."),
    # The spreadsheet comparison is the template's own example, written from
    # Ian's mockup, so it starts complete.
    dict(slug="good-tip-vs-a-spreadsheet", name="Good Tip vs a spreadsheet", template="comparison", audience="workplaces",
         keyword="footy tipping spreadsheet", phase=1, other=None,
         eyebrow=None, headline=None, accent=None, sub=None, intro="", faqs=[],
         title="Good Tip vs a footy tipping spreadsheet | Good Tip",
         desc="A footy tipping spreadsheet or an app? An honest look at when a spreadsheet still does the "
              "job and when Good Tip saves the chasing."),
]


def _faq_items(faqs):
    return [{"title": q, "text": a} for q, a in faqs]


def _content(landing, page):
    sections = landing.starter_content(page["template"])
    hero = sections[0]
    if page.get("headline"):
        hero.update({"eyebrow": page["eyebrow"], "headline": page["headline"],
                     "headline_accent": page["accent"], "sub": page["sub"]})
    other = page.get("other")
    for s in sections:
        t = s["type"]
        if t == "intro" and page.get("intro"):
            s["body"] = page["intro"]
        elif t == "answer" and page.get("intro"):
            s["body"] = page["intro"]
        elif t == "faq" and page.get("faqs"):
            s["items"] = _faq_items(page["faqs"])
            if page["template"] == "landing":
                s["sub"] = f"{page['keyword'][0].upper()}{page['keyword'][1:]} questions."
        elif t == "compare" and other:
            # Only Good Tip's column is filled. The other product's answers
            # are for Ian's team to check against its public site and date.
            rows = []
            for item in s.get("items", []):
                ours = (item.get("text") or "").split("|")[-1].strip()
                rows.append({"title": item["title"], "text": f"{TO_CHECK} | {ours}"})
            s["items"] = rows
            s["col_a"] = other
            s["note"] = ("Every claim about another product must be checked against its public site, "
                         "dated, and legally reviewed before this page is published.")
        elif t == "choose" and other:
            s["items"] = [
                {"title": f"Choose {other} if", "text": f"{TO_CHECK}: who it suits, in fair words."},
                {"title": "Choose Good Tip if",
                 "text": "You want results, reminders and the ladder done for you, everyone tipping from "
                         "their phone, and a charity at the top."},
            ]
        if t == "hero" and other:
            s["checked"] = f"{TO_CHECK}: add the date the comparison was checked"
    return sections


def make(apps, schema_editor):
    from admin_panel import landing
    from admin_panel.models import slug_taken_by_site

    LandingPage = apps.get_model("admin_panel", "LandingPage")
    Audience = apps.get_model("admin_panel", "Audience")
    for page in PAGES:
        slug = page["slug"]
        if LandingPage.objects.filter(slug=slug).exists() or slug_taken_by_site(slug):
            continue
        LandingPage.objects.create(
            name=page["name"],
            slug=slug,
            template=page["template"],
            audience=Audience.objects.filter(slug=page["audience"]).first() if page["audience"] else None,
            primary_keyword=page["keyword"],
            glow=page.get("glow", "lime"),
            content=_content(landing, page),
            meta_title=page["title"],
            meta_description=page["desc"],
            is_published=False,
        )


def unmake(apps, schema_editor):
    LandingPage = apps.get_model("admin_panel", "LandingPage")
    LandingPage.objects.filter(slug__in=[p["slug"] for p in PAGES], is_published=False).delete()


class Migration(migrations.Migration):
    dependencies = [("admin_panel", "0017_move_news_drafts")]
    operations = [migrations.RunPython(make, unmake)]
