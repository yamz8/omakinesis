"""Play the newest recorded guided test (numbers only) through the live loop, as if it came from the camera.

Shows how many of the asked tilts would have switched, and what would have switched in the minute of normal work.

Usage: python3 test/evidence/replay.py [test-file.jsonl]
"""
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
scratch = tempfile.TemporaryDirectory()
os.environ["XDG_RUNTIME_DIR"] = scratch.name
sys.path.insert(0, str(ROOT))
from omakinesis import live
from omakinesis.decide import Sample
from omakinesis.track import RUNS
from accidents import Desktop
from score import match

samples, notes = [], []
path = Path(sys.argv[1]) if len(sys.argv) > 1 else max(RUNS.glob("test-*.jsonl"), default=None)
if not path or not path.is_file():
  sys.exit(f"No guided measurements in {RUNS}. Supply a test-*.jsonl file.")
try:
  for line in path.read_text().splitlines():
    row = json.loads(line)
    if not isinstance(row, dict) or not isinstance(row.get("note", row), dict):
      raise ValueError("Expected a measurement or note")
    (notes if "note" in row else samples).append(row.get("note", row))
except (ValueError, OSError) as error:
  sys.exit(f"Cannot read {path}: {error}")
cues = [n for n in notes if "cue" in n and "t" in n]
tilts = [n for n in cues if n["cue"].startswith("tilt-")]
quiet = next((n for n in notes if n.get("natural")), None)
if not samples or not tilts or not quiet or any("t" not in s for s in samples):
  sys.exit(f"Incomplete guided test in {path}. Need tilt cues and a quiet interval.")
first, normal = tilts[0]["t"] - 4, quiet["t"]
duration = quiet.get("seconds", next((n["result"]["natural_seconds"] for n in notes if "result" in n), samples[-1]["t"] - normal))
if samples[-1]["t"] + .001 < normal + duration:
  sys.exit(f"Incomplete quiet interval in {path}.")
# Older recordings did not flag warm-up cues. Never credit the same switch twice.
windows = []
for i, cue in enumerate(cues):
  if cue["cue"].startswith("tilt-") and cue.get("scored", True):
    end = min(cue["t"] + cue.get("window", 4), cues[i+1]["t"] if i+1 < len(cues) else normal)
    windows.append((cue["t"], end, cue["cue"]))
neutral = next((n for n in notes if "neutral" in n), {})
now, switched = [0.0], []


class Workspace(Desktop):
  def switch(self, step):
    switched.append((now[0], "tilt-right" if step == "+1" else "tilt-left"))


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
      if row["t"] > normal + duration:
        break
      now[0] = row["t"]
      self.pictures += 1
      if not skip():
        yield Sample(**{k: v for k, v in row.items() if k != "events"})
    raise KeyboardInterrupt


for hold in dict.fromkeys([neutral.get("hold", live.DEFAULTS["hold"]), 0.6, 0.8]):
  switched.clear()
  now[0] = first
  try:
    live.Live(live.DEFAULTS | {"hold": hold, "angle": neutral.get("angle", live.DEFAULTS["angle"])}, Workspace(), live.State(), camera=Recorded, clock=lambda: now[0], sleep=None, plugged=lambda: []).run()
  except KeyboardInterrupt:
    pass
  asked = [(t, side) for t, side in switched if any(a <= t <= b for a, b, _ in windows)]
  right, wrong, missed, extra, _ = match(asked, windows)
  accidents = [(round(t - normal, 2), side) for t, side in switched if normal <= t <= normal + duration]
  print(f"hold {hold}: asked tilts that switched {right + wrong} of {len(windows)}, "
        f"correct {right}, wrong way {wrong}, missed {missed}, extra within cues {extra}, "
        f"during {duration:g} quiet seconds {accidents}")
