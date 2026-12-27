"""Score the decision logic on the measured test data. Runs in seconds, without a camera or MediaPipe.

Usage: python3 test/evidence/score.py [angle hold]
"""
import json
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from omakinesis.decide import PalmSwipe, Sample, Tilt, Turn

DATA = ROOT / "testdata/measured"


def load(path):
  lines = [json.loads(x) for x in path.read_text().splitlines()]
  if len(lines) < 2 or "info" not in lines[0]:
    sys.exit(f"Incomplete measurements in {path}.")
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


def calibrated(detector, samples, seconds=3.0):
  """The same start as the app: the first seconds with a face give the normal posture."""
  seen = [s for s in samples if s.roll is not None]
  if not seen: return detector
  first = [s for s in seen if s.t < seen[0].t + seconds]
  detector.center(statistics.median(s.roll for s in first), statistics.median(s.yaw for s in first))
  return detector


def natural(tilt):
  """People talking or signing, who never meant to control anything."""
  rows = []
  for path in sorted(DATA.glob("video-*.jsonl")):
    info, samples = load(path)
    face = sum(s.roll is not None for s in samples) / len(samples)
    found = [detect(calibrated(d, samples), samples) for d in (Tilt(**tilt), Turn())] + [detect(PalmSwipe(), samples)]
    rows.append((path.stem[6:], info["seconds"] / 60, face, *map(len, found)))
  return rows


def trial(path, tilt):
  """A recorded guided test by a real person: what fired within four seconds of each cue."""
  cues, samples, neutral = [], [], (0.0, 0.0)
  for row in map(json.loads, path.read_text().splitlines()):
    if "note" not in row:
      row.pop("events")
      samples.append(Sample(**row))
    elif "cue" in row["note"]:
      cues.append((row["note"]["t"], row["note"]["cue"]))
    elif "neutral" in row["note"]:
      neutral = row["note"]["neutral"], row["note"]["neutral_yaw"]
  detectors = [Tilt(**tilt), Turn(), PalmSwipe()]
  for d in detectors[:2]:
    d.center(*neutral)
  events = [(s.t, e) for s in samples for d in detectors if (e := d.feed(s))]
  return [(cue, [e for t, e in events if start <= t <= start + 4]) for start, cue in cues]


def tilts(label, tilt):
  total, delays = [0] * 4, []
  for path in sorted(DATA.glob(f"tilts-{label}-*.jsonl")):
    info, samples = load(path)
    head = calibrated(Tilt(**tilt), samples, 2.5)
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
  return total, delays, sum(seen) / max(1, len(seen))


def line(name, counts, delays, extra=""):
  right, wrong, missed, more = counts
  print(f"  {name:24}{right:3} of {right + wrong + missed:<4} wrong way {wrong:<3} missed {missed:<3} extra {more:<3}"
        f"{f'{statistics.median(delays):.2f} s' if delays else '-':>8}  {extra}")


if __name__ == "__main__":
  if not any(any(DATA.glob(f"{prefix}-*.jsonl")) for prefix in ("tilts", "swipes", "video")):
    sys.exit(f"No measured data found in {DATA}.")
  from omakinesis.live import DEFAULTS
  tilt = dict(angle=DEFAULTS["angle"], hold=DEFAULTS["hold"]) | dict(zip(("angle", "hold"), map(float, sys.argv[1:3])))
  if any(DATA.glob("tilts-*.jsonl")):
    print(f"Head tilts at {tilt['angle']}°, hold {tilt['hold']} s, time from start")
  for label in ("bright-30", "bright-10", "bright-5", "room-30", "dim-30"):
    counts, delays = tilts(label, tilt)
    if sum(counts):
      line(label, counts, delays)
  if any(DATA.glob("swipes-*.jsonl")):
    print("Palm swipes, time from the start of the swipe")
  for label in ("bright-30", "bright-10", "room-30", "dim-30"):
    counts, delays, palm = swipes(label)
    if sum(counts):
      line(label, counts, delays, f"palm recognized in {palm:.0%} of still frames")
  rows = natural(tilt)
  if rows:
    print("Video results                             minutes  face    tilt  turn swipe")
  for name, minutes, face, *counts in rows:
    print(f"  {name[:40]:42}{minutes:5.2f}   {face:4.0%}  " + "".join(f"{c:6}" for c in counts))
  visible, total = sum(r[1] * r[2] for r in rows), sum(r[1] for r in rows)
  for i, (name, minutes) in enumerate((("tilt", visible), ("turn", visible), ("swipe", total))):
    if not minutes: continue
    count = sum(r[3 + i] for r in rows)
    print(f"  {name}: {count} in {minutes:.2f} min{' with a face' if i < 2 else ''}, {count / minutes * 60:.0f} an hour")
  for path in sorted((ROOT / "testdata").glob("*trial*.jsonl")):
    print(f"Real person, {path.stem}")
    for cue, fired in trial(path, tilt):
      print(f"  asked {cue:12} fired {', '.join(fired) or '-'}")
