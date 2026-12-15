"""How-it-works stills: real pages in the trailer DB (invented members), with a
lime ring drawn round the control each caption talks about."""
import sys, time
sys.path.insert(0, "/home/mbatha_waita/PycharmProjects/goodtip/scripts/trailer")
from film import session_cookie, BASE, django_shell
from playwright.sync_api import sync_playwright
OUT = "/home/mbatha_waita/trailer-work/shots"
SAM = "sam@riverbend.example"; ORG = 1
RING = """([sel, label, pad]) => {
  document.querySelectorAll('.gt-ring').forEach(e => e.remove());
  const els = sel;
  els.forEach((el, i) => { if (!el) throw new Error('no element ' + sel);
    const r = el.getBoundingClientRect(), d = document.createElement('div'); d.className = 'gt-ring';
    Object.assign(d.style, {position:'fixed', left:(r.left-pad)+'px', top:(r.top-pad)+'px', width:(r.width+pad*2)+'px', height:(r.height+pad*2)+'px',
      border:'4px solid #E11D74', borderRadius: Math.min(28, (r.height+pad*2)/2)+'px', boxShadow:'0 0 0 6px rgba(225,29,116,.18)', zIndex:2147483647, pointerEvents:'none'});
    if (label) { const b = document.createElement('span'); b.textContent = label;
      Object.assign(b.style, {position:'absolute', top:'-15px', right:'-15px', width:'30px', height:'30px', borderRadius:'50%', background:'#E11D74', color:'#fff',
        font:'800 15px/30px Inter, sans-serif', textAlign:'center', boxShadow:'0 4px 10px rgba(0,0,0,.3)'}); d.appendChild(b); }
    document.body.appendChild(d); });
}"""
def ring(pg, sel, label="", pad=8):
    sels = sel if isinstance(sel, list) else [sel]
    hs = [pg.locator(x).first.element_handle() for x in sels]
    pg.evaluate(RING, [hs, label, pad])
def snap(pg, name):
    pg.wait_for_timeout(400); pg.screenshot(path=f"{OUT}/{name}.png")
    pg.evaluate("document.querySelectorAll('.gt-ring').forEach(e=>e.remove())")
    print("shot", name)
def into_view(pg, sel, y=0.45):
    h = pg.locator(sel).first.element_handle()
    pg.evaluate("([e,y]) => { e.scrollIntoView({block:'center'}); const r=e.getBoundingClientRect(); const d = r.top + r.height/2 - innerHeight*y; let p=e.parentElement; while(p){ const cs=getComputedStyle(p); if(/(auto|scroll)/.test(cs.overflowY) && p.scrollHeight>p.clientHeight){ p.scrollTop += d; return; } p=p.parentElement; } window.scrollBy(0,d); }", [h, y])
    pg.wait_for_timeout(500)
