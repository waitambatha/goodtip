"""Send guide sign-ups that have not reached ActiveCampaign yet.

Runs inside run_due_jobs (every ten minutes). The form already tries each
sign-up the moment it arrives; this picks up the ones that failed, and every
one kept before the API key was set. A no-op until ACTIVECAMPAIGN_URL and
ACTIVECAMPAIGN_KEY are in .env. See admin_panel.activecampaign.
"""
from django.core.management.base import BaseCommand

from admin_panel import activecampaign


class Command(BaseCommand):
    help = "Send waiting guide sign-ups to ActiveCampaign."

    def handle(self, *args, **opts):
        if not activecampaign.is_configured():
            if opts["verbosity"] > 1:
                self.stdout.write("ActiveCampaign is not set up yet (ACTIVECAMPAIGN_URL / ACTIVECAMPAIGN_KEY).")
            return
        sent, failed = activecampaign.send_due()
        if sent or failed:
            self.stdout.write(f"Guide sign-ups: {sent} sent, {failed} to try again later.")
