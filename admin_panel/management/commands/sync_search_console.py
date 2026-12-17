"""Pull the day's search figures and index checks from Google Search Console.

Runs inside run_due_jobs (every ten minutes) and does real work about once a
day: it returns straight away when the last good run was under 20 hours ago,
and does nothing at all until GSC_CREDENTIALS_FILE is set. --force runs now.
See admin_panel.search_console for the set-up.
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from admin_panel import search_console
from admin_panel.models import SearchSyncRun

EVERY = timedelta(hours=20)
# After a failed run (key revoked, Google down), wait this long before the
# next try rather than failing every ten minutes.
RETRY = timedelta(hours=1)


class Command(BaseCommand):
    help = "Fetch search terms, clicks, positions and index status from Google Search Console."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Run even if it ran recently.")
        parser.add_argument("--inspect", type=int, default=search_console.INSPECT_BATCH,
                            help="How many addresses to check this run.")

    def handle(self, *args, **opts):
        if not search_console.is_configured():
            if opts["verbosity"] > 1:
                self.stdout.write("Search Console is not set up yet (GSC_CREDENTIALS_FILE).")
            return
        last = SearchSyncRun.objects.filter(ok=True).first()
        if last and not opts["force"] and timezone.now() - last.started_at < EVERY:
            return
        latest = SearchSyncRun.objects.first()
        if latest and not latest.ok and not opts["force"] and timezone.now() - latest.started_at < RETRY:
            return
        run = search_console.sync(inspect_limit=opts["inspect"])
        out = self.stdout if run.ok else self.stderr
        out.write(run.message)
