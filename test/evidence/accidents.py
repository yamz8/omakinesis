"""What the whole program would have done to the windows of people who only talk, sign or gesture. The real tracking and
rules run on videos in their own time, with a pretend desktop of three windows per fresh workspace. State stays in a temporary directory.

Usage: omakinesis python test/evidence/accidents.py [--awake] [--tilt] [--seconds N] [video ...]
  --awake   measure as before resting was added, to compare
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
import math
from multiprocessing import get_context
import os
from pathlib import Path
import re
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


class Desktop:
  """Three windows side by side, and only what the program asks for."""

  def __init__(self):
    self.workspace, self.windows, self.steps = 2, {}, []
    self.populate()

  def populate(self):
    # An accidental tilt should not suppress subsequent hand tests on an empty workspace.
    first = len(self.windows)
    for i in range(3):
      address = f"0x{first + i:x}"
      self.windows[address] = dict(address=address, at=[640 * i, 30], size=[640, 1050], floating=False,
                                   fullscreen=0, pinned=False, grouped=[], monitor=0, workspace=dict(id=self.workspace))
    self.active = f"0x{first + 1:x}"

  def shown(self): return True
  def locked(self): return False
  def tell(self, *_): pass
  def switch(self, step):
    self.steps.append(step)
    self.workspace = max(1, self.workspace + int(step))
    self.active = next((a for a, w in self.windows.items() if w["workspace"]["id"] == self.workspace), None)
    if self.active is None:
      self.populate()
    return True

  def ask(self, command):
    if command.startswith("j/"):
      what = command[2:].split()[0]
      return json.dumps({"activewindow": self.windows.get(self.active, {}), "clients": list(self.windows.values()), "activeworkspace": dict(id=self.workspace),
                         "monitors": [dict(id=0, x=0, y=0, width=1920, height=1080, scale=1, transform=0, reserved=[0, 30, 0, 0])], "getoption": dict(int=5)}[what])
    if found := re.search(r'focus\({ window = "address:(\w+)"', command):
      self.active = found[1]
    elif "window.float(" in command:
      self.windows[self.active]["floating"] = 'action = "on"' in command
    elif found := re.search(r"window.move\(.* x = (-?\d+), y = (-?\d+)", command):
      self.windows[self.active]["at"] = [int(x) for x in found.groups()]
    elif 'workspace = "r' in command:
      self.workspace = max(1, self.workspace + (1 if "r+1" in command else -1))
      self.windows[self.active]["workspace"]["id"] = self.workspace
    elif "fullscreen" in command:
      self.windows[self.active]["fullscreen"] = 2 if '"set"' in command else 0
    elif found := re.search(r"resize\(.* x = (-?\d+), y = (-?\d+)(, relative)?", command):
      w = self.windows[self.active]
      w["size"] = [max(50, a + int(b)) if found[3] else int(b) for a, b in zip(w["size"], found.groups())]
    return "ok"


def watch(job):
  os.nice(10)  # the desktop goes first
  path, start, seconds, options = job
  with tempfile.TemporaryDirectory() as scratch:
    os.environ["XDG_RUNTIME_DIR"] = scratch
    return measure(path, start, seconds, options)


def measure(path, start, seconds, options):
  import cv2
  from omakinesis import live, track
  cv2.setNumThreads(1)
  now, spent, did = [1000.0], [0.0], []

  class Film:
    name, key, rate, promised, dim, pictures, measured = "", "", 30.0, 30.0, False, 0, 0
    face = hand = True
    hands, resting = 1, False
    def __init__(self, *_, **__): self.movement, self.measure = track.Movement(), track.Measure()
    def __enter__(self):
      # Live reads the camera rate before asking for the first sample.
      self.film = cv2.VideoCapture(str(path))
      self.rate = self.promised = self.film.get(cv2.CAP_PROP_FPS)
      return self
    def __exit__(self, *_):
      self.film.release()
      self.measure.close()
    def samples(self, skip):
      film, fps = self.film, self.rate
      film.set(cv2.CAP_PROP_POS_FRAMES, start * fps)
      for i in range(int(seconds * fps)):
        if not film.grab():
          break
        now[0] = 1000 + i / fps
        self.pictures += 1
        if skip():
          continue
        ok, frame = film.retrieve()
        if not ok:
          continue
        frame = cv2.resize(frame, (800, 600 * frame.shape[0] * 4 // (frame.shape[1] * 3)))
        began = time.process_time()
        if options["awake"] or not self.resting or self.movement.since(frame, now[0]):
          Film.measured += 1
          s = self.measure.sample(frame, now[0], False, self.face, self.hand, self.hands)
          spent[0] += time.process_time() - began
          yield s
        else:
          spent[0] += time.process_time() - began
      raise KeyboardInterrupt

  class Watched(live.Live):
    def did(self, what): did.append((round(start + now[0] - 1000, 1), what))
  desktop = Desktop()
  w = Watched(live.DEFAULTS | dict(tilt=options["tilt"], grab=True, throw=True, stretch=True, fullscreen=True), desktop, live.State(), camera=Film, clock=lambda: now[0], sleep=lambda s: None, plugged=lambda: [])
  try:
    w.run()
  except KeyboardInterrupt:
    pass
  if not Film.measured:
    raise RuntimeError(f"No readable frames in {path} at {start}s.")
  return path.stem, min(seconds, now[0] - 1000 + 1 / w.rate), Film.measured, spent[0], did


if __name__ == "__main__":
  parser = argparse.ArgumentParser()
  parser.add_argument("--awake", action="store_true")
  parser.add_argument("--tilt", action="store_true")
  parser.add_argument("--seconds", type=int, default=240, help="of each video")
  parser.add_argument("videos", nargs="*", type=Path)
  a = parser.parse_args()
  paths = a.videos or sorted((ROOT / "testdata").glob("video*/*.*"))
  if not paths or a.seconds <= 0:
    parser.error("Supply at least one test video and a positive duration.")
  import cv2
  jobs = []
  for path in paths:
    if not path.is_file():
      parser.error(f"Expected a video file: {path}")
    film = cv2.VideoCapture(str(path))
    count, fps = film.get(cv2.CAP_PROP_FRAME_COUNT), film.get(cv2.CAP_PROP_FPS)
    film.release()
    if not (0 < fps < math.inf and 0 < count < math.inf):
      parser.error(f"Cannot read video timing: {path}")
    long = min(a.seconds, count / fps)
    jobs += [(path, at, min(60, long - at), dict(awake=a.awake, tilt=a.tilt)) for at in range(0, math.ceil(long), 60) if (long - at) * fps >= .99]
  if not jobs:
    parser.error("No readable videos.")
  total = {}
  with ProcessPoolExecutor(4, mp_context=get_context("spawn")) as pool:
    for stem, seconds, measured, spent, did in pool.map(watch, jobs):
      t = total.setdefault(stem, [0, 0, 0, []])
      for i, x in enumerate((seconds, measured, spent, did)):
        t[i] += x
  for stem, (seconds, measured, spent, did) in total.items():
    print(f"{stem[:44]:45}{seconds:4.0f}s  {measured / seconds:4.1f} looked at a second, {spent / seconds:4.0%} of a core  {' '.join(f'{at:.0f}s:{what}' for at, what in did if what != 'drop')}")
  whole = [sum(t[i] for t in total.values()) for i in range(3)]
  print(f"together {whole[0] / 60:.2f} min, {whole[1] / whole[0]:.1f} looked at a second, {whole[2] / whole[0]:.0%} of a core, {sum(what != 'drop' for t in total.values() for _, what in t[3])} accidents")
