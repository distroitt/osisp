from pathlib import Path
import csv
import subprocess
import tempfile
import unittest
from uuid import uuid4
import winreg

PROJECT = Path(__file__).resolve().parents[1]
EXE = PROJECT / "build" / "lab06.exe"


def run(*arguments):
    return subprocess.run(
        [str(EXE), *map(str, arguments)], capture_output=True, encoding="utf-8"
    )


class SearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.subkey = r"Software\OSiSP\Lab06\Student_004\Run_test_" + uuid4().hex
        cls.root = "HKEY_CURRENT_USER\\" + cls.subkey
        cls.fixture = ("Group", r"Group\МаРкЕр,А", r"Group\МаРкЕр,А\leaf",
                       r"Group\МаРкЕр,А\leaf\МАРКЕР_Б", "Other")
        for name in cls.fixture:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, cls.subkey + "\\" + name):
                pass

    @classmethod
    def tearDownClass(cls):
        for name in reversed(cls.fixture):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, cls.subkey + "\\" + name)
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, cls.subkey)

    def test_depth_and_full_unicode_paths(self):
        expected = [self.root + "\\" + self.fixture[i] for i in (1, 3)]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "совпадения.csv"
            for depth, count in ((0, 0), (1, 0), (2, 1), (4, 2)):
                with self.subTest(depth=depth):
                    result = run("search", self.root, "маркер", depth, output)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    with output.open(encoding="utf-8-sig", newline="") as file:
                        reader = csv.DictReader(file)
                        self.assertEqual(reader.fieldnames, ["path"])
                        self.assertEqual([row["path"] for row in reader], expected[:count])

    def test_missing_key(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "missing.csv"
            result = run("search", self.root + "\\missing", "маркер", 2, output)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("RegOpenKeyExW", result.stderr)
            self.assertIn("code=2", result.stderr)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
