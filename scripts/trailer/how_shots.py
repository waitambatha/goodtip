exec(open(__file__.replace("how_shots.py", "how_shots_lib.py")).read())
import re
LOG = "/tmp/claude-1000/-home-mbatha-waita-PycharmProjects-goodtip/ac9abb03-8f2f-487b-a2be-c849b66358b4/scratchpad/trailer-serve.log"
LS = """() => [...document.querySelectorAll('h1,h2,button, label, input')].filter(e=>e.offsetParent).map(e=>e.tagName+'['+(e.name||'')+'].'+(e.className||'').toString().slice(0,40)+' '+(e.innerText||'').trim().slice(0,40).replace(/\\n/g,' ')).filter(s=>!/an-|bell|sheet-x|flash|ow-st/.test(s)).slice(0,60).join('\\n')"""
def cont(pg):
    pg.click("button:has-text('Continue')"); pg.wait_for_load_state("load"); pg.wait_for_timeout(1500)
def h1(pg): return pg.locator("h1").first.inner_text().strip()
which = sys.argv[1:] or ["wizard", "member"]
with sync_playwright() as p:
    b = p.chromium.launch()
    c = b.new_context(viewport={"width":1440,"height":900}, device_scale_factor=1)
    c.add_cookies(session_cookie(SAM, ORG)); pg = c.new_page()
    if "wizard" in which:
        django_shell("from orgs.models import OrgDraft; OrgDraft.objects.filter(user__email='sam@riverbend.example').delete()")
        pg.goto(BASE + "/leagues/new/", wait_until="load"); pg.wait_for_timeout(1500)
        for _ in range(12):
            t = h1(pg); print("step:", t)
            if t == "You":
                pg.click("label.fm-formal"); into_view(pg, "label.fm-formal", .5)
                ring(pg, "label.fm-formal", "1", 6); snap(pg, "w1-kind"); cont(pg)
            elif t == "Your organisation":
                pg.fill("#id_name", "Harbourside Accounting")
                pg.click(".gs-btn:has-text('Choose a type')"); pg.click(".gs-opt:has-text('Business')")
                pg.click(".gs-btn:has-text('Choose a country')"); pg.click(".gs-opt:has-text('Australia')")
                pg.locator("label:has-text('Professional Services')").first.click()
                pg.evaluate("document.activeElement && document.activeElement.blur()")
                into_view(pg, "#id_name", .35); ring(pg, "#id_name", "2", 8); snap(pg, "w2-org"); cont(pg)
            elif t == "Verify":
                if pg.locator("#id_role").count():
                    pg.fill("#id_role", "Office Manager"); pg.fill("#id_domain", "harbourside.example"); pg.fill("#id_work_email", "sam@harbourside.example")
                    pg.click("button:has-text('Send me a code')"); pg.wait_for_load_state("load"); pg.wait_for_timeout(1800)
                if pg.locator("#otp-1").count():
                    code = re.findall(r"WORK EMAIL CODE: (\d{6})", open(LOG, errors="ignore").read())[-1]
                    for i, d in enumerate(code): pg.fill(f"#otp-{i+1}", d)
                    into_view(pg, "#otp-1", .45); ring(pg, "button:has-text('Verify')", "3", 6); snap(pg, "w3-verify")
                    pg.click("button:has-text('Verify')"); pg.wait_for_load_state("load"); pg.wait_for_timeout(1500)
                else: cont(pg)
            elif t == "Groups":
                pg.locator("label.opt-card:has-text('Yes, switch them on')").click(); pg.wait_for_timeout(300); cont(pg)
            elif t == "The tipping":
                pg.locator("label.ow-comp").nth(0).click(force=True); pg.locator("label.ow-comp").nth(1).click(force=True); pg.wait_for_timeout(400)
                into_view(pg, "label.ow-comp", .4)
                ring(pg, ["label.ow-comp >> nth=0", "label.ow-comp >> nth=1"], "4", 6); snap(pg, "w4-tipping")
                pg.fill("input[name=team_size]", "40"); cont(pg)
            elif t == "The charity":
                pg.locator("label.opt-card:has-text('Let the organisation vote')").click(); pg.wait_for_timeout(500)
                for n in ("Beyond Blue", "Lifeline", "headspace"):
                    pg.locator(f"label.opt-card:visible:has-text('{n}')").first.click(force=True); pg.wait_for_timeout(150)
                into_view(pg, "label.opt-card", .3)
                ring(pg, "label.opt-card:has-text('Let the organisation vote')", "5", 6); snap(pg, "w5-charity"); cont(pg)
            elif t == "Review":
                pg.locator("input[name=terms_accepted]").check(force=True); pg.wait_for_timeout(300)
                btn = pg.locator("button[type=submit]:visible, button:visible").filter(has_text=re.compile("Create", re.I)).last
                btn.scroll_into_view_if_needed(); pg.evaluate("window.scrollBy(0, 160)"); pg.wait_for_timeout(500)
                pg.evaluate(RING, [[btn.element_handle()], "6", 6]); snap(pg, "w6-review"); break
            else:
                print(pg.evaluate(LS)[:2500]); break
    if "member" in which:
        django_shell("from orgs.models import CharityVoteBallot; CharityVoteBallot.objects.filter(user__email='sam@riverbend.example').delete(); "
                     "from tipping.models import Tip, TipDraft; from django.utils import timezone; "
                     "Tip.objects.filter(user__email='sam@riverbend.example', match__kickoff_at__gte=timezone.now()).delete(); "
                     "TipDraft.objects.filter(user__email='sam@riverbend.example').delete()")
        pg.goto(BASE + f"/leagues/{ORG}/charity-vote/", wait_until="load"); pg.wait_for_timeout(1500)
        pg.locator(".opt-card").nth(1).click(); pg.wait_for_timeout(400)
        into_view(pg, ".opt-card >> nth=1", .45); ring(pg, "button:has-text('Save my vote')", "1", 6); snap(pg, "m1-vote")
        pg.goto(BASE + f"/dashboard/?org={ORG}&series=afl", wait_until="load"); pg.wait_for_timeout(2500)
        pg.add_style_tag(content=".fxc.is-locked { display: none !important; }")
        cards = pg.locator("#slipPanel .fxc:not(.is-locked)")
        cards.nth(0).locator(".fxc-team").nth(0).click(); pg.wait_for_timeout(300)
        cards.nth(1).locator(".fxc-team").nth(1).click(); pg.wait_for_timeout(300)
        cards.nth(2).locator(".fxc-team").nth(0).click(); pg.wait_for_timeout(500)
        into_view(pg, "#slipPanel .fxc-team.sel >> nth=0", .5)
        ring(pg, "#slipPanel .fxc-team.sel >> nth=0", "1", 6); snap(pg, "m2-pick")
        ring(pg, "#slipDockBtn", "2", 6); snap(pg, "m3-confirm")
        pg.click("#slipDockBtn"); pg.wait_for_timeout(1500)
        ring(pg, "#tsNext", "3", 6); snap(pg, "m4-check")
        pg.goto(BASE + f"/org/{ORG}/leaderboard/", wait_until="load"); pg.wait_for_timeout(2000)
        into_view(pg, ".lb-podium", .45); ring(pg, ".lb-podium", "", 6); snap(pg, "m5-leaderboard")
        pg.goto(BASE + f"/org/{ORG}/leaderboard/me/", wait_until="load"); pg.wait_for_timeout(2000)
        ring(pg, ".tk-stats", "", 6); snap(pg, "m6-stats")
        pg.goto(BASE + f"/org/{ORG}/tips/", wait_until="load"); pg.wait_for_timeout(2000)
        into_view(pg, ".tk >> nth=0", .5); ring(pg, ".tk >> nth=0", "", 6); snap(pg, "m7-mytips")
    b.close()
