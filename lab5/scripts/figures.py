"""Rebuild the two report plots from data/runs.csv and the diagram from PlantUML."""
import argparse
import csv
import math
import os
import re
from pathlib import Path
from statistics import mean

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"


def font(size, bold=False):
    path = FONTS / ("timesbd.ttf" if bold else "times.ttf")
    return ImageFont.truetype(str(path), size)


def plot(rows, metric, title, unit, tick, decimals, path):
    groups = sorted({int(r["clients"]) for r in rows})
    values = [[float(r[metric]) for r in rows if int(r["clients"]) == n] for n in groups]
    image = Image.new("RGB", (1100, 590), "white")
    draw = ImageDraw.Draw(image)
    left, right, top, bottom = 125, 1060, 100, 490
    maximum = math.ceil(max(max(group) for group in values) / tick) * tick
    draw.text((550, 33), title, fill="black", font=font(37, True), anchor="mt")
    draw.text((left, 75), unit, fill="black", font=font(27), anchor="ls")

    def y(value):
        return bottom - (bottom - top) * value / maximum

    for number in range(round(maximum / tick) + 1):
        value = number * tick
        pos = y(value)
        draw.line((left, pos, right, pos), fill="#d1d1d1", width=2)
        draw.text((left - 12, pos), f"{value:g}".replace(".", ","), fill="black",
                  font=font(25), anchor="rm")
    draw.line((left, top, left, bottom, right, bottom), fill="black", width=3)
    spacing = (right - left) / len(groups)
    for index, (group, samples) in enumerate(zip(groups, values)):
        x = left + spacing * (index + 0.5)
        average = mean(samples)
        draw.rectangle((x - 70, y(average), x + 70, bottom), fill="#c2c2c2",
                       outline="black", width=2)
        low, high = y(min(samples)), y(max(samples))
        draw.line((x, low, x, high), fill="black", width=4)
        for pos in (low, high):
            draw.line((x - 16, pos, x + 16, pos), fill="black", width=4)
        text = f"{average:.{decimals}f}".replace(".", ",")
        draw.text((x + 83, y(average)), text, fill="black", font=font(28), anchor="lm")
        draw.text((x, bottom + 13), str(group), fill="black", font=font(27), anchor="mt")
    draw.text((550, 552), "Количество клиентов, чел.", fill="black", font=font(30), anchor="mt")
    image.save(path)


def sequence(source, path):
    code = source.read_text(encoding="utf-8")
    participants = re.findall(r'^participant "(.+)" as (\w+)$', code, re.M)
    events = re.findall(r"^(\w+) (->|-->) (\w+)\s*:\s*(.+)$", code, re.M)
    step = 52
    width, height = 1200, 100 + len(events) * step
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    positions = {}
    for i, (name, alias) in enumerate(participants):
        x = 140 + i * 460
        positions[alias] = x
        draw.rectangle((x - 130, 10, x + 130, 58), outline="black", width=2)
        draw.text((x, 35), name, fill="black", font=font(32), anchor="mm")
        for y in range(60, height - 8, 16):
            draw.line((x, y, x, y + 8), fill="#888888", width=2)

    for i, (sender, arrow, recipient, message) in enumerate(events):
        start, end = positions[sender], positions[recipient]
        y = 98 + step * i
        if start == end:
            draw.line((start, y - 9, start + 42, y - 9, start + 42, y + 7, start, y + 7),
                      fill="black", width=2)
            draw.polygon([(start, y + 7), (start + 10, y + 2), (start + 10, y + 12)], fill="black")
            draw.text((start + 48, y - 12), message, fill="black", font=font(27), anchor="ls")
            continue
        draw.text(((start + end) // 2, y - 6), message, fill="black", font=font(27), anchor="ms")
        if arrow == "-->":
            for x in range(min(start, end), max(start, end), 14):
                draw.line((x, y, x + 8, y), fill="black", width=2)
        else:
            draw.line((start, y, end, y), fill="black", width=2)
        back = end - (12 if end > start else -12)
        draw.polygon([(end, y), (back, y - 6), (back, y + 6)], fill="black")
    image.save(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "runs.csv")
    parser.add_argument("--output", type=Path, default=ROOT / "report" / "figures")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with args.data.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    plot(rows, "duration_ms", "Длительность серии сообщений", "Время, мс",
         15, 2, args.output / "duration.png")
    plot(rows, "mean_operation_ms", "Среднее время клиентской операции", "Время, мс",
         0.10, 3, args.output / "operation.png")
    sequence(ROOT / "diagrams" / "sequence.puml", args.output / "sequence.png")


if __name__ == "__main__":
    main()
