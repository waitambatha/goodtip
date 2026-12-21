"""Send guide sign-ups to ActiveCampaign (Ian, 18 Dec 2026).

For each sign-up: create or update the contact (email, first name, and the
"do you run a tipping comp" answer), put them on the list, and tag them with
the guide's tag. The tag is what starts Ian's email with the download link, so
nothing here sends the PDF.

Set up, in the server's .env (never in git):

    ACTIVECAMPAIGN_URL=https://<account>.api-us1.com
    ACTIVECAMPAIGN_KEY=<API key, Settings > Developer>
    ACTIVECAMPAIGN_LIST=Good Tip footy fans / waiting list   # name or id
    ACTIVECAMPAIGN_COMP_FIELD=<custom field title, tag or id>  # optional

Until URL and key are set, sign-ups wait in GuideSignup. A failed send is
tried again with a growing gap (sync_guide_signups, inside run_due_jobs).
"""
from __future__ import annotations

from datetime import timedelta

import requests
from django.conf import settings
from django.utils import timezone

TIMEOUT = 8
# Gaps between tries after a failure: 5 min, 15 min, 1 h, 3 h, then 12 h.
BACKOFF = [5, 15, 60, 180, 720]
MAX_ATTEMPTS = 12


class ACError(Exception):
    pass


def is_configured() -> bool:
    return bool(getattr(settings, "ACTIVECAMPAIGN_URL", "") and getattr(settings, "ACTIVECAMPAIGN_KEY", ""))


class Client:
    def __init__(self, http=None):
        self.base = settings.ACTIVECAMPAIGN_URL.rstrip("/") + "/api/3/"
        self.http = http or requests.Session()
        self.headers = {"Api-Token": settings.ACTIVECAMPAIGN_KEY, "Accept": "application/json"}
        self._cache: dict = {}

    def _call(self, method, path, **kw):
        try:
            r = self.http.request(method, self.base + path, headers=self.headers, timeout=TIMEOUT, **kw)
        except requests.RequestException as e:
            raise ACError(f"Could not reach ActiveCampaign: {e.__class__.__name__}") from e
        if r.status_code >= 400:
            raise ACError(f"ActiveCampaign said {r.status_code} to {method} {path}: {r.text[:160]}")
        try:
            return r.json()
        except ValueError as e:
            raise ACError(f"ActiveCampaign sent something that is not JSON for {path}") from e

    # -- lookups, cached for the life of the client (one sync run) ----------

    def list_id(self) -> str:
        if "list" not in self._cache:
            want = str(settings.ACTIVECAMPAIGN_LIST).strip()
            if want.isdigit():
                self._cache["list"] = want
            else:
                found = ""
                for row in self._call("GET", "lists", params={"limit": 100}).get("lists", []):
                    if (row.get("name") or "").strip().lower() == want.lower():
                        found = str(row["id"])
                        break
                if not found:
                    raise ACError(f'No ActiveCampaign list is called "{want}".')
                self._cache["list"] = found
        return self._cache["list"]

    def field_id(self) -> str:
        """The custom field for the tipping-comp answer, or "" for none."""
        if "field" not in self._cache:
            want = str(getattr(settings, "ACTIVECAMPAIGN_COMP_FIELD", "") or "").strip()
            found = ""
            if want.isdigit():
                found = want
            elif want:
                key = want.lower().strip("%")
                for row in self._call("GET", "fields", params={"limit": 100}).get("fields", []):
                    if key in ((row.get("title") or "").lower(), (row.get("perstag") or "").lower()):
                        found = str(row["id"])
                        break
                if not found:
                    raise ACError(f'No ActiveCampaign custom field is called "{want}".')
            self._cache["field"] = found
        return self._cache["field"]

    def tag_id(self, name: str) -> str:
        key = "tag:" + name
        if key not in self._cache:
            found = ""
            for row in self._call("GET", "tags", params={"search": name, "limit": 100}).get("tags", []):
                if (row.get("tag") or "").lower() == name.lower():
                    found = str(row["id"])
                    break
            if not found:
                made = self._call("POST", "tags", json={"tag": {"tag": name, "tagType": "contact",
                                                                "description": "Added by goodtip.com.au"}})
                found = str(made["tag"]["id"])
            self._cache[key] = found
        return self._cache[key]

    # -- the work ------------------------------------------------------------

    def send(self, signup) -> str:
        """Contact, list, tags. Returns the contact id. Each step is safe to
        repeat, so a retry after a half-finished send does no harm."""
        contact = {"email": signup.email}
        if signup.first_name:
            contact["firstName"] = signup.first_name
        tags = [signup.guide.ac_tag]
        if signup.runs_comp:
            fid = self.field_id()
            answer = "Yes" if signup.runs_comp == "yes" else "No"
            if fid:
                contact["fieldValues"] = [{"field": fid, "value": answer}]
            else:
                tags.append(f"runs-a-comp-{signup.runs_comp}")
        cid = str(self._call("POST", "contact/sync", json={"contact": contact})["contact"]["id"])
        self._call("POST", "contactLists", json={"contactList": {"list": self.list_id(), "contact": cid, "status": 1}})
        for t in tags:
            try:
                self._call("POST", "contactTags", json={"contactTag": {"contact": cid, "tag": self.tag_id(t)}})
            except ACError as e:
                # Already tagged comes back as 422 on some accounts; that is done, not failed.
                if " 422 " not in str(e):
                    raise
        return cid


def send_one(signup, client: Client | None = None) -> bool:
    """Try one sign-up now. Records the outcome on the row; never raises."""
    if not is_configured():
        return False
    now = timezone.now()
    signup.attempts += 1
    try:
        signup.ac_contact_id = (client or Client()).send(signup)
    except Exception as e:  # noqa: BLE001 -- one bad row must not stop the form or the batch
        signup.last_error = str(e)[:300]
        gap = BACKOFF[min(signup.attempts - 1, len(BACKOFF) - 1)]
        signup.next_try_at = now + timedelta(minutes=gap)
        signup.save(update_fields=["attempts", "last_error", "next_try_at"])
        return False
    signup.synced_at = now
    signup.last_error = ""
    signup.next_try_at = None
    signup.save(update_fields=["attempts", "ac_contact_id", "synced_at", "last_error", "next_try_at"])
    return True


def due():
    from django.db.models import Q

    from .models import GuideSignup

    now = timezone.now()
    return (GuideSignup.objects.select_related("guide")
            .filter(synced_at__isnull=True, attempts__lt=MAX_ATTEMPTS)
            .filter(Q(next_try_at__isnull=True) | Q(next_try_at__lte=now))
            .order_by("created_at"))


def send_due(limit: int = 200, http=None) -> tuple[int, int]:
    """Send what is waiting. Returns (sent, failed)."""
    if not is_configured():
        return 0, 0
    client = Client(http=http)
    sent = failed = 0
    for s in due()[:limit]:
        if send_one(s, client):
            sent += 1
        else:
            failed += 1
    return sent, failed
