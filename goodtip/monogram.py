"""Two letters standing in for a missing photo or logo.

First and last word ("GoodTip QA Test Crew" -> "GC", "Erick Test" -> "ET"),
or the first two letters of a one-word name. Slicing the first two letters of
the whole name gave "GO" and "ER", which read as words rather than initials
(14 Dec 2026).
"""


def monogram(name: str) -> str:
    words = [w for w in (name or "").replace(".", " ").replace("_", " ").split() if w[:1].isalnum()]
    if len(words) >= 2:
        return (words[0][0] + words[-1][0]).upper()
    return (words[0][:2] if words else "?").upper()
