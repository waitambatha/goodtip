"""The sample round on the home page ("Women's sport included, always").

CLIENT, 15 DEC 2026: "make sure everything shown in these public landing pages
is what they will find inside when they sign up and sign in". The card used to
be its own drawing of a fixture; it drifted from the real one the moment the
fixture card was redesigned. So it now renders the app's own
partials/fixture_card.html, fed with invented games held in memory: no
database rows, no real members, nothing that can be saved.

Each competition gets one game already under way (locked: pressing it shakes,
as it does in the app) and two still open to tip.
"""
from datetime import timedelta
from types import SimpleNamespace as NS

from django.utils import timezone

from catalog.models import Series

_GAMES = {
    "aflw": [
        ("carlton", "Carlton", "collingwood", "Collingwood", "Ikon Park, Melbourne", (24, 19)),
        ("adelaide-crows", "Adelaide Crows", "brisbane-lions", "Brisbane Lions", "Norwood Oval, Adelaide", None),
        ("geelong-cats", "Geelong Cats", "melbourne", "Melbourne", "GMHBA Stadium, Geelong", None),
    ],
    "nrlw": [
        ("roosters", "Roosters", "brisbane-broncos", "Broncos", "Allianz Stadium, Sydney", (12, 6)),
        ("knights", "Knights", "sharks", "Sharks", "McDonald Jones Stadium, Newcastle", None),
        ("dragons", "Dragons", "titans", "Titans", "WIN Stadium, Wollongong", None),
    ],
}
_NAMES = {"aflw": "AFLW", "nrlw": "NRLW"}
_FORM = [("wwlwl", 3), ("lwwdl", 2), ("wwwlw", 4), ("lldwl", 1), ("wlwwl", 3), ("dlwlw", 2)]


def _form(spec, wins):
    games = [NS(outcome=c.upper(), result_word="", score_line="", opponent="",
                venue_word="", kickoff_at=None) for c in spec]
    return NS(of=len(spec), wins=wins, draws=spec.count("d"),
              losses=spec.count("l"), games=games)


def sample_rounds():
    now = timezone.now()
    out, fid = [], 990000
    for slug, games in _GAMES.items():
        series = NS(name=_NAMES[slug], slug=slug, category="womens",
                    colour=Series.COLOURS[slug], logo=Series.LOGOS.get(slug, ""),
                    short=_NAMES[slug], sport=NS(draw_tips=False))
        rnd = NS(series=series, label="Round 4")
        cards = []
        for i, (hs, hn, as_, an, venue, score) in enumerate(games):
            fid += 1
            live = score is not None
            match = NS(
                id=fid, round=rnd, round_id=0, venue_label=venue,
                phase="live" if live else "upcoming",
                kickoff_at=now - timedelta(minutes=34) if live else now + timedelta(days=1, hours=2 * i),
                home_team=NS(name=hn, slug=hs), away_team=NS(name=an, slug=as_),
                home_score=score[0] if live else None, away_score=score[1] if live else None,
                result=None, tip_correct=None, live_label="Q2" if live else "",
            )
            f1, f2 = _FORM[(fid + 1) % 6], _FORM[fid % 6]
            cards.append({
                "match": match, "editable": not live,
                "lock_note": "Locked. That game has started." if live else "",
                "reader": NS(home=_form(*f1), away=_form(*f2), prediction=None),
            })
        out.append({"slug": slug, "name": _NAMES[slug], "cards": cards})
    return out
