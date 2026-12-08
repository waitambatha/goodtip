from django.middleware.csrf import get_token


class ForceCsrfCookieMiddleware:
    """Ensure every response carries a CSRF cookie.

    Calling ``get_token`` flags the request so ``CsrfViewMiddleware`` writes the
    ``csrftoken`` cookie on the way out. This means the cookie is present from the
    very first page a visitor hits — including the invite/join funnel — so a later
    POST (e.g. signup via an invite link) can never fail with "CSRF cookie not set".
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        get_token(request)
        return self.get_response(request)



class ServerTimingMiddleware:
    """How long a page took on the server, and where — for staff only.

    Added 8 Dec 2026 to find out why the leaderboard took ~7s and the dashboard
    ~3s on staging with real data, which a local empty database cannot show.
    For a signed-in staff user every response carries a standard
    `Server-Timing` header (the browser's network panel and
    performance.getEntriesByType('navigation')[0].serverTiming read it):

        total;dur=…   the whole request, middleware included
        db;dur=…      time inside SQL, with the query count
        dup;desc=…    the most repeated query shape and how often it ran —
                      the signature of an N+1 loop

    Members and visitors get nothing, and the counting is a few microseconds
    per query, so it can stay on.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        import re
        import time
        from collections import Counter

        from django.db import connection

        stats = {"n": 0, "t": 0.0}
        shapes = Counter()
        digits = re.compile(r"\b\d+\b|'[^']*'")

        def wrapper(execute, sql, params, many, context):
            t0 = time.perf_counter()
            try:
                return execute(sql, params, many, context)
            finally:
                stats["n"] += 1
                stats["t"] += time.perf_counter() - t0
                shapes[digits.sub("?", sql)[:120]] += 1

        start = time.perf_counter()
        with connection.execute_wrapper(wrapper):
            response = self.get_response(request)
        total = (time.perf_counter() - start) * 1000

        user = getattr(request, "user", None)
        if user is not None and getattr(user, "is_staff", False):
            top = shapes.most_common(1)
            dup = ""
            if top and top[0][1] > 3:
                shape = re.sub(r"[^A-Za-z0-9_ ,.=*()?]", "", top[0][0])[:90]
                dup = f', dup;desc="{top[0][1]}x {shape}"'
            response["Server-Timing"] = (
                f'total;dur={total:.0f}, db;dur={stats["t"] * 1000:.0f};desc="{stats["n"]} queries"{dup}'
            )
        return response
