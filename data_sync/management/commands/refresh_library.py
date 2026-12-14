"""Bring GoodTip's fixture library current — see data_sync.library.

    manage.py refresh_library            the window around today, every competition
    manage.py refresh_library --full     every round of this season and last
    manage.py refresh_library --auto     the scheduler's choice (run_due_syncs): per
                                         competition, a full sweep when its last one
                                         is more than six hours old, otherwise the
                                         window; least recently refreshed first
    manage.py refresh_library --auto --budget 240
                                         stop starting competitions after 240s; the
                                         rest go first next time
    manage.py refresh_library --only "NBA" --only "La Liga"
"""
import time
from datetime import datetime, timedelta, timezone as dt_timezone

from django.core.management.base import BaseCommand
from django.utils import timezone

FULL_SWEEP_EVERY = timedelta(hours=6)
NEVER = datetime(1970, 1, 1, tzinfo=dt_timezone.utc)


class Command(BaseCommand):
    help = "Refresh GoodTip's own fixture library for every competition with a feed."

    def add_arguments(self, parser):
        parser.add_argument("--full", action="store_true")
        parser.add_argument("--auto", action="store_true")
        parser.add_argument("--only", action="append")
        parser.add_argument("--budget", type=float, default=None,
                            help="Seconds; no competition is started after this.")

    def handle(self, *args, **opts):
        from data_sync.library import competitions, refresh

        deadline = time.monotonic() + opts["budget"] if opts["budget"] else None

        if not opts["auto"]:
            full = opts["full"]
            self.stdout.write(f"Library: {'full sweep' if full else 'window'}")
            result = refresh(full=full, only=opts["only"], log=self.stdout.write, deadline=deadline)
            if full:
                self._mark_full(result)
            return self._report(result, opts["only"] or competitions())

        # AUTO, decided per competition. One flag for the whole sweep meant a
        # sweep cut short by the time limit marked only the leagues it reached
        # as swept, and the rest then waited six more hours for theirs.
        comps = opts["only"] or competitions()
        last_ok, last_full = self._history()
        now = timezone.now()
        need_full = [c for c in comps if c not in last_full or now - last_full[c] > FULL_SWEEP_EVERY]
        window = [c for c in comps if c not in need_full]
        # Least recently refreshed first, so a league left out last time for
        # lack of time is the first one reached this time.
        need_full.sort(key=lambda c: last_ok.get(c, NEVER))
        window.sort(key=lambda c: last_ok.get(c, NEVER))

        result = {}
        if need_full:
            self.stdout.write(f"Library: full sweep of {len(need_full)}")
            swept = refresh(full=True, only=need_full, log=self.stdout.write, deadline=deadline)
            self._mark_full(swept)
            result.update(swept)
        if window and (deadline is None or time.monotonic() < deadline):
            self.stdout.write(f"Library: window for {len(window)}")
            result.update(refresh(full=False, only=window, log=self.stdout.write, deadline=deadline))
        return self._report(result, comps)

    @staticmethod
    def _history():
        from data_sync.models import SyncRun

        last_ok, last_full = {}, {}
        rows = (SyncRun.objects.filter(kind=SyncRun.KIND_LIBRARY, ok=True)
                .values_list("competition", "started_at", "message").order_by("started_at"))
        for comp, started, message in rows:
            last_ok[comp] = started
            if message == "full sweep":
                last_full[comp] = started
        return last_ok, last_full

    @staticmethod
    def _mark_full(result):
        # Marks the sweep so --auto knows when each competition's next is due.
        from data_sync.models import SyncRun

        SyncRun.objects.filter(kind=SyncRun.KIND_LIBRARY, ok=True,
                               started_at__gte=timezone.now() - timedelta(hours=3),
                               competition__in=[k for k, v in result.items() if v is not None]
                               ).update(message="full sweep")

    def _report(self, result, asked):
        bad = [k for k, v in result.items() if v is None]
        waiting = [c for c in asked if c not in result]
        msg = f"Library refreshed: {len(result) - len(bad)} competitions"
        if waiting:
            msg += f"; {len(waiting)} left for next run ({', '.join(waiting)})"
        if bad:
            self.stderr.write(self.style.WARNING(f"{msg}; failed: {', '.join(bad)}"))
        else:
            self.stdout.write(self.style.SUCCESS(msg))
