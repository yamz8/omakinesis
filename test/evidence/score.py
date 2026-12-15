"""Score the decision logic on the measured test data. Runs in seconds, without a camera or MediaPipe.

Usage: python3 test/evidence/score.py [angle hold]
"""
import json
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "default/vision"))
from omarchy_vision.decide import PalmSwipe, Sample, Tilt

DATA = ROOT / "testdata/measured"


def load(path):
  lines = [json.loads(x) for x in path.read_text().splitlines()]
  return lines[0]["info"], [Sample(**x) for x in lines[1:]]


def detect(detector, samples):
  return [(s.t, e) for s in samples if (e := detector.feed(s))]


def match(events, windows):
  """windows: (start, end, expected). Returns right, wrong way, missed, extra and the delays."""
  right = wrong = missed = used = 0
  delays = []
  for start, end, expected in windows:
    mine = [(t, e) for t, e in events if start <= t <= end]
    used += len(mine[:1])
    if not mine:
      missed += 1
    elif mine[0][1] == expected:
      right += 1
      delays.append(mine[0][0] - start)
    else:
      wrong += 1
  return right, wrong, missed, len(events) - used, delays


def natural(tilt):
  """People talking or signing, who never meant to control anything. Their own median posture is the neutral."""
  rows = []
  for path in sorted(DATA.glob("video-*.jsonl")):
    info, samples = load(path)
    seen = [s for s in samples if s.roll is not None]
    if not seen:
      continue
    head, palm = Tilt(**tilt), PalmSwipe()
    head.neutral = statistics.median(s.roll for s in seen)
    head.neutral_yaw = statistics.median(s.yaw for s in seen)
    rows.append((path.stem[6:], info["seconds"], len(seen) / len(samples), detect(head, samples), detect(palm, samples)))
  return rows


def tilts(label, tilt):
  total, delays = [0] * 4, []
  for path in sorted(DATA.glob(f"tilts-{label}-*.jsonl")):
    info, samples = load(path)
    head = Tilt(**tilt)
    head.neutral = statistics.median(s.roll for s in samples if s.roll is not None and s.t < 2.5)
    head.neutral_yaw = statistics.median(s.yaw for s in samples if s.yaw is not None and s.t < 2.5)
    windows = [(a, d + .3, "tilt-right" if peak > 0 else "tilt-left") for a, _, _, d, peak in info["plan"]]
    *counts, more = match(detect(head, samples), windows)
    total = [a + b for a, b in zip(total, counts)]
    delays += more
  return total, delays


def swipes(label):
  total, delays, seen = [0] * 4, [], []
  for path in sorted(DATA.glob(f"swipes-{label}-*.jsonl")):
    info, samples = load(path)
    windows = [(go, go + length + rest + .3, "swipe-right" if side > 0 else "swipe-left") for _, go, length, side, _, rest in info["plan"]]
    *counts, more = match(detect(PalmSwipe(), samples), windows)
    total = [a + b for a, b in zip(total, counts)]
    delays += more
    for a, go, *_ in info["plan"]:
      seen += [s.palm for s in samples if a <= s.t < go]
  return total, delays, sum(seen) / len(seen)


def line(name, counts, delays, extra=""):
  right, wrong, missed, more = counts
  print(f"  {name:24}{right:3} of {right + wrong + missed:<4} wrong way {wrong:<3} missed {missed:<3} extra {more:<3}"
        f"{f'{statistics.median(delays):.2f} s' if delays else '-':>8}  {extra}")


if __name__ == "__main__":
  tilt = dict(zip(("angle", "hold"), map(float, sys.argv[1:3])))
  print("Head tilts, time from the start of the tilt")
  for label in ("bright-30", "bright-10", "bright-5", "room-30", "dim-30"):
    line(label, *tilts(label, tilt))
  print("Palm swipes, time from the start of the swipe")
  for label in ("bright-30", "bright-10", "room-30", "dim-30"):
    counts, delays, palm = swipes(label)
    line(label, counts, delays, f"palm recognized in {palm:.0%} of still frames")
  print("Accidents, people talking or signing")
  rows = natural(tilt)
  for name, seconds, face, head, palm in rows:
    print(f"  {name[:44]:46}{seconds / 60:5.1f} min  face {face:4.0%}  tilt {len(head):3}  swipe {len(palm):3}")
  minutes = sum(r[1] for r in rows) / 60
  print(f"  total {minutes:.0f} min: tilt {sum(len(r[3]) for r in rows)}, swipe {sum(len(r[4]) for r in rows)}")
