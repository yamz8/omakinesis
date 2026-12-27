"""Grabs set off by people who talk or sign and never meant one. Usage: python3 test/evidence/grabs.py"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from omakinesis.decide import Grab, Sample

total = {"signing": [0, 0, 0.0], "talking": [0, 0, 0.0]}
paths = sorted((ROOT / "testdata/measured").glob("video-*.jsonl"))
if not paths:
  sys.exit("No measured videos in testdata/measured.")
for path in paths:
  first, *rows = map(json.loads, path.read_text().splitlines())
  info = first["info"]
  if not rows or "reach" not in rows[0]:
    continue
  grab, armed, grabs, was, at = Grab(), 0, 0, False, []
  for row in rows:
    event = grab.feed(Sample(**row))
    armed += grab.armed and not was
    was = grab.armed
    if event == "grab":
      grabs += 1
      at.append(round(row["t"]))
  kind = total["signing" if "ASL" in path.stem or "Deaf" in path.stem else "talking"]
  for i, x in enumerate((armed, grabs, info["seconds"] / 60)):
    kind[i] += x
  print(f"{path.stem[6:50]:46}{info['seconds'] / 60:5.2f} min  palm held {armed:3}  grabs {grabs:3}  at {at}")
for name, (armed, grabs, minutes) in total.items():
  if minutes:
    print(f"{name}: {minutes:.2f} min, palm held {armed}, grabs {grabs} ({grabs / minutes * 60:.0f} per hour)")
