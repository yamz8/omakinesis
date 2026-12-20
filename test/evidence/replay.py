"""Play the newest recorded guided test (runs/, numbers only) through the live loop, as if it came from the camera.

Shows how many of the asked tilts would have switched, and what would have switched in the minute of normal work.

Usage: python3 test/evidence/replay.py
"""
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
os.environ["XDG_RUNTIME_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(ROOT / "default/vision"))
from omarchy_vision import live
from omarchy_vision.decide import Sample

samples, notes = [], []
for line in sorted((ROOT / "runs").glob("test-*.jsonl"))[-1].read_text().splitlines():
  row = json.loads(line)
  (notes if "note" in row else samples).append(row.get("note", row))
first = [n["t"] for n in notes if n.get("cue", "").startswith("tilt")][0] - 4
normal = [n["t"] for n in notes if n.get("natural")][0]
now, switched = [0.0], []


class Desktop:
  def locked(self):
    return False

  def switch(self, step):
    switched.append((round(now[0] - normal, 1), step))


class Recorded:
  pictures, dim, rate = 0, True, 30

  def __init__(self, *_, **__):
    pass

  def __enter__(self):
    return self

  def __exit__(self, *_):
    pass

  def samples(self, skip):
    for row in samples:
      if row["t"] < first:
        continue
      now[0] = row["t"]
      self.pictures += 1
      if not skip():
        yield Sample(**{k: v for k, v in row.items() if k != "events"})
    raise KeyboardInterrupt


for hold in (0.6, 0.8):
  switched.clear()
  now[0] = first
  try:
    live.Live(live.DEFAULTS | {"hold": hold}, Desktop(), live.State(), camera=Recorded, clock=lambda: now[0], sleep=None).run()
  except KeyboardInterrupt:
    pass
  print(f"hold {hold}: asked tilts that switched {sum(t < 0 for t, _ in switched)}, in the normal minute {[x for x in switched if x[0] >= 0]}")
