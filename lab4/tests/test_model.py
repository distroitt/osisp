"""Integration tests. Run from the project root: python -m unittest discover -s tests -v."""
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / 'build' / 'philosophers.exe'


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(EXE.is_file(), 'Build the Windows API application first')

    def run_model(self, *args, code=0):
        p = subprocess.run([str(EXE), *map(str, args)], capture_output=True,
                           text=True, timeout=15, encoding='utf-8')
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return p

    def summary(self, *args, code=0):
        p = self.run_model('--quiet', *args, code=code)
        return json.loads(p.stdout.strip().splitlines()[-1])

    def check_clean(self, s):
        self.assertEqual(s['violations'], 0)
        self.assertEqual(s['held_resources'], 0)
        self.assertLessEqual(s['max_eating'], s['philosophers'] // 2)
        self.assertGreaterEqual(s['max_wait_ms'], s['mean_wait_ms'])
        self.assertTrue(all(w['tid'] > 0 for w in s['workers']))

    def test_invalid_parameters(self):
        for args in [('--philosophers', 1), ('--cycles', 0), ('--eat-ms', -1),
                     ('--student-id', 1000), ('--unknown', 1), ('--cycles', '3abc')]:
            with self.subTest(args=args):
                self.run_model(*args, code=1)

    def test_individual_formula(self):
        s = self.summary('--individual', '--student-id', 4, '--eat-ms', 0,
                         '--think-ms', 0)
        self.assertEqual((s['seed'], s['cycles']), (1388, 120))
        self.assertEqual(s['completed'], 600)
        self.assertEqual(s['timeouts'], 0)
        self.check_clean(s)

    def test_stress_contention(self):
        s = self.summary('--philosophers', 7, '--cycles', 1000,
                         '--think-ms', 0, '--eat-ms', 0)
        self.assertEqual(s['completed'], 7000)
        self.check_clean(s)

    def test_timeout_releases_first_fork(self):
        s = self.summary('--philosophers', 5, '--cycles', 30,
                         '--think-ms', 0, '--eat-ms', 20, '--wait-ms', 1)
        self.assertGreater(s['timeouts'], 0)
        self.assertEqual(s['completed'] + s['timeouts'], 150)
        self.check_clean(s)

    def test_global_deadline_cancels_and_releases(self):
        s = self.summary('--philosophers', 7, '--cycles', 10000,
                         '--eat-ms', 20, '--max-ms', 40, code=2)
        self.assertTrue(s['cancelled'])
        self.assertLess(s['elapsed_ms'], 2000)
        self.assertLess(s['completed'], 70000)
        self.check_clean(s)

    def test_log_resource_ownership(self):
        p = self.run_model('--philosophers', 5, '--cycles', 12,
                           '--eat-ms', 1, '--think-ms', 0)
        owned = {}
        last_time = -1.0
        finished = set()
        for line in p.stdout.splitlines():
            m = re.match(r'\[([\d.]+) ms\] P(\d+) TID=(\d+) (\w+)(?: RESOURCE=(\d+))?', line)
            if not m:
                continue
            t, pid, tid, event, fork = m.groups()
            self.assertGreaterEqual(float(t), last_time)
            last_time = float(t)
            pid = int(pid)
            if event == 'ACQUIRED':
                fork = int(fork)
                self.assertNotIn(fork, owned)
                held = [f for f, who in owned.items() if who == pid]
                if held:
                    self.assertLess(held[0], fork)
                owned[fork] = pid
            elif event == 'RELEASED':
                self.assertEqual(owned.pop(int(fork)), pid)
            elif event == 'EATING':
                self.assertEqual(owned.get(pid), pid)
                self.assertEqual(owned.get((pid + 1) % 5), pid)
            elif event == 'FINISHED':
                finished.add(pid)
        self.assertEqual(owned, {})
        self.assertEqual(finished, set(range(5)))

    def test_boundary_participant_counts(self):
        for n in (2, 32):
            with self.subTest(n=n):
                s = self.summary('--philosophers', n, '--cycles', 20,
                                 '--think-ms', 0, '--eat-ms', 1)
                self.assertEqual(s['completed'], n * 20)
                self.check_clean(s)

    def test_explicit_overrides_are_order_independent(self):
        s = self.summary('--cycles', 3, '--seed', 42, '--individual',
                         '--eat-ms', 0, '--think-ms', 0)
        self.assertEqual((s['cycles'], s['seed'], s['completed']), (3, 42, 15))

    def test_json_file_matches_stdout(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'result.json'
            s = self.summary('--cycles', 2, '--eat-ms', 0, '--json', path)
            self.assertEqual(json.loads(path.read_text()), s)


if __name__ == '__main__':
    unittest.main()
