"""omakinesis: switch workspaces with a head tilt, or practice the movements in a window."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import random
import signal
import statistics
import sys
import time

from .decide import PalmSwipe, Sample, Tilt, Turn
from .track import RUNS
BLACK = "The picture is black. Open the lid or turn on a light."
KINDS = {"tilt": "Head tilt", "turn": "Head turn", "swipe": "Palm swipe"}
HOW = {
  "tilt": ("Tilt: bring your ear toward your shoulder and hold", "Tilt {} until the lines meet"),
  "turn": ("Turn: look to the side and hold for a moment", "Look {}"),
  "swipe": ("Swipe: hold up an open palm until the ring is green", "Now swipe {}"),
}


class Session:
  """Feeds the detectors, records measurements only, and drives the screen."""

  def __init__(self, source, screen, log=None):
    self.source, self.screen, self.log = iter(source), screen, log
    self.detectors = {"tilt": Tilt(), "turn": Turn(), "swipe": PalmSwipe()}
    self.last = Sample(t=0.0)

  def step(self, **view):
    s = self.last = next(self.source)
    events = [e for d in self.detectors.values() if (e := d.feed(s))]
    if self.log:
      self.log.write(json.dumps({**asdict(s), "events": events}) + "\n")
    self.screen(self, **view)
    return s, events

  def note(self, **data):
    if self.log:
      self.log.write(json.dumps({"note": data}) + "\n")
      self.log.flush()

  def run(self, seconds, until=None, footer="", **view):
    """Show one view for a while. Stops early when until(events) is true. Returns the timed events."""
    end, seen = None, []
    while True:
      left = seconds if end is None else max(0, end - self.last.t)
      s, events = self.step(footer=footer.format(left=f"{left:.0f}"), **view)
      end = end if end is not None else s.t + seconds
      seen += [(s.t, e) for e in events]
      if s.t >= end or (until and until(events)):
        return seen

  def black(self):
    return self.last.light is not None and self.last.light < 4

  def calibrate(self, seconds=3.0, patience=60.0):
    start = None
    while self.last.roll is None:
      s, _ = self.step(title="Looking for you", line=BLACK if self.black() else "Sit where the camera can see your face")
      start = start if start is not None else s.t
      if s.t - start > patience:
        raise RuntimeError(BLACK if self.black() else "I could not see your face. Sit in front of the camera and try again.")
    for _ in range(5):
      began, rolls, yaws = self.last.t, [], []
      while self.last.t < began + seconds:
        s, _ = self.step(title="Learning how you normally sit", line="Look at the screen and hold still")
        if s.roll is not None:
          rolls.append(s.roll)
          yaws.append(s.yaw or 0.0)
      if len(rolls) >= 10 and statistics.pstdev(rolls) < 3 and statistics.pstdev(yaws) < 5:
        break
    else:
      raise RuntimeError("I could not get a steady look at your face. Please try again.")
    roll, yaw = statistics.median(rolls), statistics.median(yaws)
    self.detectors = {"tilt": Tilt(), "turn": Turn(), "swipe": PalmSwipe()}
    for kind in ("tilt", "turn"):
      self.detectors[kind].center(roll, yaw)
    self.note(neutral=roll, neutral_yaw=yaw)


def ready(session, kind, patience, **view):
  """Back to center for head movements, a held palm for the swipe. The direction is only shown after this."""
  d = session.detectors[kind]
  line = "Hold up your open palm" if kind == "swipe" else "Back to the center"
  session.run(1.0, kind=kind, line=line, **view)
  session.run(patience, until=lambda _: d.centered, kind=kind, line=line, **view)
  return d.centered


def ask(session, kind, side, window, **view):
  start = session.last.t
  session.note(cue=f"{kind}-{side}", t=start)
  hit = lambda events: any(e.startswith(kind) for e in events)
  every = session.run(window, until=hit, kind=kind, side=side, line=HOW[kind][1].format(side), **view)
  seen = [(t - start, e) for t, e in every if e.startswith(kind)]
  others = [e for _, e in every if not e.startswith(kind)]
  if not seen:
    return "missed", None, others
  # The palm is held before the arrow shows, the head after it. Count the hold for both.
  held = session.detectors[kind].arm if kind == "swipe" else 0
  return ("right" if seen[0][1] == f"{kind}-{side}" else "wrong_way"), seen[0][0] + held, others


SAY = {"right": ("Got it", "good"), "wrong_way": ("Wrong way", "bad"), "missed": ("Missed", "bad"), "not_ready": ("Skipped", "bad")}


def method(session, kind, count, rng):
  title = HOW[kind][0]
  session.run(4, kind=kind, title=title, line=KINDS[kind])
  for side in ("left", "right"):
    if not ready(session, kind, 15, title=title, footer="Try it once, this one is not counted"):
      continue
    outcome, *_ = ask(session, kind, side, 15, title=title, footer="Try it once, take your time")
    line, mark = SAY[outcome]
    session.run(0.9, kind=kind, title=title, line=line, mark=mark)
  sides = [("left", "right")[i % 2] for i in range(count)]
  rng.shuffle(sides)
  score, times = {"tries": count, "right": 0, "wrong_way": 0, "missed": 0, "not_ready": 0, "others": 0}, []
  for i, side in enumerate(sides):
    footer = f"{i + 1} of {count}"
    if ready(session, kind, 8, title=title, footer=footer):
      outcome, took, others = ask(session, kind, side, 4, title=title, footer=footer)
      score["others"] += len(others)
      times += [took] if outcome == "right" else []
    else:
      outcome = "not_ready"
    score[outcome] += 1
    line, mark = SAY[outcome]
    session.run(0.7, kind=kind, title=title, line=line, mark=mark, footer=footer)
  return {**score, "seconds": round(statistics.median(times), 2) if times else None}


def guided(session, count=6, natural=60, rng=None):
  rng = rng or random.Random()
  session.calibrate()
  order = rng.sample(list(KINDS), len(KINDS))  # so that practice and tiredness don't always help the same one
  result = {kind: method(session, kind, count, rng) for kind in order}
  result["order"] = order
  session.note(natural=True, t=session.last.t)
  seen = session.run(natural, title="Last part: no movements to make", line="Read, look around, scratch your head",
                     footer="{left} seconds left")
  result["accidents"] = {kind: sum(e.startswith(kind) for _, e in seen) for kind in KINDS}
  result["natural_seconds"] = natural
  session.note(result=result)
  return result


def summary(r):
  rows = [["", *KINDS.values()],
          ["Right", *(f"{r[k]['right']} of {r[k]['tries']}" for k in KINDS)],
          ["Wrong way", *(str(r[k]["wrong_way"]) for k in KINDS)],
          ["Missed", *(str(r[k]["missed"]) for k in KINDS)],
          ["Never ready", *(str(r[k]["not_ready"]) for k in KINDS)],
          ["Set off another", *(str(r[k]["others"]) for k in KINDS)],
          ["Usual time", *(f"{r[k]['seconds']} s" if r[k]["seconds"] else "-" for k in KINDS)],
          [f"Accidents in {r['natural_seconds']} s", *(str(r["accidents"][k]) for k in KINDS)]]
  return "\n".join("  " + "".join(f"{cell:<{20 if i == 0 else 13}}" for i, cell in enumerate(row)) for row in rows)


def main():
  parser = argparse.ArgumentParser(prog="omakinesis", description=__doc__)
  sub = parser.add_subparsers(dest="verb", required=True)
  test = sub.add_parser("test", help="Guided comparison of the three movements, about four minutes")
  test.add_argument("--count", type=int, default=6)
  test.add_argument("--natural", type=int, default=60)
  watch = sub.add_parser("watch", help="Try one movement freely until stopped")
  watch.add_argument("kind", choices=KINDS)
  watch.add_argument("--seconds", type=float, default=600)
  run = sub.add_parser("run", help="What `on` and `learn` start in the background")
  run.add_argument("--learn", action="store_true", help="The guided practice, on practice windows")
  run.add_argument("--stay", action="store_true", help="Leave camera control on after the practice")
  run.add_argument("--save", action="store_true", help="Write the measurements of the practice down in ~/.local/state/omakinesis, as numbers")
  sub.add_parser("clean", help="What runs after it ends")
  sub.add_parser("check", help="Show what the camera gives the tracking")
  args = parser.parse_args()

  # Closing the terminal must still put the camera's settings back.
  for name in (signal.SIGTERM, signal.SIGHUP):
    signal.signal(name, signal.default_int_handler)
  if args.verb == "run" and args.learn:
    from . import live
    from .learn import Practice, listen

    def practice(options, desktop, state):
      p = Practice(options, desktop, state, save=args.save)
      listen(p)
      return p
    return live.run(practice, args.stay)
  if args.verb in ("run", "clean"):
    from . import live
    return getattr(live, args.verb)()

  from .live import settings
  from .track import Camera
  if args.verb == "check":
    from . import check
    try:
      return check.run(settings()["camera"])
    except KeyboardInterrupt:
      return 0
    except RuntimeError as error:
      print(f"\n  {error}", file=sys.stderr)
      return 1
  from .window import Closed, Window
  RUNS.mkdir(parents=True, exist_ok=True)
  RUNS.chmod(0o700)
  # Only the test is recorded. Where someone looks all day is nobody's business, so free practice leaves nothing.
  path = RUNS / f"test-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
  try:
    with Camera(settings()["camera"]) as camera, (path if args.verb == "test" else Path("/dev/null")).open("w") as log:
      window = Window(camera.measure)
      session = Session(camera.samples(), window.paint, log)
      if args.verb == "test":
        result = guided(session, args.count, args.natural)
        best = "   ".join(f"{KINDS[k]} {result[k]['right']}/{result[k]['tries']}" for k in KINDS)
        print(f"\n{summary(result)}\n\n  Measurements, no pictures: {path}\n", flush=True)
        session.run(8, title=best, line="Done, thank you", footer="This window closes in {left}")
      else:
        session.calibrate()
        said, clear, until = HOW[args.kind][0], 0.0, session.last.t + args.seconds
        while session.last.t < until:
          for _, event in session.run(0.5, kind=args.kind, title="Free practice, nothing is switched", line=said):
            if event.startswith(args.kind):
              said, clear = f"Would switch {event.partition('-')[2]}", session.last.t + 1.5
          if session.last.t > clear:
            said = HOW[args.kind][0]
      window.close()
  except (KeyboardInterrupt, Closed):
    print("\n  Stopped. The camera is off.")
  except RuntimeError as error:
    print(f"\n  {error}", file=sys.stderr)
    return 1
  return 0


if __name__ == "__main__":
  sys.exit(main())
