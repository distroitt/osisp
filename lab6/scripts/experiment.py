from argparse import ArgumentParser
import csv
from pathlib import Path
import platform
from statistics import mean
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4
import winreg

PROJECT = Path(__file__).resolve().parents[1]
FIELDS = ("profile", "student", "seed", "run_id", "pattern", "depth", "trial",
          "search_ms", "export_ms", "visited", "matched", "errors", "csv_bytes")
TOTALS = {"standard": 138, "individual": 184}


def call(exe, directory, log, *args):
    process = subprocess.run([str(exe), *map(str, args)], cwd=directory,
                             capture_output=True, encoding="utf-8")
    log.append(process.stderr)
    if process.returncode:
        raise RuntimeError(f"lab06 exited with {process.returncode}\n{process.stderr}")
    return process.stdout


def registry_paths(root):
    """Independently enumerate each depth for checking counts and returned paths."""
    pending = [(root, 0)]
    while pending:
        parent, depth = pending.pop()
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, parent.split("\\", 1)[1]) as key:
            count = winreg.QueryInfoKey(key)[0]
            children = [winreg.EnumKey(key, index) for index in range(count)]
        for name in children:
            path = parent + "\\" + name
            yield path, depth + 1
            pending.append((path, depth + 1))


def save_csv(path, columns, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = ArgumentParser()
    parser.add_argument("--student", default="004")
    parser.add_argument("--depths", nargs="+", type=int, default=[2, 4, 6])
    parser.add_argument("--pattern", default="mAtCh", help="ASCII filter for the synthetic datasets")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path, default=PROJECT / "data")
    args = parser.parse_args()
    if args.repeats < 3 or any(not 0 <= depth <= 512 for depth in args.depths):
        parser.error("Use at least three repeats and depths in 0..512")
    if not args.pattern or not args.pattern.isascii():
        parser.error("Use a nonempty ASCII pattern for the experiment")
    if len(set(args.depths)) != len(args.depths):
        parser.error("Depths must be distinct")

    exe = PROJECT / "build" / "lab06.exe"
    log, records, observations = [], [], []
    example = b""
    with TemporaryDirectory() as directory:
        for profile in TOTALS:
            run_id = profile + "_" + uuid4().hex[:12]
            created = call(exe, directory, log, "seed", args.student, run_id, profile).splitlines()
            root = created[0].removeprefix("root=")
            seed_stats = dict(field.split("=", 1) for field in created[1].split())
            expected_seed = 1000 + int(args.student) * 97
            if int(seed_stats["created"]) != TOTALS[profile] or int(seed_stats["seed"]) != expected_seed:
                raise RuntimeError(f"Unexpected {profile} dataset: {seed_stats}")

            for depth in args.depths:
                for trial in range(1, args.repeats + 1):
                    name = f"{profile}_{depth}_{trial}.csv"
                    console = call(exe, directory, log, "search", root, args.pattern, depth, name)
                    *printed, stats = console.splitlines()
                    metrics = dict(field.split("=", 1) for field in stats.split())
                    result = Path(directory) / name
                    with result.open(newline="", encoding="utf-8-sig") as file:
                        actual = [row["path"] for row in csv.DictReader(file)]
                    if printed != actual or len(actual) != int(metrics["matched"]) or int(metrics["errors"]):
                        raise RuntimeError(f"Output validation failed for {name}")
                    records.append(dict(profile=profile, student=args.student, seed=expected_seed,
                                        run_id=run_id, pattern=args.pattern, depth=depth, trial=trial,
                                        **metrics, csv_bytes=result.stat().st_size))
                    observations.append((root, depth, int(metrics["visited"]), actual))
                    if profile == "individual" and depth == max(args.depths) and trial == 1:
                        example = result.read_bytes()

        # Verify using a second traversal after the timed runs to avoid warming the registry first.
        for root in {row[0] for row in observations}:
            paths = list(registry_paths(root))
            for observed_root, depth, visited, actual in observations:
                if root != observed_root:
                    continue
                within_depth = [path for path, level in paths if level <= depth]
                expected = sorted(path for path in within_depth
                                  if args.pattern.lower() in path.rsplit("\\", 1)[-1].lower())
                if visited != len(within_depth) or actual != expected:
                    raise RuntimeError(f"Registry verification failed for {root} at depth {depth}")

    args.output.mkdir(parents=True, exist_ok=True)
    save_csv(args.output / "measurements.csv", FIELDS, records)
    metrics = ("search_ms", "export_ms", "visited", "matched", "errors", "csv_bytes")
    summaries = []
    for profile in TOTALS:
        for depth in args.depths:
            runs = [row for row in records if row["profile"] == profile and row["depth"] == depth]
            averages = {metric: f"{mean(float(row[metric]) for row in runs):.6f}" for metric in metrics}
            summaries.append(dict(profile=profile, depth=depth, trials=len(runs), **averages))
    save_csv(args.output / "summary.csv", ("profile", "depth", "trials", *metrics), summaries)
    (args.output / "sample_matches.csv").write_bytes(example)
    (args.output / "experiment.log").write_text("".join(log), encoding="utf-8")
    (args.output / "environment.txt").write_text(
        f"Windows {platform.version()}\nArchitecture: {platform.machine()}\n"
        "Same machine for all runs. Timing: QueryPerformanceCounter.\n", encoding="utf-8")
    print(f"Verified {len(records)} runs against the registry.")


if __name__ == "__main__":
    main()
