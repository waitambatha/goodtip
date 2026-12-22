"""sync_newsposts fills in a file the other side lacks (Ian, 22 Dec 2026)."""
import tempfile
from pathlib import Path

from django.test import TestCase

from admin_panel.models import NewsPost
from sysadmin.management.commands.sync_newsposts import Command


class FillMissingFilesTests(TestCase):
    def setUp(self):
        self.src = Path(tempfile.mkdtemp())
        self.dest = Path(tempfile.mkdtemp())
        (self.src / "seo").mkdir()
        (self.src / "seo" / "card.jpg").write_bytes(b"card")
        self.post = NewsPost.objects.create(title="A story", slug="a-story", og_image="seo/card.jpg")

    def test_a_share_card_the_other_side_lacks_is_copied(self):
        Command()._fill_missing_files(self.post, self.src, self.dest)
        self.assertEqual((self.dest / "seo" / "card.jpg").read_bytes(), b"card")

    def test_a_file_already_there_is_never_overwritten(self):
        (self.dest / "seo").mkdir()
        (self.dest / "seo" / "card.jpg").write_bytes(b"theirs")
        Command()._fill_missing_files(self.post, self.src, self.dest)
        self.assertEqual((self.dest / "seo" / "card.jpg").read_bytes(), b"theirs")
