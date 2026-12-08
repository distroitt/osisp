from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from test_search import run


class SeedTests(unittest.TestCase):
    def test_seed_is_reproducible_and_scoped(self):
        datasets = []
        with tempfile.TemporaryDirectory() as directory:
            for profile, count in (("standard", 138), ("individual", 184), ("individual", 184)):
                run_id = "test_" + uuid4().hex
                root = fr"HKEY_CURRENT_USER\Software\OSiSP\Lab06\Student_004\Run_{run_id}"
                created = run("seed", "004", run_id, profile)
                self.assertEqual(created.returncode, 0, created.stderr)
                self.assertIn(f"root={root}", created.stdout)
                self.assertIn(f"seed=1388 created={count}", created.stdout)
                duplicate = run("seed", "004", run_id, profile)
                self.assertEqual(duplicate.returncode, 1)
                self.assertIn("code=183", duplicate.stderr)
                result = run("search", root, "mAtCh", 6, Path(directory) / "tree.csv")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"visited={count}", result.stdout)
                matches = result.stdout.splitlines()[:-1]
                self.assertTrue(matches)
                self.assertTrue(all(path.startswith(root + "\\") for path in matches))
                datasets.append([path[len(root):] for path in matches])
        self.assertEqual(datasets[1], datasets[2])

    def test_invalid_parameters(self):
        for command in [
            ("seed", "004", r"bad\path", "standard"),
            ("seed", "000", "test", "standard"),
            ("seed", "004", "test", "unknown"),
            ("search", "HKCU", "x", "-1", "output.csv"),
            ("search", "HKCU", "", "2", "output.csv"),
        ]:
            with self.subTest(command=command):
                result = run(*command)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("ARGUMENTS", result.stderr)

    def test_bad_output_path(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "missing" / "results.csv"
            result = run("search", "HKCU", "match", 0, output)
            self.assertEqual(result.returncode, 1)
            self.assertIn("CSV_EXPORT", result.stderr)
            self.assertIn("CreateFileW", result.stderr)
            self.assertIn("code=3", result.stderr)
            self.assertFalse(output.exists())
