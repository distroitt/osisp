from argparse import ArgumentParser
from collections import defaultdict
import csv
from pathlib import Path
from statistics import mean, stdev

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

PROJECT = Path(__file__).resolve().parents[1]
PROFILES = {
    "standard": ("Стандартное дерево", "#2358a5", "o"),
    "individual": ("Индивидуальное дерево", "#a14125", "s"),
}


def draw(groups, metric, title, ylabel, output):
    fig, ax = plt.subplots(figsize=(8, 4.5), layout="constrained")
    depths = sorted({depth for _, depth in groups})
    for profile, (label, color, marker) in PROFILES.items():
        x = [depth for depth in depths if (profile, depth) in groups]
        samples = [[float(row[metric]) for row in groups[profile, depth]] for depth in x]
        y = [mean(values) for values in samples]
        if metric == "search_ms":
            spread = [stdev(values) for values in samples]
            ax.errorbar(x, y, yerr=spread, label=label, color=color, marker=marker,
                        linewidth=2, capsize=4)
        else:
            ax.plot(x, y, label=label, color=color, marker=marker, linewidth=2)
            for depth, count in zip(x, y):
                offset = 8 if profile == "individual" else -14
                ax.annotate(f"{count:g}", (depth, count), xytext=(0, offset),
                            textcoords="offset points", ha="center", color=color)
    ax.set(title=title, xlabel="Предельная глубина поиска, уровни", ylabel=ylabel, xticks=depths)
    ax.set_ylim(bottom=0)
    ax.grid(axis="y", alpha=0.25)
    ax.spines[["right", "top"]].set_visible(False)
    ax.legend(loc="upper left", frameon=False)
    fig.savefig(output, dpi=180)
    plt.close(fig)


def main():
    parser = ArgumentParser()
    parser.add_argument("--data", type=Path, default=PROJECT / "data" / "measurements.csv")
    parser.add_argument("--output", type=Path, default=PROJECT / "diagrams")
    args = parser.parse_args()

    groups = defaultdict(list)
    with args.data.open(newline="", encoding="utf-8-sig") as file:
        for row in csv.DictReader(file):
            groups[row["profile"], int(row["depth"])].append(row)

    args.output.mkdir(parents=True, exist_ok=True)
    draw(groups, "search_ms", "Зависимость времени поиска от глубины",
         "Среднее время поиска, мс (± стандартное отклонение)", args.output / "search_time.png")
    draw(groups, "matched", "Зависимость числа совпадений от глубины",
         "Найдено подразделов, шт.", args.output / "matches.png")


if __name__ == "__main__":
    main()
