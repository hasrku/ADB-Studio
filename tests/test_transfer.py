"""Exercise the real transfer engine with disposable local files."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app import Cancelled, Engine, Job, Store, walk


class TransferTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / "source"
        self.target = self.root / "target"
        self.source.mkdir()
        self.target.mkdir()
        self.fs = Store()

    def copy(self, path, action="skip", event=lambda *args: None):
        job = Job(self.fs, self.fs, str(path), str(self.target))
        engine = Engine(self.root / "journal", event=event, ask=lambda *args: action)
        return engine.execute(job, walk(self.fs, str(path)), 0)

    def test_binary_and_empty_entries(self):
        (self.source / "empty").mkdir()
        (self.source / ".hidden").touch()
        data = bytes(range(256)) * 5000
        (self.source / "clip.bin").write_bytes(data)
        self.copy(self.source)
        result = self.target / "source"
        self.assertTrue((result / "empty").is_dir())
        self.assertEqual((result / ".hidden").read_bytes(), b"")
        self.assertEqual((result / "clip.bin").read_bytes(), data)

    def test_merge_conflicts(self):
        for action, expected, extra in (
            ("skip", "old", None),
            ("both", "old", ("clip (2).txt", "new")),
            ("overwrite", "new", ("clip (previous 2).txt", "old")),
        ):
            with self.subTest(action=action):
                folder = self.source / action
                dest = self.target / action
                for base, value in ((folder, "new"), (dest, "old")):
                    (base / "nested").mkdir(parents=True)
                    (base / "nested" / "clip.txt").write_text(value)
                (dest / "keep.txt").touch()
                (folder / "added.txt").touch()
                self.copy(folder, action)
                self.assertTrue((dest / "keep.txt").exists())
                self.assertTrue((dest / "added.txt").exists())
                self.assertEqual((dest / "nested" / "clip.txt").read_text(), expected)
                if extra:
                    self.assertEqual((dest / "nested" / extra[0]).read_text(), extra[1])

    def test_cancel_before_commit(self):
        src = self.source / "clip.txt"
        src.write_text("new")
        dest = self.target / src.name
        dest.write_text("old")

        def cancel(*args):
            if args[-1] == "Staged":
                raise Cancelled()

        with self.assertRaises(Cancelled):
            self.copy(src, "overwrite", cancel)
        self.assertEqual(src.read_text(), "new")
        self.assertEqual(dest.read_text(), "old")
        self.assertEqual(list(self.target.iterdir()), [dest])
