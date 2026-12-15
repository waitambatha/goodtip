"""The gradient concept skin on the home page (Ian's "Meet Good Tip" deck)."""
from django.test import TestCase, override_settings


class HomeLookTests(TestCase):
    def test_off_by_default(self):
        r = self.client.get("/")
        self.assertNotContains(r, "gt-meet.css")

    def test_query_switches_it_on_and_off_for_this_browser(self):
        self.assertContains(self.client.get("/?look=meet"), "gt-meet.css")
        self.assertContains(self.client.get("/"), "look-meet")
        self.assertNotContains(self.client.get("/?look=off"), "gt-meet.css")
        self.assertNotContains(self.client.get("/"), "gt-meet.css")

    @override_settings(DEFAULT_LOOK="meet")
    def test_a_site_can_open_in_it(self):
        self.assertContains(self.client.get("/"), "Good Tip, Mate.")
        self.assertNotContains(self.client.get("/?look=off"), "gt-meet.css")
