"""Rebuild all charts and diagrams from real CSV data. Requires matplotlib."""
import csv
from collections import defaultdict
from pathlib import Path
from statistics import mean, stdev
import math
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'diagrams'
COLORS = ['#25577b', '#b35d28', '#42765b', '#805c91']
plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 10,
                     'axes.spines.top': False, 'axes.spines.right': False,
                     'figure.facecolor': 'white', 'savefig.facecolor': 'white'})


def save(fig, name):
    fig.savefig(OUT / f'{name}.png', dpi=190, bbox_inches='tight')
    fig.savefig(OUT / f'{name}.svg', bbox_inches='tight')
    plt.close(fig)


def main():
    OUT.mkdir(exist_ok=True)
    with (ROOT / 'data/results.csv').open(encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    groups = defaultdict(list)
    for r in rows:
        groups[r['profile'], int(r['philosophers']), int(r['eat_ms'])].append(r)

    fig, ax = plt.subplots(figsize=(7.1, 4.0))
    index = 0
    for profile, title in [('standard', '100 циклов'), ('individual', '120 циклов')]:
        for n in [5, 7]:
            values = [[float(r['elapsed_ms']) / 1000 for r in groups[profile, n, e]]
                      for e in [5, 20]]
            ax.errorbar([5, 20], [mean(v) for v in values],
                        yerr=[stdev(v) for v in values], capsize=4, marker='o',
                        color=COLORS[index], label=f'N={n}, {title}')
            index += 1
    ax.set(xlabel='Заданная длительность приёма пищи, мс',
           ylabel='Время выполнения, с', xticks=[5, 20])
    ax.grid(axis='y', alpha=.22)
    ax.legend(frameon=False, fontsize=9)
    fig.tight_layout()
    save(fig, 'execution_time')

    fig, axes = plt.subplots(1, 2, figsize=(7.4, 3.8), sharey=True)
    wait_upper = 0
    for ax, eat in zip(axes, [5, 20]):
        for index, n in enumerate([5, 7]):
            g = groups['individual', n, eat]
            vals = [float(r['mean_wait_ms']) for r in g]
            maxvals = [float(r['max_wait_ms']) for r in g]
            wait_upper = max(wait_upper, mean(vals) + stdev(vals))
            x = index
            ax.bar(x, mean(vals), width=.55, color=COLORS[index],
                   yerr=stdev(vals), capsize=4)
            ax.text(x, mean(vals) + stdev(vals) + 1, f'{mean(vals):.1f}',
                    ha='center', va='bottom')
            ax.text(x, 1, f'max {max(maxvals):.0f}', ha='center', va='bottom',
                    color='white', fontsize=9)
        ax.set(title=f'Еда {eat} мс, 120 циклов', xticks=[0, 1],
               xticklabels=['5 философов', '7 философов'])
        ax.grid(axis='y', alpha=.18)
    axes[0].set_ylim(0, wait_upper * 1.28)
    axes[0].set_ylabel('Среднее ожидание двух вилок, мс')
    fig.tight_layout()
    save(fig, 'waiting_time')

    with (ROOT / 'data/workers.csv').open(encoding='utf-8') as f:
        workers = [r for r in csv.DictReader(f) if r['profile'] == 'individual'
                   and r['philosophers'] == '7' and r['eat_ms'] == '20']
    fig, ax = plt.subplots(figsize=(7.1, 3.6))
    values = [[float(w['mean_wait_ms']) for w in workers if int(w['id']) == i]
              for i in range(7)]
    ax.bar(range(7), [mean(v) for v in values], yerr=[stdev(v) for v in values],
           capsize=4, color=COLORS[0])
    ax.set(xlabel='Номер философа', ylabel='Среднее ожидание, мс', xticks=range(7))
    ax.grid(axis='y', alpha=.2)
    fig.tight_layout()
    save(fig, 'per_philosopher')

    fig, ax = plt.subplots(figsize=(6.8, 4.1))
    ax.set_aspect('equal')
    for i in range(5):
        angle = math.pi / 2 - i * 2 * math.pi / 5
        x, y = 1.35 * math.cos(angle), 1.35 * math.sin(angle)
        ax.text(x, y, f'P{i}\nпоток', ha='center', va='center',
                bbox=dict(boxstyle='circle,pad=.5', fc='#eaf0f4', ec=COLORS[0]))
        a = angle + math.pi / 5
        fx, fy = .92 * math.cos(a), .92 * math.sin(a)
        ax.text(fx, fy, f'F{i}\nCS', ha='center', va='center', fontsize=9,
                bbox=dict(boxstyle='round,pad=.3', fc='#f5eee6', ec=COLORS[1]))
    ax.text(0, 0, 'Вилка Fi между\nPi и P(i−1) mod N', ha='center', va='center', fontsize=9)
    ax.set(xlim=(-2.05, 2.05), ylim=(-1.85, 1.95))
    ax.axis('off')
    fig.tight_layout()
    save(fig, 'resources')

    fig, ax = plt.subplots(figsize=(7, 5.5))
    labels = ['THINKING: задержка 1..think_ms',
              'WAITING: first = min(left, right)',
              'Захват first, затем second = max(left, right)',
              'EATING: обе вилки принадлежат потоку',
              'Освободить second, затем first',
              'Следующий цикл или FINISHED']
    for i, label in enumerate(labels):
        y = 6.1 - i
        box = FancyBboxPatch((.25, y - .23), 5.7, .52,
                             boxstyle='round,pad=.06', fc='#eef2f5', ec=COLORS[0])
        ax.add_patch(box)
        ax.text(3.1, y + .03, label, ha='center', va='center', fontsize=10)
        if i < len(labels) - 1:
            ax.annotate('', xy=(3.1, y - .7), xytext=(3.1, y - .3),
                        arrowprops=dict(arrowstyle='->', color=COLORS[0]))
    ax.text(3.1, -.05, 'Тайм-аут: освободить захваченные вилки и пропустить цикл.\n'
            'Общий срок: освободить вилки и завершить поток.', ha='center', va='top', fontsize=9)
    ax.set(xlim=(0, 6.3), ylim=(-.7, 6.7))
    ax.axis('off')
    fig.tight_layout()
    save(fig, 'algorithm')


if __name__ == '__main__':
    main()
