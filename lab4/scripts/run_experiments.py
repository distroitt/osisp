"""Run the 24 actual Windows experiments; keep each run and aggregate CSVs."""
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
EXE = ROOT / 'build' / 'philosophers.exe'


def main():
    DATA.mkdir(exist_ok=True)
    if not EXE.exists():
        raise SystemExit('Build first: powershell -ExecutionPolicy Bypass -File scripts/build.ps1')
    metadata = {
        'os': platform.platform(), 'version': platform.version(),
        'architecture': platform.machine(), 'logical_processors': os.cpu_count(),
        'processor': os.environ.get('PROCESSOR_IDENTIFIER', platform.processor()),
        'compiler': subprocess.check_output(['g++', '--version'], text=True).splitlines()[0],
        'binary_sha256': hashlib.sha256(EXE.read_bytes()).hexdigest(),
        'source_sha256': hashlib.sha256((ROOT / 'src/main.cpp').read_bytes()).hexdigest(),
        'started_utc': datetime.now(timezone.utc).isoformat(),
        'method': 'sequential processes, quiet mode, 3 repetitions, fixed shuffled order',
    }
    (DATA / 'environment.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    subprocess.run([str(EXE), '--quiet', '--cycles', '10', '--eat-ms', '1'],
                   check=True, stdout=subprocess.DEVNULL, timeout=15)
    jobs = [(profile, n, eat, rep) for profile in ['standard', 'individual']
            for n in [5, 7] for eat in [5, 20] for rep in [1, 2, 3]]
    random.Random(1388).shuffle(jobs)
    rows, worker_rows = [], []
    for index, (profile, n, eat, rep) in enumerate(jobs, 1):
        name = f'{profile}_n{n}_eat{eat}_run{rep}'
        args = [str(EXE), '--quiet', '--philosophers', str(n), '--eat-ms', str(eat),
                '--think-ms', '5', '--wait-ms', '10000', '--max-ms', '120000']
        if profile == 'individual':
            args.extend(['--individual', '--student-id', '4'])
        result = subprocess.run(args, text=True, capture_output=True, timeout=130)
        if result.returncode:
            raise RuntimeError(f'{name}: {result.stdout}\n{result.stderr}')
        s = json.loads(result.stdout)
        assert s['completed'] == s['philosophers'] * s['cycles']
        assert s['violations'] == s['held_resources'] == s['timeouts'] == s['api_error'] == 0
        assert not s['cancelled']
        s['command'] = ['build/philosophers.exe', *args[1:]]
        s['recorded_utc'] = datetime.now(timezone.utc).isoformat()
        (DATA / f'{name}.json').write_text(json.dumps(s, indent=2), encoding='utf-8')
        row = {'profile': profile, 'run': rep, **{k: v for k, v in s.items()
               if k not in ['workers', 'command', 'recorded_utc']}}
        rows.append(row)
        for worker in s['workers']:
            worker_rows.append({'profile': profile, 'philosophers': n,
                                'eat_ms': eat, 'run': rep, **worker})
        print(f'{index:02}/24 {name}: {s["elapsed_ms"]:.2f} ms; '
              f'wait={s["mean_wait_ms"]:.2f} ms; violations={s["violations"]}', flush=True)
    rows.sort(key=lambda r: (r['profile'], r['philosophers'], r['eat_ms'], r['run']))
    for path, values in [(DATA / 'results.csv', rows), (DATA / 'workers.csv', worker_rows)]:
        with path.open('w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=list(values[0]))
            writer.writeheader()
            writer.writerows(values)
    metadata['finished_utc'] = datetime.now(timezone.utc).isoformat()
    (DATA / 'environment.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
