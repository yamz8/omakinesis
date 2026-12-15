"""omarchy-vision: compare head tilt and palm swipe in practice mode. Nothing on the desktop is changed."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import random
import signal
import statistics
import sys
import time

from .decide import PalmSwipe, Sample, Tilt

RUNS = Path(__file__).resolve().parents[3] / "runs"
BOLD, DIM, GREEN, RED, OFF = "\033[1m", "\033[2m", "\033[32m", "\033[31m", "\033[0m"
ARROW = {"left": "◀ ◀ ◀   LEFT", "right": "RIGHT   ▶ ▶ ▶"}

BLACK = "The picture is black. Open the lid, uncover the camera or turn on a light."


class Session:
  """Feeds both detectors, records measurements only, and draws one screen."""

  def __init__(self, source, log=None, out=sys.stdout):
    self.source, self.log, self.out = iter(source), log, out
    self.tilt, self.palm = Tilt(), PalmSwipe()
    self.last = Sample(t=0.0)

  def step(self):
    s = self.last = next(self.source)
    events = [e for e in (self.tilt.feed(s), self.palm.feed(s)) if e]
    if self.log:
      self.log.write(json.dumps({**asdict(s), "events": events}) + "\n")
    return s, events

  def note(self, **data):
    if self.log:
      self.log.write(json.dumps({"note": data}) + "\n")

  def draw(self, title, line="", footer=""):
    v = self.tilt.value
    cells = ["·"] * 41
    for mark in (-self.tilt.angle, self.tilt.angle):
      cells[20 + round(mark / 1.5)] = "|"
    if v is not None:
      cells[max(0, min(40, 20 + round(v / 1.5)))] = "●"
    head = "".join(cells) if v is not None else "no face in view".center(41)
    hand = "palm ready, swipe" if self.palm.armed else "hand seen" if self.last.hand_x is not None else "no hand"
    self.out.write(
      f"\033[H\033[J\n  {DIM}omarchy-vision · practice, nothing is switched · Ctrl+C stops{OFF}\n\n"
      f"  {BOLD}{title}{OFF}\n\n      {BOLD}{line}{OFF}\n\n  head  {head}\n  hold  {'█' * round(self.tilt.progress * 20):<20}\n"
      f"  hand  {hand}\n\n  {footer}\n")
    self.out.flush()

  def run(self, seconds, title, line="", footer="", until=None):
    end, seen, drawn = None, [], 0.0
    while True:
      s, events = self.step()
      end = end if end is not None else s.t + seconds
      seen += [(s.t, e) for e in events]
      if s.t - drawn > 0.06:
        drawn = s.t
        self.draw(title, line, footer(max(0, end - s.t)) if callable(footer) else footer)
      if s.t >= end or (until and any(until(e) for e in events)):
        return seen

  def black(self):
    return self.last.light is not None and self.last.light < 4

  def calibrate(self, seconds=3.0, patience=60.0):
    start = None
    while self.last.roll is None:
      s, _ = self.step()
      start = start if start is not None else s.t
      if s.t - start > patience:
        raise RuntimeError(BLACK if self.black() else "I could not see your face. Sit in front of the camera and try again.")
      self.draw("Looking for you", BLACK if self.black() else "Sit where the camera can see your face")
    rolls, yaws, end = [], [], None
    while end is None or self.last.t < end:
      s, _ = self.step()
      end = end if end is not None else s.t + seconds
      if s.roll is not None:
        rolls.append(s.roll)
        yaws.append(s.yaw or 0.0)
      self.draw("Sit the way you normally do and look at the screen", "Measuring your normal posture…")
    if len(rolls) < 10:
      raise RuntimeError("I could not see your face. Check the light and the camera cover, then try again.")
    neutral = statistics.median(rolls)
    self.tilt, self.palm = Tilt(), PalmSwipe()
    self.tilt.neutral, self.tilt.neutral_yaw = neutral, statistics.median(yaws)
    self.note(neutral=neutral, neutral_yaw=self.tilt.neutral_yaw, spread=statistics.pstdev(rolls))


def cued(session, kind, title, count, window, rng):
  sides = [("left", "right")[i % 2] for i in range(count)]
  rng.shuffle(sides)
  hits, wrong, missed, times = 0, 0, 0, []
  for i, side in enumerate(sides):
    session.run(1.6, title, "Back to center", f"{i} of {count}")
    start = session.last.t
    session.note(cue=f"{kind}-{side}", t=start)
    seen = session.run(window, title, ARROW[side], f"{i + 1} of {count}", until=lambda e: e.startswith(kind))
    mine = [(t, e) for t, e in seen if e.startswith(kind)]
    if not mine:
      missed += 1
      mark = f"{RED}missed{OFF}"
    elif mine[0][1] == f"{kind}-{side}":
      hits += 1
      times.append(mine[0][0] - start)
      mark = f"{GREEN}got it{OFF}"
    else:
      wrong += 1
      mark = f"{RED}wrong way{OFF}"
    session.run(0.5, title, mark, f"{i + 1} of {count}")
  return {"tries": count, "right": hits, "wrong_way": wrong, "missed": missed,
          "seconds": round(statistics.median(times), 2) if times else None}


def guided(session, count=10, natural=90, rng=None):
  rng = rng or random.Random()
  session.run(5, "A short test of two ways to switch workspace", "Starting in a moment…",
              "First your head, then your hand, then a short stretch of normal sitting")
  session.calibrate()
  result = {}
  how = "A · Tilt your head toward your shoulder, hold until it says got it"
  session.run(5, how, "Get ready")
  result["tilt"] = cued(session, "tilt", how, count, 3.0, rng)
  how = "B · Hold up an open palm until it says palm ready, then swipe that way"
  session.run(6, how, "Get ready")
  result["swipe"] = cued(session, "swipe", how, count, 4.5, rng)
  session.note(natural=True, t=session.last.t)
  seen = session.run(natural, "Now act normally: read, look around, drink, scratch your head, talk", "No need to do anything",
                     lambda left: f"{left:.0f} seconds left")
  result["accidents"] = {"seconds": natural, "tilt": sum(e.startswith("tilt") for _, e in seen),
                         "swipe": sum(e.startswith("swipe") for _, e in seen)}
  session.note(result=result)
  return result


def summary(r):
  rows = [("", "Head tilt", "Palm swipe"),
          ("Right", *(f"{r[k]['right']} of {r[k]['tries']}" for k in ("tilt", "swipe"))),
          ("Wrong way", *(str(r[k]["wrong_way"]) for k in ("tilt", "swipe"))),
          ("Missed", *(str(r[k]["missed"]) for k in ("tilt", "swipe"))),
          ("Usual time", *(f"{r[k]['seconds']} s" if r[k]["seconds"] else "-" for k in ("tilt", "swipe"))),
          (f"Accidents in {r['accidents']['seconds']} s", str(r["accidents"]["tilt"]), str(r["accidents"]["swipe"]))]
  return "\n".join(f"  {a:<20}{b:<14}{c}" for a, b, c in rows)


def replay(path, **tilt):
  """Run recorded measurements through the detectors again, with other settings."""
  session = None
  events = []
  t = Tilt(**tilt)
  p = PalmSwipe()
  for line in Path(path).read_text().splitlines():
    row = json.loads(line)
    if "note" in row:
      t.neutral = row["note"].get("neutral", t.neutral)
      t.neutral_yaw = row["note"].get("neutral_yaw", t.neutral_yaw)
      continue
    row.pop("events")
    s = Sample(**row)
    events += [(s.t, e) for e in (t.feed(s), p.feed(s)) if e]
  return events


def main():
  parser = argparse.ArgumentParser(prog="omarchy-vision", description=__doc__)
  sub = parser.add_subparsers(dest="verb", required=True)
  test = sub.add_parser("test", help="Guided comparison of head tilt and palm swipe, about three minutes")
  test.add_argument("--count", type=int, default=10)
  test.add_argument("--natural", type=int, default=90)
  watch = sub.add_parser("watch", help="Print what would be switched until stopped")
  watch.add_argument("--seconds", type=float, default=600)
  again = sub.add_parser("replay", help="Check a recorded run with other tilt settings")
  again.add_argument("run")
  again.add_argument("--angle", type=float, default=16.0)
  again.add_argument("--hold", type=float, default=0.6)
  args = parser.parse_args()

  if args.verb == "replay":
    for t, event in replay(args.run, angle=args.angle, hold=args.hold):
      print(f"{t:.2f} {event}")
    return 0

  from .track import Camera
  # Closing the terminal must still put the camera's settings back.
  for name in (signal.SIGTERM, signal.SIGHUP):
    signal.signal(name, signal.default_int_handler)
  RUNS.mkdir(mode=0o700, exist_ok=True)
  path = RUNS / f"{args.verb}-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
  try:
    with Camera() as camera, path.open("w") as log:
      session = Session(camera.samples(), log)
      if args.verb == "test":
        result = guided(session, args.count, args.natural)
        print(f"\033[H\033[J\n  {BOLD}Done. The camera is off.{OFF}\n\n{summary(result)}\n\n  {DIM}Measurements, no pictures: {path}{OFF}\n")
      else:
        session.calibrate()
        said, until = "", time.monotonic() + args.seconds
        while time.monotonic() < until:
          for _, event in session.run(0.2, "Practice", said, "Tilt your head, or hold up a palm and swipe"):
            said = f"would switch: {event}"
  except KeyboardInterrupt:
    print(f"\n  Stopped. The camera is off.")
  except RuntimeError as error:
    print(f"\n  {error}", file=sys.stderr)
    return 1
  return 0


if __name__ == "__main__":
  sys.exit(main())
