import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent / "sync"))

import sync_subjects  # noqa: E402
from sync_subjects import select  # noqa: E402


class SelectTest(unittest.TestCase):
    NAMES = ["1010", "0009", "999", "notes", "1011_old", "1011"]

    def test_all_keeps_only_integer_names_in_numeric_order(self):
        self.assertEqual(select(self.NAMES, " ALL "), ["0009", "999", "1010", "1011"])

    def test_range_is_inclusive_and_numeric(self):
        self.assertEqual(select(self.NAMES, "9 - 1010"), ["0009", "999", "1010"])
        self.assertEqual(select(self.NAMES, "2000-3000"), [])

    def test_invalid(self):
        for bad in ("", "1011", "20-10", "a-b", "1-2-3"):
            self.assertIsNone(select(self.NAMES, bad), bad)


class ConfigTest(unittest.TestCase):
    def load(self, address):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.txt"
            cfg.write_text(f"SMB_ADDRESS={address}\nSSH_ADDRESS=me@host\nSSH_DIR=/data\n")
            with mock.patch.object(sync_subjects, "CONFIG", cfg):
                return sync_subjects.load_config()[:2]

    def test_smb_address_forms(self):
        self.assertEqual(self.load("smb://srv/Share/a/b c/"), ("srv", "Share/a/b c"))
        self.assertEqual(self.load(r"\\srv\Share"), ("srv", "Share"))
        with self.assertRaises(SystemExit):
            self.load("smb://srv")


class CollectionTest(unittest.TestCase):
    def test_blank_uses_source_folder_name(self):
        for typed, source, expected in (
            ("", "6-mo_Raw", "6-mo_Raw"),
            ("  ", "6 mo (raw)", "6_mo__raw_"),
            ("mine", "6-mo_Raw", "mine"),
        ):
            with mock.patch("builtins.input", return_value=typed):
                self.assertEqual(sync_subjects.ask_collection(source), expected)


if __name__ == "__main__":
    unittest.main()
