"""How well hand shapes are told apart, on labelled photos of people at webcam distance (see testdata/SOURCES.txt).

Usage: ~/.local/share/omakinesis/venv/bin/python test/evidence/poses.py   (writes testdata/measured/poses.jsonl)
"""
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.dup2(os.open(os.devnull, os.O_WRONLY), 2)
import cv2
from omakinesis.track import Measure

rows = []
for folder in sorted((ROOT / "testdata/gestures").iterdir()):
  for path in sorted(folder.iterdir()):
    measure = Measure(face=False)  # a new one for each photo: the tracker expects pictures that follow each other
    picture = cv2.imread(str(path))
    for i in range(3):
      s = measure.sample(picture, i / 30)
    measure.close()
    rows.append(dict(label=folder.name, file=path.name, pose=s.pose, pinch=s.pinch, reach=s.reach))
(ROOT / "testdata/measured/poses.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))

print(f"{'photo of':10}{'n':>4}{'hand seen':>11}{'Closed_Fist':>13}{'Open_Palm':>11}   pinch 10/50/90%      reach 10/50/90%")
for label in dict.fromkeys(r["label"] for r in rows):
  mine = [r for r in rows if r["label"] == label]
  seen = [r for r in mine if r["pinch"] is not None]
  spread = lambda key: " ".join(f"{sorted(r[key] for r in seen)[int(q * (len(seen) - 1))]:.2f}" for q in (.1, .5, .9))
  part = lambda pose: f"{sum(r['pose'] == pose for r in mine) / len(mine):.0%}"
  print(f"{label:10}{len(mine):4}{len(seen) / len(mine):11.0%}{part('Closed_Fist'):>13}{part('Open_Palm'):>11}   {spread('pinch'):21}{spread('reach')}")
