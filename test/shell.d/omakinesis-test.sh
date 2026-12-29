#!/bin/bash

set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
cd "$ROOT"  # Python looks for modules in the current folder first
python=${OMAKINESIS_PYTHON:-${XDG_DATA_HOME:-$HOME/.local/share}/omakinesis/venv/bin/python}
if [[ ! -x "$python" ]]; then python="$ROOT/.venv/bin/python"; fi
if [[ ! -x "$python" ]]; then python=/usr/bin/python3; fi
"$python" - <<'PY'
import random
from types import SimpleNamespace as P
from omakinesis.decide import PalmSwipe, Sample, Tilt, Turn
from omakinesis.track import eye_roll
from omakinesis.__main__ import Session, guided, summary

FPS = 20
def play(d, segments, key="roll", **fixed):
  """segments: (seconds, value or (from, to)); returns fired events."""
  t, out = 0.0, []
  for seconds, v in segments:
    n = round(seconds * FPS)
    for i in range(n):
      x = v[0] + (v[1] - v[0]) * i / n if isinstance(v, tuple) else v
      e = d.feed(Sample(t=t, **{key: x}, **fixed))
      out += [e] if e else []
      t += 1 / FPS
  return out

# Head tilt
assert play(Tilt(), [(1, 0), (1, 20), (1, 0)]) == ["tilt-right"]
assert play(Tilt(), [(1, 0), (1, -20), (1, 0)]) == ["tilt-left"]
assert play(Tilt(), [(1, 0), (6, 20)]) == ["tilt-right"], "a long hold fires once"
assert play(Tilt(), [(1, 0), (1, 20), (.5, 10), (1, 20)]) == ["tilt-right"], "half way back does not re-arm"
assert play(Tilt(), [(1, 0), (1, 20), (1, 0), (1, 20)]) == ["tilt-right"] * 2
assert play(Tilt(), [(1, 0), (.25, 20), (1, 0)]) == [], "a quick tilt is ignored"
assert play(Tilt(), [(3, 9)]) == [], "a lean below the angle is ignored"
assert play(Tilt(), [(1, 0), (2, (0, 24)), (1, 24)]) == [], "slowly sinking to one side is ignored"
assert play(Tilt(), [(1, 0)] + [(.2, (17, 32)), (.2, (32, 17))] * 4) == [], "a head that keeps moving is ignored"
assert play(Tilt(), [(1, 0), (1, 20), (.1, 0), (1, -20)]) == ["tilt-right"], "swinging straight to the other side is ignored"
assert play(Tilt(), [(1, 0), (.3, 20), (.3, -20), (1, 0)]) == [], "swapping sides restarts the hold"
assert play(Tilt(), [(1, 0), (1, 25)], yaw=40) == [], "a turned head is ignored"
assert play(Tilt(), [(1, 0), (1, 20), (1, None), (1, 20)]) == ["tilt-right"], "losing the face is not a return to center"
assert play(Tilt(), [(1, 0), (.3, 20), (.3, None), (.3, 20), (1, 0)]) == [], "losing the face restarts the hold"
bent = Tilt(); bent.center(10, 0)
assert play(bent, [(2, 12), (1, 28)]) == ["tilt-right"], "angles count from the person's own posture"
aside = Tilt(); aside.center(0, -38)
assert play(aside, [(1, 0), (1, 20)], yaw=-40) == ["tilt-right"], "a laptop beside the main screen still works"
rng = random.Random(1)
noisy = Tilt()
assert [e for i in range(2000) if (e := noisy.feed(Sample(t=i / FPS, roll=rng.gauss(0, 4))))] == [], "jitter never fires"

for lost in (dict(roll=None), dict(roll=20, yaw=60)):
  d = Tilt()
  shown = [Sample(t=i / FPS, **(lost if 20 <= i < 40 else dict(roll=0 if i < 20 else 20))) for i in range(60)]
  assert [e for s in shown if (e := d.feed(s))] == [], "a head that comes back already tilted is ignored"
d = Tilt()
assert [e for i in range(60) if (e := d.feed(Sample(t=i / FPS, roll=None if i == 25 else 0 if i < 20 else 20)))] == ["tilt-right"], "one missed picture does not cancel a tilt"
assert play(Tilt(), [(1, 0), (60, (0, 12)), (.3, (12, 32)), (1, 32)]) == ["tilt-right"], "the center follows a sinking posture"
assert play(Tilt(), [(1, 0), (.3, (0, 25)), (.35, 25), (.3, (25, 14)), (1, 12)]) == [], "the angle has to last until the end of the hold"
assert play(Tilt(), [(1, 0), (60, (0, 7)), (1, 7), (1, -12)]) == ["tilt-left"], "the center also follows a small lean"
rng = random.Random(3); d = Tilt()
assert [e for i in range(60) if (e := d.feed(Sample(t=i / FPS, roll=(0 if i < 20 else 22) + rng.uniform(-4, 4))))] == ["tilt-right"], "a shaky measurement still counts"
d = Tilt(); play(d, [(1, 0), (.1, 20)])
assert not d.centered, "a tilted head is not ready for the next cue"

# Palm swipe
swipe = lambda seg, palm=True: play(PalmSwipe(), seg, "hand_x", palm=palm)
assert swipe([(.8, .4), (.3, (.4, .75)), (.3, .75)]) == ["swipe-right"]
assert swipe([(.8, .6), (.3, (.6, .25)), (.3, .25)]) == ["swipe-left"]
assert swipe([(.8, .4), (.3, (.4, .75)), (.3, (.75, .4)), (.2, .4)]) == ["swipe-right"], "moving back is not a swipe"
assert swipe([(.3, (.2, .8)), (.3, (.8, .2))]) == [], "waving without holding still first is ignored"
assert swipe([(.8, .4), (.3, (.4, .75))], palm=False) == [], "only an open palm arms it"
d = PalmSwipe()
assert [d.feed(Sample(t=i / FPS, palm=True, hand="Left" if i < 20 else "Right", hand_x=.2 if i < 20 else .65)) for i in range(40)] == [None] * 40, "the tracker changing to the other hand is not a swipe"
assert swipe([(.8, .3), (3, (.3, .7))]) == [], "a slow drift is ignored"

def hands(*rows):
  """rows: (seconds, from x, to x, palm, hand, y)"""
  d, t, out = PalmSwipe(), 0.0, []
  for seconds, a, b, palm, hand, y in rows:
    n = max(1, round(seconds * 30))
    for i in range(n):
      e = d.feed(Sample(t=t, palm=palm, hand=hand, hand_x=None if a is None else a + (b - a) * i / n, hand_y=y if not isinstance(y, tuple) else y[0] + (y[1] - y[0]) * i / n))
      out += [e] if e else []
      t += 1 / 30
  return out
R = "Right"
assert hands((1, .7, .7, True, R, .4), (.2, .7, .3, False, R, .4), (.2, .3, .3, False, R, .4)) == ["swipe-left"]
assert hands((1, .7, .7, True, R, .4), (.03, .2, .2, True, R, .4), (1, .7, .7, True, R, .4)) == [], "a one-picture jump is not a swipe"
assert hands((1, .7, .7, True, R, .4), (1, .2, .2, True, R, .4)) == [], "another person's right hand is not a swipe"
assert hands((1, .5, .5, True, R, .4), (3, .5, .5, False, R, .4), (.2, .5, .9, False, R, .4)) == [], "a fist long after the palm is not a swipe"
assert hands((1, .5, .5, True, R, .4), (.3, .5, .72, True, R, (.4, .9)), (.2, .72, .72, True, R, .9)) == [], "lowering the hand is not a swipe"
assert hands((1, .7, .7, True, R, .4), (.6, None, None, False, "", 0), (.2, .2, .2, False, R, .4)) == [], "a hand that left and came back is not a swipe"
assert hands((.8, .4, .7, True, R, .4), (.2, .7, .3, False, R, .4)) == [], "a palm that never held still does not arm it"
assert hands((1, .7, .7, True, R, .4), (.2, .7, .3, True, R, .4), (.6, .3, .3, True, R, .4), (.1, .3, .6, True, R, .4)) == ["swipe-left"], "there is a pause between swipes"
d = PalmSwipe()
xs = [.7] * 20 + [.6, .45, .3, .2, .2, .2]
assert [e for i, x in enumerate(xs) if (e := d.feed(Sample(t=i / FPS, palm=i < 20, hand="Left" if i == 21 else "Right", hand_x=x)))] == ["swipe-left"], "one misnamed picture does not cancel a swipe"

# Head turn
assert play(Turn(), [(1, 0), (1, 35), (1, 0)], "yaw") == ["turn-left"]
assert play(Turn(), [(1, 0), (1, -35), (1, 0)], "yaw") == ["turn-right"]
assert play(Turn(), [(1, 0), (1, 20), (1, 0)], "yaw") == [], "a small turn is ignored"
assert play(Turn(), [(1, 0)] + [(.2, (27, 50)), (.2, (50, 27))] * 4, "yaw") == [], "looking around is ignored"
second = [(1, 0), (40, 35), (2, 0), (1, 35)]
assert play(Turn(), second, "yaw") == ["turn-left", "turn-left"], "coming back from a second screen is not a turn"
assert play(Turn(), [(1, 0), (.3, 35), (1, 0)], "yaw") == [], "a glance is ignored"

# The eye line in an unmirrored picture: the person's right eye is on the left, and drops when they tilt right.
assert abs(eye_roll(P(x=.4, y=.5), P(x=.6, y=.5), 640, 480)) < 1e-6
assert eye_roll(P(x=.4, y=.55), P(x=.6, y=.45), 640, 480) > 15

# The guided test, with a person who tilts and turns when asked, and never shows a hand.
class Person:
  kind = side = ""
  def screen(self, session, kind="", side="", **view):
    if side and not self.side:
      assert session.detectors[kind].centered, "a cue only comes when the person is ready"
    self.kind, self.side = kind, side
  def samples(self):
    t = 0.0
    while True:
      sign = {"left": -1, "right": 1}.get(self.side, 0)
      yield Sample(t=t, roll=3 + (22 * sign if self.kind == "tilt" else 0), yaw=-4 - (35 * sign if self.kind == "turn" else 0))
      t += 1 / FPS
class Stranger(Person):
  """Holds up a palm when asked and always goes the wrong way."""
  def samples(self):
    t, x = 0.0, .5
    while True:
      x = max(.1, x - .08) if self.side == "right" else min(.9, x + .08) if self.side == "left" else .5
      yield Sample(t=t, roll=0, yaw=0, hand="Right", hand_x=x if self.kind == "swipe" else None, hand_y=.4, palm=not self.side)
      t += 1 / FPS
try:
  Session((Sample(t=i / FPS) for i in range(2000)), lambda *_, **view: None).calibrate()
  raise AssertionError("waited forever for a face")
except RuntimeError:
  pass
p = Stranger()
r = guided(Session(p.samples(), p.screen), count=4, natural=5, rng=random.Random(2))
assert r["swipe"]["wrong_way"] == 4 and r["tilt"]["missed"] == 4, r
p = Person()
r = guided(Session(p.samples(), p.screen), count=4, natural=5, rng=random.Random(2))
assert r["tilt"]["right"] == r["turn"]["right"] == 4 and r["swipe"]["not_ready"] == 4, r
assert r["accidents"] == {"tilt": 0, "turn": 0, "swipe": 0}, r
assert "4 of 4" in summary(r)

# Which camera, and what it is asked for.
from omakinesis import cameras
F = cameras.Found
color, grey = frozenset({"MJPG", "YUYV"}), frozenset({"GREY"})
laptop = [F("/dev/video0", "Laptop Cam", "a", False, color), F("/dev/video1", "Laptop Cam", "a", False), F("/dev/video2", "Laptop Cam", "a", False, grey)]
usb = [F("/dev/video3", "Desk Cam", "b", True, color), F("/dev/video4", "Desk Cam", "b", True)]
assert cameras.choose(laptop).device == "/dev/video0", "never the infrared camera"
assert cameras.choose(laptop + usb).name == "Desk Cam" and cameras.choose(usb + laptop).name == "Desk Cam", "a plugged-in camera goes first, wherever it is listed"
assert cameras.choose(laptop + usb, "laptop").device == "/dev/video0" and cameras.choose(laptop + usb, "/dev/video3").name == "Desk Cam"
assert cameras.choose([F("/dev/video1", "Old", "c", None, color), *laptop]).name == "Old", "a computer that does not say counts before built in"
for none, wanted in (([], "auto"), (laptop[1:], "auto"), (laptop, "desk"), (laptop, "/dev/video2")):
  try: cameras.choose(none, wanted)
  except RuntimeError: continue
  raise AssertionError(wanted)
import pathlib, tempfile
usb_root = pathlib.Path(tempfile.mkdtemp())
for number, port in enumerate(("1-3", "1-4")):  # two of one model, with the same serial number
  (usb_root / port / "x").mkdir(parents=True); (usb_root / "nodes" / f"video{number}").mkdir(parents=True)
  for name, text in dict(idVendor="046d", idProduct="08e2", serial="1", removable="removable").items(): (usb_root / port / name).write_text(text)
  (usb_root / "nodes" / f"video{number}" / "name").write_text("Desk Cam"); (usb_root / "nodes" / f"video{number}" / "device").symlink_to(usb_root / port / "x")
one, two = cameras.connected(usb_root / "nodes", formats=lambda device: color)
assert one.key != two.key and one.external and cameras.plugged(usb_root / "nodes") == ["video0", "video1"], "each gets its own settings back"
best = cameras.best_mode
assert best([("MJPG", 1280, 720, 30.0), ("MJPG", 640, 480, 30.0), ("YUYV", 640, 480, 30.0)]) == ("MJPG", 640, 480, 30.0)
assert best([("YUYV", 640, 480, 30.0), ("MJPG", 1280, 720, 60.0), ("MJPG", 1920, 1080, 60.0)]) == ("MJPG", 1280, 720, 60.0), "the fastest, but not a huge picture"
assert best([("MJPG", 320, 240, 120.0), ("MJPG", 640, 480, 30.0)])[1] == 640, "not a picture too small to find a hand in"
assert best([("GREY", 640, 480, 30.0)]) is None and best([("YUYV", 320, 240, 15.0)]) == ("YUYV", 320, 240, 15.0)

# The camera's own settings always come back. Everything below is fake: no camera is opened.
import contextlib, io, json, os, signal, sys, tempfile, time, types
import numpy as np
from omakinesis import track
os.environ["XDG_RUNTIME_DIR"] = tempfile.mkdtemp()
OWN = {"auto_exposure": 3, "exposure_time_absolute": 600, "gain": 1}
RANGE = {"gain": (1, 8), "exposure_time_absolute": (10, 626), "auto_exposure": (0, 3)}
state, room, calls = dict(OWN), {"dark": True, "delay": .06}, []
there = [F("/dev/video0", "Laptop Cam", "a", False, color)]

class time:  # a clock that only the pretend camera moves
  now = 1000.0
  def monotonic(): return time.now
  def sleep(seconds): time.now += seconds + 1e-5
track.time = time
class Capture:
  def __init__(self, *_):
    calls.append("open")
    self.mute = room.get("mute", 0) > 0
    room["mute"] = room.get("mute", 0) - 1
  def isOpened(self): return True
  def set(self, *_): pass
  def grab(self):
    if self.mute or room.get("frozen"):
      time.sleep(3)
      return False
    by_hand = state["auto_exposure"] != 3
    time.sleep(.004 if by_hand and not room.get("busy") else room["delay"])
    return True
  def retrieve(self):
    by_hand = state["auto_exposure"] != 3
    light = 120 if not room["dark"] else min(110, 4 * state["gain"] * state["exposure_time_absolute"] / 300 * room.get("lamp", 2)) if by_hand else 120
    return True, np.full((48, 64, 3), light, np.uint8)
  def read(self): return self.grab(), self.retrieve()[1]
  def release(self):
    calls.append("release")
    if room.get("broken"): raise OSError("camera unplugged")
class Measure:
  def __init__(self, *_): pass
  def sample(self, frame, t, dim, face, hand, hands): return Sample(t=t, light=float(frame.mean()))
  def close(self): calls.append("models closed")
sys.modules["cv2"] = types.SimpleNamespace(VideoCapture=Capture, CAP_V4L2=0, CAP_PROP_FOURCC=0, CAP_PROP_FRAME_WIDTH=0, CAP_PROP_FRAME_HEIGHT=0, CAP_PROP_FPS=0, VideoWriter_fourcc=lambda *_: 0)
def put(device, values):
  for k, v in values.items():
    assert RANGE.get(k, (0, 1))[0] <= v <= RANGE.get(k, (0, 1))[1], (k, v)
    state[k] = v
    if room.get("impatient"): os.kill(os.getpid(), signal.SIGINT)
track.Measure = Measure
cameras.set_controls = put
cameras.connected = lambda: there
cameras.modes = lambda device: [("MJPG", 640, 480, 30.0)]
cameras.controls = lambda device: {k: dict(value=v, **dict(zip(("min", "max"), RANGE[k])) if k in RANGE else {}) for k, v in state.items()}

with track.Camera() as c:
  assert c.dim and state["auto_exposure"] == 1 and state["gain"] == 8, state
  assert state["exposure_time_absolute"] in (300, 333), "an exposure that fits in one picture and in the lamps' flicker"
assert state == OWN, "a normal exit restores the camera"
assert not track.saved_controls("a").exists(), "old settings are not kept to overwrite newer ones"
room["lamp"] = 20
with track.Camera() as c:
  assert not c.dim and 1 < state["gain"] < 8, "only as much gain as this room needs"
assert state == OWN
room["lamp"] = 2
c = track.Camera(); c.close = None  # killed: nothing is cleaned up
assert state["auto_exposure"] == 1
os.dup2(c.stderr, 2)
there[:] = [F("/dev/video0", "Desk Cam", "b", True, color), F("/dev/video2", "Laptop Cam", "a", False, color)]
sent = []
cameras.set_controls = lambda device, values: (sent.append(device), put(device, values))
track.restore_controls()
assert set(sent) == {"/dev/video2"} and state == OWN, "after plugging in another camera, the settings still go back to the one they came from"
cameras.set_controls = put
there[:] = [F("/dev/video0", "Laptop Cam", "a", False, color)]
c = track.Camera(); c.close = None
os.dup2(c.stderr, 2)
with track.Camera() as c:
  assert c.dim
assert state == OWN, "the next run restores what a killed one left behind"
c = track.Camera(); room["impatient"] = True
c.close(); room["impatient"] = False
assert state == OWN and calls[-2:] == ["release", "models closed"], "pressing Ctrl+C again does not stop the cleanup"
room["mute"], began, opened = 1, time.now, calls.count("open")
with track.Camera() as c: pass
assert calls.count("open") - opened == 2 and time.now - began < 6, "a camera that opens without pictures is opened again"
room["mute"] = 9
try: track.Camera()
except RuntimeError as error: assert "not sending pictures" in str(error)
else: raise AssertionError("a camera that never sends pictures is said")
room["mute"] = 0
with track.Camera() as c:
  room["frozen"], began = True, time.now
  try: next(c.samples())
  except RuntimeError: assert time.now - began < 12, "a camera that stops is noticed soon"
  else: raise AssertionError("pictures from a frozen camera")
room["frozen"] = False
assert state == OWN
before = os.fstat(2).st_ino
c = track.Camera(); room["broken"] = True
quiet = os.dup(c.stderr); os.dup2(os.open(os.devnull, os.O_WRONLY), c.stderr)
c.close(); os.dup2(quiet, 2); room["broken"] = False
assert state == OWN and calls[-1] == "models closed", "a camera that fails to close does not stop the rest"
room["busy"] = True
with track.Camera() as c:
  assert not c.dim and state == OWN, "a slow computer keeps automatic exposure"
room["busy"] = False
room["delay"] = .004
with track.Camera() as c:
  assert state == OWN and c.exposure == "automatic", "a camera that keeps up is left alone"
room.update(delay=.06, dark=True)
state["auto_exposure"] = 3
room["dark"] = "black"
Capture.retrieve = lambda self: (True, np.full((48, 64, 3), 1 if room["dark"] == "black" else 120, np.uint8))
with track.Camera() as c:
  assert state == OWN, "a closed lid is not a dim room"
room["dark"] = True
del Capture.retrieve
Capture.retrieve = lambda self: (True, np.full((48, 64, 3), 120 if state["auto_exposure"] == 3 or not room["dark"] else 18, np.uint8))
with track.Camera() as c:
  assert c.dim
  room["dark"] = False
  for s in c.samples():
    if not c.dim: break
  for i, s in zip(range(40), c.samples()): pass
  assert state["auto_exposure"] == 1, "an ordinary light only stops the brightening"
  Capture.retrieve = lambda self: (True, np.full((48, 64, 3), 120 if state["auto_exposure"] == 3 else 240, np.uint8))
  for s in c.samples():
    if state["auto_exposure"] == 3: break
assert state == OWN, "a lot of light goes back to automatic exposure"
state["exposure_dynamic_framerate"] = 1
room["delay"] = .004
with track.Camera() as c:
  assert state["exposure_dynamic_framerate"] == 0 and state["auto_exposure"] == 3, "the camera may not send fewer pictures to expose longer"
assert state.pop("exposure_dynamic_framerate") == 1 and state == OWN
Capture.retrieve = lambda self: (True, np.full((48, 64, 3), room["light"], np.uint8))
room["light"] = 18
with track.Camera() as c:
  assert c.dim and not c.by_hand, "a camera that keeps its rate in a dim room still gets its pictures brightened"
  room["light"] = 130
  for s in c.samples():
    if not c.dim: break
  room["light"] = 30
  for s in c.samples():
    if c.dim: break
assert state == OWN
# A computer too slow for the camera: old pictures are let go, so what is measured is never far behind.
room["light"], room["delay"] = 130, 0
with track.Camera() as c:
  c.measure.sample = lambda frame, t, *_: (time.sleep(.03), Sample(t=t, light=130.0))[1]
  before = c.pictures
  measured = sum(1 for _, s in zip(range(8), c.samples()))
  assert c.pictures - before >= 4 * measured, (c.pictures - before, measured)
room["delay"] = .06
# At rest only pictures in which something moved are measured, and one a second.
sys.modules["cv2"].INTER_AREA = 0
sys.modules["cv2"].resize = lambda frame, size, interpolation: frame.reshape(size[1], frame.shape[0] // size[1], size[0], -1, 3).mean(axis=(1, 3))
grain = np.random.default_rng(3)
def scene(hand=False, light=100, noise=8):
  frame = np.full((480, 640, 3), light, np.float32)
  if hand: frame[200:320, 400:480] = light * 1.9
  return np.clip(frame + grain.normal(0, noise, frame.shape), 0, 255)
for light in (100, 15):
  m = track.Movement()
  assert sum(m.since(scene(light=light), i / 10) for i in range(20)) > 10, "awake at first"
  assert sum(m.since(scene(light=light), 2 + i / 10) for i in range(50)) <= 6, "the noise of the camera is not a movement"
  assert not m.since(scene(light=light * 1.15), 7.01), "nor is a cloud before the sun"
  assert m.since(scene(True, light), 7.05) and all(m.since(scene(True, light), 7.1 + i / 10) for i in range(12)), "a hand is seen at once, and stays seen when it is held still"
with track.Camera() as c:
  c.resting = True
  first = next(c.samples()).t
  gaps = [s.t for _, s in zip(range(400), c.samples()) if s.t > first + 3][:4]
  assert gaps[1] - gaps[0] > .9, gaps
  c.resting = False
  gaps = [s.t for _, s in zip(range(4), c.samples())]
  assert gaps[1] - gaps[0] < .1, gaps

# Live: a tilt switches workspaces. The person, desktop and clock are fake.
from omakinesis import live
now = [0.0]
class Desktop:
  def __init__(self, locked=lambda: False): self.locked, self.steps, self.told = locked, [], []
  def tell(self, _, text): self.told.append(text)
  mark = lambda: True
  def shown(self): return Desktop.mark()
  def switch(self, step): self.steps.append(step)
class Sitter:
  """segments: (seconds, roll); None is an empty chair."""
  rate = 30
  def __init__(self, segments): self.segments, self.measured, self.pictures, self.dim, self.opened = segments, [], 0, False, 0
  def __call__(self, *_, **__): return self
  def __enter__(self): self.opened += 1; return self
  def __exit__(self, *_): pass
  def samples(self, skip):
    while self.segments:
      seconds, roll = self.segments.pop(0)
      for _ in range(round(seconds * self.rate)):
        now[0] += 1 / self.rate
        self.pictures += 1
        if not skip():
          self.measured.append(now[0])
          yield Sample(t=now[0], roll=roll, yaw=None if roll is None else 0, light=50)
    raise KeyboardInterrupt
def sit(segments, desktop=None, **options):
  now[0] = 100.0
  desktop, sitter, state = desktop or Desktop(), Sitter(segments), live.State()
  def sleep(seconds):
    now[0] += seconds
    if now[0] > 200: raise KeyboardInterrupt
  l = live.Live(live.DEFAULTS | options, desktop, state, camera=sitter, clock=lambda: now[0], sleep=sleep)
  global seen_phase
  try: l.run()
  except KeyboardInterrupt: pass
  seen_phase = state.now["phase"]
  return desktop.steps, sitter, l
assert sit([(4, 3), (1.2, 23), (2, 3), (1.2, -17), (1, 3)])[0] == ["+1", "-1"], "right is the next workspace"
assert sit([(4, 3), (1.2, 23), (1, 3)], reverse=True)[0] == ["-1"]
assert sit([(4, 3), (.6, 23), (1, 3)])[0] == [], "straightening up before the ring is full cancels"
assert sit([(4, 3), (.6, 23), (1, 3)])[2].cancelled == 1
assert sit([(.5, 3), (.5, 25), (.5, 3), (.5, 25), (.5, 3)])[0] == [], "nothing switches before the center is known"
assert sit([(4, 3), (1.2, 23), (1, 3)], Desktop(lambda: now[0] > 104.5))[0] == [], "a locked screen is never switched"
steps, sitter, _ = sit([(4, 3), (1.2, 23), (1, 3)], Desktop(lambda: now[0] < 105))
assert steps == ["+1"] and sitter.measured[0] > 105, "the camera stays off while the screen is locked"
_, sitter, _ = sit([(20, 3)], Desktop(lambda: now[0] > 110))
assert sitter.measured[-1] < 111.5, "locking the screen turns the camera off"
assert sit([(4, 3), (.75, 23), (1, 3)])[0] == [] and sit([(4, 3), (.75, 23), (1, 3)], hold=.5)[0] == ["+1"], "the hold in the settings counts"
steps, sitter, _ = sit([(30, None), (3, 3)])
assert sum(120 < t < 125 for t in sitter.measured) <= 16, "an empty chair costs little"
Sitter.rate = 10
assert sit([(290, 3)])[1].opened == 1 and sit([(330, 3), (5, 3)])[1].opened == 2, "a camera that became slow is opened again, not too often"
Sitter.rate = 30
sit([(8, None)], Desktop())
assert seen_phase == "away", "an empty chair is shown as such"
assert len(sit([(3, 3), (30, 3)])[1].measured) < 340, "a still head is measured 10 times a second"
assert json.loads(live.State().path.read_text())["phase"] == "watching"

# Without its mark in the bar the camera goes off, also while it is waited for or the screen is locked.
for desktop in (Desktop(), Desktop(lambda: now[0] > 102)):
  Desktop.mark = lambda: now[0] < 106
  try: sit([(60, 3)], desktop); raise AssertionError("it watches on")
  except live.Unseen: assert now[0] < 107.5
Desktop.mark = lambda: True
home, asked = track.Path(tempfile.mkdtemp()), []
os.environ["XDG_CONFIG_HOME"] = str(home); (home / "omarchy").mkdir()
real, answer = live.subprocess, "[]"
live.subprocess = P(run=lambda *_, **__: asked.append(1) or P(stdout=answer, returncode=0), TimeoutExpired=real.TimeoutExpired)
h = live.Hyprland()
def changed(text):
  global answer
  answer = text
  (home / "omarchy/shell.json").write_text("{}"); os.utime(home / "omarchy/shell.json", ns=(len(asked) + 1,) * 2)
  return h.shown()
assert not changed("") and not changed("[]"), "no mark without a reply"
assert changed("yes") and h.shown() and h.shown() and len(asked) == 5, "each check requires a fresh reply"
assert not changed("no") and not changed('[{"id": "yamz8.omakinesis", "enabled": true}]'), "only a visible mark counts"
live.subprocess = real
net = track.Path(tempfile.mkdtemp())
(net / "route").write_text("Iface Destination\n"); (net / "ipv6_route").write_text("0 80 0 lo\n")
assert not track.on_a_network(net)
(net / "ipv6_route").write_text("0 80 0 lo\n0 40 0 wlan0\n")
assert track.on_a_network(net), "the tracking is not loaded where it could report"

# A camera that is unplugged hands over to another one, or is waited for.
desk, own = F("/dev/video4", "Desk Cam", "b", True, color), F("/dev/video0", "Laptop Cam", "a", False, color)
def moving(plan, until=60, broken=(), **options):
  """plan: what is connected from which second on. Returns which cameras were used, what was said and how it ended."""
  now[0], used, desktop, state = 0.0, [], Desktop(), live.State()
  there = lambda: [c for at, c in plan if at <= now[0]][-1]
  class Lens(Sitter):
    def __init__(self, wanted, **_):
      super().__init__([])
      chosen = cameras.choose(there(), wanted)
      if chosen.name in broken and now[0] > 5: raise RuntimeError("Could not open it.")
      self.key, self.name = chosen.key, chosen.name
      used.append(self.name)
    def samples(self, skip):
      while now[0] < until:
        if self.key not in [c.key for c in there()]: raise RuntimeError("The camera stopped sending pictures.")
        now[0] += 1 / 30
        self.pictures += 1
        if not skip(): yield Sample(t=now[0], roll=3, yaw=0, light=50)
      raise KeyboardInterrupt
  def sleep(seconds):
    now[0] += seconds
    if now[0] > until: raise KeyboardInterrupt
  before, cameras.connected = cameras.connected, there
  end = ""
  try: live.Live(live.DEFAULTS | options, desktop, state, camera=Lens, clock=lambda: now[0], sleep=sleep, plugged=lambda: [c.device for c in there()]).run()
  except KeyboardInterrupt: end = state.now["phase"]
  except RuntimeError as error: end = str(error)
  finally: cameras.connected = before
  return used, desktop.told, end
both = [own, desk]
assert moving([(0, both), (10, [own]), (30, both)]) == (["Desk Cam", "Laptop Cam", "Desk Cam"], ["Now watching with Laptop Cam.", "Now watching with Desk Cam."], "watching"), "the built-in one takes over until the other is back"
used, told, end = moving([(0, [desk]), (10, []), (40, [desk])])
assert used == ["Desk Cam"] * 2 and len(told) == 2 and "gone" in told[0] and end == "watching", (used, told, end)
assert moving([(0, [desk]), (10, [])])[2] == "lost" and "gone" in moving([(0, [desk]), (10, [])])[1][0]
assert moving([(0, both), (10, [own]), (30, both)], camera="desk")[0] == ["Desk Cam"] * 2, "a camera chosen by name is waited for, and no other one is used"
assert moving([(0, both), (20, both + [F("/dev/video9", "Phone", "z", None, color)])])[0] == ["Desk Cam"], "one that would not be chosen changes nothing"
assert moving([(0, [])]) == ([], [], "No camera found."), "without any camera it does not start"
assert moving([(0, both), (10, [own])], broken=["Laptop Cam"])[2] == "Could not open it.", "one that is there and never opens is not tried forever"

# Grab: an open palm, a closed hand, a move, an open hand.
from omakinesis.decide import Grab
OPEN, FIST = dict(palm=True, pose="Open_Palm", reach=1.75), dict(pose="Closed_Fist", reach=.8)
HALF = dict(reach=1.2)
def gesture(*rows, d=None):
  """rows: (seconds, shape or None, x or (from, to)[, y])"""
  d, t, out = d or Grab(), 0.0, []
  for seconds, shape, x, *y in rows:
    n = round(seconds * 30)
    for i in range(n):
      at = x[0] + (x[1] - x[0]) * i / n if isinstance(x, tuple) else x
      e = d.feed(Sample(t=t) if shape is None else Sample(t=t, hand_x=at, hand_y=y[0] if y else .4, **shape))
      out += [e] if e else []
      t += 1 / 30
  return out, d
assert gesture((.6, OPEN, .5), (.5, FIST, .5), (.3, OPEN, .5))[0] == ["grab", "drop"]
_, d = gesture((.6, OPEN, .5), (.3, FIST, .5), (.3, FIST, (.5, .7)), (.4, FIST, .7))
assert abs(d.move[0] - 2) < .1 and abs(d.move[1]) < .1, "the window goes as far as the hand"
assert gesture((1, FIST, .5), (.5, OPEN, (.3, .7)), (1, FIST, .7))[0] == [], "a fist without a palm held still before it is nothing"
assert gesture((.2, OPEN, .5), (1, FIST, .5))[0] == [], "a palm shown for a moment does not arm it"
assert gesture((.6, OPEN, .5), (1, HALF, .5), (1, FIST, .5))[0] == [], "the palm has to close soon"
assert gesture((.6, OPEN, .5), (.05, FIST, .5), (.5, OPEN, .5))[0] == [], "a fist misread for a moment is not a grab"
assert gesture((.6, OPEN, .5), (.5, FIST, .5), (.05, OPEN, .5), (.5, FIST, .5))[0] == ["grab"], "an open hand misread for a moment does not drop"
assert gesture((.6, OPEN, .5), (.5, FIST, .5), (.5, None, 0), (.5, FIST, .5))[0] == ["grab"], "losing the hand for a moment does not drop"
assert gesture((.6, OPEN, .5), (.5, FIST, .5), (1.2, None, 0))[0] == ["grab", "drop"], "a hand that went away drops"
events, d = gesture((.6, OPEN, .3), (.4, FIST, .3), (.3, FIST, .9))
assert events == ["grab"] and abs(d.move[0]) < .1, "another hand does not pull the window"
assert gesture((.6, OPEN, .3), (.4, FIST, .3), (1.2, FIST, .9))[0] == ["grab", "drop"], "and the window is let go"
_, d = gesture((.6, OPEN, .5), (.4, FIST, .5), (.3, HALF | dict(reach=1.3), .56))
assert abs(d.move[0]) < .1, "an opening hand does not nudge the window"
near = lambda x, size: gesture((.6, OPEN | dict(hand_size=size), x), (.3, FIST | dict(hand_size=size * .8), x), (.3, FIST | dict(hand_size=size * .8), (x, x + size * 2)), (.3, FIST | dict(hand_size=size * .6), x + size * 2))[1].move[0]
assert abs(near(.5, .06) - 2) < .1 and abs(near(.3, .11) - 2) < .1, "the same arm movement counts the same near the camera and far from it"
from omakinesis.carry import Carry
_, d = gesture((.6, OPEN | dict(hand_size=.25), .6), (.4, FIST | dict(hand_size=.25), .6), (.6, FIST | dict(hand_size=.25), (.6, .87)), (.3, FIST | dict(hand_size=.25), .87))
assert d.move[0] / Carry.SPAN > .5, "very near, a window gets half a screen further before the hand is out of the picture"
rng = random.Random(4); d = Grab(); gesture((.6, OPEN, .5), (.2, FIST, .5), d=d); shaky = []
for i in range(90):
  d.feed(Sample(t=.8 + i / 30, hand_x=.5 + rng.gauss(0, .003), hand_y=.4, **FIST)); shaky.append(d.move[0])
assert max(abs(a - b) for a, b in zip(shaky[10:], shaky[11:])) < .03, "a hand held still gives a still window"

# Throwing: letting go while the hand still flies sideways.
lets_go = lambda *rows: gesture((.6, OPEN, .5), (.4, FIST, .5), *rows)[0][1:]
assert lets_go((.25, FIST, (.5, .8)), (.4, OPEN, .8)) == ["throw-right"] and lets_go((.25, FIST, (.5, .2)), (.4, OPEN, .2)) == ["throw-left"]
assert lets_go((.25, FIST, (.5, .8)), (.4, None, 0)) == ["throw-right"], "a thrown hand often leaves the picture"
assert lets_go((.25, FIST, (.5, .8)), (.2, FIST, .8), (.4, OPEN, .8)) == ["throw-right"], "people stop their hand before they open it"
assert lets_go((.25, FIST, (.5, .8)), (.7, FIST, .8), (.4, OPEN, .8)) == ["drop"], "fast, but at rest before letting go"
def edged(*rows):
  d = Grab(); gesture((.6, OPEN, .5), (.6, FIST, .5), d=d); d.over = "left"
  return [e for i in range(20) if (e := d.feed(Sample(t=1.2 + i / 30, **rows[0])))]
assert edged(OPEN | dict(hand_x=.5, hand_y=.4)) == ["throw-left"] and edged({}) == ["throw-left"], "over the edge it goes without a flick, also when the hand is lost there"
assert lets_go((.8, FIST, (.5, .8)), (.4, OPEN, .8)) == ["drop"], "carrying at an ordinary speed"
assert lets_go((.25, FIST, (.5, .8)), (.15, None, 0), (.6, FIST, .8)) == [], "a fast hand lost for a moment is still holding"
CLOSE = dict(hand_size=.2)  # as in the first real throws: near the camera, and out of the picture before the hand opens
def flick(a, b, *rows): return gesture((.6, OPEN | CLOSE, a), (.4, FIST | CLOSE, a), (.25, FIST | CLOSE, (a, b)), *rows)[0][1:]
assert flick(.71, .86, (.5, None, 0)) == ["throw-right"] and flick(.29, .14, (.5, None, 0)) == ["throw-left"], "a hand that leaves the picture sideways throws"
assert flick(.4, .55, (.5, None, 0), (.3, FIST | CLOSE, .6)) == [] and flick(.4, .55, (1.2, None, 0)) == ["drop"], "a hand lost in the middle of it does not"
assert flick(.86, .71, (1.2, None, 0)) == ["drop"], "nor one on its way back in"
assert flick(.4, .64, (.4, OPEN | CLOSE, .64)) == ["throw-right"], "a real flick is about five hand sizes a second"
assert flick(.4, .52, (.4, OPEN | CLOSE, .52)) == ["drop"], "and near the camera a carried window is slower than that"
def fall():
  d = Grab(); gesture((.6, OPEN, .5), (.4, FIST, .5), d=d)
  return [e for i in range(20) if (e := d.feed(Sample(t=1 + i / 30, hand_x=.5 + .03 * min(i, 7), hand_y=.4 + .06 * min(i, 7), **(FIST if i < 7 else OPEN))))]
assert fall() == ["drop"], "taking the hand down is not a throw"
assert lets_go((.4, FIST, .5), (.3, OPEN, (.5, .2))) == ["drop"], "nor what the hand does after it opened"

# Carrying, with a pretend Hyprland that tiles what is put down.

# Both hands: open, closed around the sides of the window, apart or together, open again.
from omakinesis.decide import Stretch
def pair(*rows, size=.18, d=None):
  """rows: (seconds, shape of both, hand sizes between them or (from, to)[, shape of the second])"""
  d, t, out, pulls = d or Stretch(), 0.0, [], []
  for seconds, shape, gap, *second in rows:
    n = round(seconds * 25)
    for i in range(n):
      g = gap[0] + (gap[1] - gap[0]) * i / n if isinstance(gap, tuple) else gap
      o = second[0] if second else shape
      other = None if o is None else (.5 + g * size / 2, .35, size, o.get("palm", False), o["reach"])
      e = d.feed(Sample(t=t, hand_x=.5 - g * size / 2, hand_y=.35, hand_size=size, other=other, **shape))
      if e: out.append(e)
      if d.holding: pulls.append(d.pull)
      t += 1 / 25
  return out, pulls
hold = [(.7, OPEN, 2), (.3, FIST, 2)]
out, pulls = pair(*hold, (.5, FIST, (2, 3.6)), (.3, FIST, 3.6), (.3, OPEN, 3.6))
assert out == ["hold", "release"] and pulls[-1] > 1 and abs(pulls[3]) < .05, (out, pulls)
out, pulls = pair(*hold, (.5, FIST, (2, .8)), (.3, FIST, .8), (.3, OPEN, 1))
assert out == ["hold", "release"] and pulls[-1] < -.7
assert pair((.7, OPEN, 2), (1, OPEN, (2, 3.6)))[0] == [], "open hands hold nothing"
assert pair((.3, OPEN, 2), (1, FIST, 2))[0] == [] and pair((2, FIST, 2))[0] == [], "both palms have to be shown first"
assert pair((.7, OPEN, 2), (.6, FIST, 2, OPEN))[0] == ["one"], "one closed hand is a grab"
assert pair((.7, OPEN, 2, dict(reach=1.7)), (.3, FIST, 2))[0] == ["hold"], "a palm that is only recognized by its fingers"
assert pair(*hold, (.4, FIST, 2, None), (.3, FIST, 2))[0] == ["hold"], "losing a hand for a moment does not let go"
assert pair(*hold, (1.2, FIST, 2, None))[0] == ["hold", "release"]
near = [(.7, OPEN, 2.2), (.3, FIST, 2.2), (.3, FIST, (2.2, 3)), (.4, FIST, 3, None)]
assert pair(*near, size=.27)[1][-1] == 1 and pair(*near, size=.15)[1][-1] < .9, "a hand pulled out of the picture is all the way, one lost inside it is not"
assert min(pair(*hold, (.1, FIST, .1), (.3, FIST, 2))[1]) > -.1, "one hand found twice is not two hands together"

from omakinesis.carry import Carry
class Hypr:
  def locked(self): return False
  def __init__(self, **window):
    self.window = dict(address="0xa", at=[600, 30], size=[600, 640], floating=False, fullscreen=0, pinned=False, grouped=[], workspace=dict(id=1), monitor=0) | window
    self.other = dict(self.window, address="0xb", at=[0, 30], size=[1200, 640], floating=False)
    self.hidden = dict(self.window, address="0xc", workspace=dict(name="special:agent"))  # as Hyprland 0.57 lists it: no number
    self.said, self.here, self.layout = [], 1, "dwindle"
  def ask(self, command):
    if command.startswith("j/getoption"):
      return json.dumps(dict(int=2) if "border" in command else dict(css="10 10 10 10" if "gaps_out" in command else "5 5 5 5"))
    if command.startswith("j/"):
      return json.dumps({"j/activewindow": self.window, "j/activeworkspace": dict(id=self.here, tiledLayout=self.layout), "j/clients": [self.hidden, self.window, self.other],
        "j/monitors": [dict(id=0, x=0, y=0, width=1920, height=1080, scale=1.6, transform=0, reserved=[0, 26, 0, 0])]}[command])
    self.said.append(command.removeprefix("dispatch hl.dsp."))
    if 'focus({ window = "address:0xb"' in command:
      self.window, self.other = self.other, self.window
    if 'workspace = "r' in command:
      self.here = max(1, self.here + (1 if "r+1" in command else -1))
      self.window["workspace"] = dict(id=self.here)
    return "ok"
def carry(right, down, **window):
  h = Hypr(**window); c = Carry(h)
  if c.lift():
    c.move(right, down)
    c.drop()
  assert not c.path.exists()
  return h.said
said = carry(-3, 0)
assert 'layout("preselect l")' in said and said[-1] == 'window.float({ window = "address:0xa", action = "off" })', said
assert 'layout("preselect r")' in carry(.5, 0) and 'layout("preselect u")' in carry(-1, -2) and 'layout("preselect d")' in carry(-1, 2)
assert not any("layout" in x or '"off"' in x for x in carry(-3, 0, floating=True)), "a floating window stays floating"
for skipped in (dict(fullscreen=2), dict(pinned=True), dict(grouped=["0xa", "0xc"]), dict(workspace=dict(id=-98)), dict(workspace=dict(name="special:agent"))):
  assert carry(1, 0, **skipped) == [], skipped
h = Hypr(); c = Carry(h); c.lift(); c.move(1, 0); h.here = 2; c.drop()
assert not any("cursor" in x or "layout" in x for x in h.said) and '"off"' in h.said[-1], "on another workspace it only goes back"
h = Hypr(); c = Carry(h); c.lift(); c.move(1, 0); real = c.ask
def failed_landing(command):
  if command == "j/clients" and any("cursor.move" in cmd for cmd in h.said):
    return "{"
  return real(command)
c.ask = failed_landing
c.drop()
assert '"off"' in h.said[-1] and not c.path.exists(), "a window still goes back when its place can't be worked out"
h = Hypr(); c = Carry(h); c.lift(); assert c.move(.2, -.2) and c.place() == [600, 30, 600, 640]; c.drop()
assert h.said == [] and c.held is None, "closing and opening the hand on a window moves nothing"
# What the border is drawn around: the window that would be taken, then the place where it would land.
h = Hypr(at=[2520, 30]); assert Carry(h).target() == [2520, 30, 600, 640]
assert Carry(Hypr(fullscreen=2)).target() is None
def place(right, down, **window):
  h = Hypr(**window); h.layout = layout; c = Carry(h); c.lift(); c.move(right, down); at = c.place(); c.drop()
  return at
layout = "dwindle"
assert place(-3, 0) == [0, 30, 593, 640] and place(.5, 0) == [607, 30, 593, 640]
assert place(-1, -2) == [0, 30, 1200, 313] and place(-1, 2) == [0, 357, 1200, 313]
assert place(-3, 0, floating=True) is None, "a floating window lands where it is"
layout = "scrolling"
assert place(-3, 0) is None, "no promise where another layout decides"

# Both hands: the window is stretched between its neighbours, and all the way is full screen.
class Tiles(Hypr):
  """One divider at each side: a step moves it, so a window on its far side gets smaller."""
  side, most, total = -1, 1180, 1200  # the largest that the divider allows, and what both sides of it have together
  def ask(self, command):
    self.other = dict(self.other, size=[self.total - self.window["size"][0], 640])
    if "window.resize" in command and "relative" in command:
      x, y = (int(command.split(f"{k} = ")[1].split(",")[0]) for k in "xy")
      self.window["size"] = [min(self.most, max(100, self.window["size"][0] + self.side * x)), self.window["size"][1]]  # nothing above or below it
    if "window.fullscreen" in command: self.window["fullscreen"] = 2 if '"set"' in command else 0
    return super().ask(command)
def stretch(*parts, side=-1, most=1180, total=1200, **window):
  h = Tiles(**window); h.side, h.most, h.total = side, most, total; c = Carry(h); sizes = []
  assert c.hold()
  for part in parts:
    assert c.pull(part); sizes.append("full" if h.window["fullscreen"] else h.window["size"][0])
  return sizes, c.leave(), h
for side in (-1, 1):
  assert stretch(0, .5, -.5, 0, side=side)[:2] == ([600, 780, 420, 600], "the same"), "it follows the hands, on either side of the line"
  assert stretch(.5, side=side)[1] == "bigger" and stretch(-.5, side=side)[1] == "smaller"
  assert stretch(.5, .6, .7, .1, side=side, total=900)[0] == [756, 756, 756, 636], "a neighbour keeps enough to be used"
  assert stretch(-.5, side=side, most=700, size=[700, 640])[0] == [490], "a window that can't get larger can still get smaller"
sizes, became, h = stretch(.5, 1, .9, .6, 1)
assert sizes == [780, "full", "full", 816, "full"] and became == "full screen" and h.window["size"][0] == 600, "it comes back to the size it had"
assert stretch(0, -.3, -.5, -.3, fullscreen=2)[:2] == (["full", "full", 600, 600], "back from full screen")
assert '"maximized", action = "unset"' in stretch(-1, fullscreen=1)[2].said[-1]
h = Hypr(floating=True, at=[300, 200], size=[400, 300]); c = Carry(h); c.hold(); c.pull(.5)
assert h.said == ['window.resize({ window = "address:0xa", x = 680, y = 410 })', 'window.move({ window = "address:0xa", x = 160, y = 145 })'], "a floating window grows from its middle"
h.window = dict(h.window, address="0xz"); assert not c.pull(.6), "the window was closed"
h.window = {}; assert not Carry(h).hold() and Carry(h).around() is None, "no window, nothing to do"
assert Carry(Hypr()).around() == [600, 30, 600, 640] and Carry(Hypr(fullscreen=2)).around() == [6, 6, 1188, 663]

# Open hands point at another window, from the middle of the active one and as far as they would carry it.
def point(*moves, windows=(), **window):
  h = Hypr(**window); h.other.update(at=[0, 30], size=[590, 640]); c = Carry(h); boxes = []
  for m in moves: c.point(*m); boxes.append(c.target()[0])
  return boxes, c, h
assert point((0, 0), (-.8, 0), (-.2, 0), (-.2, 0), (.2, 0), (.8, 0))[0] == [600, 600, 600, 0, 0, 600], "well into the next one before it changes, and back"
boxes, c, h = point((-1.5, 0)); h.said.clear(); c.lift()
assert c.held["address"] == "0xb" and h.said[0] == 'focus({ window = "address:0xb" })' and c.chosen is None, h.said
boxes, c, h = point((-1.5, 0)); h.said.clear(); c.hold()
assert c.sides["address"] == "0xb" and h.said == ['focus({ window = "address:0xb" })'], "both hands take it too"
assert point((-9, 0), (.8, 0), (1.2, 0))[0] == [0, 0, 600], "a hand that went past the edge comes back at once"
assert point((-1, 0), floating=True, at=[100, 100], size=[900, 400])[0] == [100], "a window on top is not looked through"
assert point((-1.5, 0), (-2, 0), (9, 0))[0] == [0, 0, 600], "the edge of the screen counts for the window next to it"
h = Hypr(fullscreen=2); c = Carry(h); c.point(-1.5, 0); assert c.chosen is None, "a full screen window has nothing next to it"
boxes, c, h = point((-1.5, 0)); h.other["workspace"] = dict(id=2); assert c.target()[0] == 600, "it left meanwhile"

# Pushed over the edge of the screen, it goes to the workspace there.
def push(right, here=2):
  h = Hypr(workspace=dict(id=here)); h.here = here
  c = Carry(h); c.lift(); c.move(right, 0)
  result = c.over(), c.edge("right"), c.edge("left")
  c.drop()
  return result
assert [push(x)[0] for x in (.8, 1.2, -2.5, -3)] == ["", "right", "", "left"] and push(-3, 1)[0] == "", "nothing is before the first workspace"
assert push(0)[1:] == ([1128, 26, 72, 649], [0, 26, 72, 649])

# A throw goes to the next workspace, and the window comes in from the side where it left the last one.
def throw(side, here=1, **window):
  h = Hypr(**window); h.here = h.window["workspace"]["id"] = here; h.other["workspace"] = h.window["workspace"]
  c = Carry(h, sleep=lambda s: None); c.lift(); h.said.clear(); c.throw(side)
  assert not c.path.exists() and c.held is None
  assert not any("no_anim" in x for x in h.said), "throws never override the compositor's animations"
  return h, h.said
h, said = throw("right")
assert h.here == 2 and any("cursor.move({ x = 0," in x for x in said) and said[-1].endswith('action = "off" })'), said
h, said = throw("left", 3)
assert h.here == 2 and any("cursor.move({ x = 1199," in x for x in said), "1200 is already the next screen"
h, said = throw("left")
assert h.here == 1 and not said, "nothing is before the first workspace"
h, said = throw("right", floating=True, at=[300, 200], size=[400, 300])
assert h.here == 2 and said[-1] == 'window.move({ window = "address:0xa", x = 300, y = 200 })', "a floating window has the same place there"

h = Hypr()
c = Carry(h); c.lift(); c.move(1, 0); h.said.clear(); Carry(h).drop()
assert '"off"' in h.said[-1], "a killed run's window is put down by the next"

# Grab in the live loop, next to the tilt.
class Hand(Sitter):
  """segments: (seconds, roll, shape or None, x)"""
  face = hand = True
  hands, looked, pairs = 1, [], []
  def samples(self, skip):
    while self.segments:
      seconds, roll, shape, x = self.segments.pop(0)
      n = round(seconds * 30)
      for i in range(n):
        now[0] += 1 / 30
        self.pictures += 1
        at = x[0] + (x[1] - x[0]) * i / n if isinstance(x, tuple) else x
        if not skip():
          self.looked.append((self.face, self.hand))
          self.pairs.append(self.hands)
          if shape and "gap" in shape:
            shape, gap = {k: v for k, v in shape.items() if k != "gap"}, shape["gap"]
            far = gap[0] + (gap[1] - gap[0]) * i / n if isinstance(gap, tuple) else gap
            seen = dict(shape, other=(at + far * .1, .4, .1, shape.get("palm", False), shape["reach"]) if self.hands == 2 else None)
            yield Sample(t=now[0], light=50, **(dict(hand_x=at, hand_y=.4, **seen) if self.hand else {}))
            shape = shape | dict(gap=gap)
            continue
          yield Sample(t=now[0], roll=roll if self.face else None, yaw=0, light=50, **({} if shape is None or not self.hand else dict(hand_x=at, hand_y=.4, **shape)))
    raise KeyboardInterrupt
class Arms:
  def __init__(self, *_): self.held, self.sides, self.did = None, None, []
  def cancel(self):
    if self.held: self.drop()
    if self.sides: self.leave()
  def lift(self): self.held = True; self.did.append("lift"); return True
  def move(self, *by):
    self.last = by
    if now[0] - l0[0].seen > 5: seen_away.append(now[0])
    return True
  def drop(self): self.held = None; self.did.append("drop")
  def throw(self, side): self.held = None; self.did.append(side); boxes.append(live.State.last["box"])
  def target(self): return [1, 1, 1, 1]
  pointed, chosen, across = 0, None, ""
  def point(self, right, down): self.pointed += right; self.last_pointed = self.pointed
  def forget(self): self.pointed = 0
  def over(self): return self.across
  def leads(self, side): return side
  def edge(self, side): return [side] * 4
  def place(self): return [2, 2, 2, 2]
  def around(self): return [3, 3, 3, 3]
  def hold(self): self.sides = True; self.did.append("hold"); return True
  def pull(self, part): self.last = part; return True
  def leave(self): self.sides = None; self.did.append("leave"); return "bigger"
seen_away, l0 = [], [None]
def reach(segments, desktop=None, **options):
  now[0] = 100.0
  desktop = desktop or Desktop()
  def sleep(seconds):
    now[0] += seconds
    if now[0] > 200: raise KeyboardInterrupt
  l = live.Live(live.DEFAULTS | dict(grab=True, throw=True, stretch=True, fullscreen=True) | options, desktop, live.State(), camera=Hand(segments), clock=lambda: now[0], sleep=sleep, carry=Arms)
  l0[0] = l
  try: l.run()
  except KeyboardInterrupt: pass
  return l, desktop.steps
grabbing = lambda roll=3: [(4, 3, None, 0), (1, 3, OPEN, .5), (.5, roll, FIST, .5), (.6, roll, FIST, (.5, .7)), (.7, roll, FIST, .7), (.5, 3, OPEN, .7), (1, 3, None, 0)]
l, steps = reach(grabbing())
assert l.carry.did == ["lift", "drop"] and abs(l.carry.last[0] - 2) < .2 and steps == [], (l.carry.did, steps)
assert (True, False) in Hand.looked and (False, True) in Hand.looked, "each model rests when it is not needed"
l, _ = reach([(4, 3, None, 0), (1, 3, OPEN, .5), (12, 3, FIST, .5), (.5, 3, OPEN, .5)])
assert l.carry.did == ["lift", "drop"] and seen_away == [], "carrying for long does not look like an empty chair"
shown, real = [], live.State.show
def show(self, **changes):
  real(self, **changes); live.State.last = self.now
  if (now := (self.now.get("hand"), self.now.get("box"))) != (shown or [None])[-1]: shown.append(now)
live.State.show, boxes = show, []
l, _ = reach(grabbing())
assert [x for x in shown if x[0]] == [("palm", [1] * 4), ("ready", [1] * 4), ("holding", [2] * 4)] and shown[-1] == ("", None), shown
l, _ = reach([(4, 3, None, 0), (1, 3, OPEN, .5), (.5, 3, FIST, .5), (.25, 3, FIST, (.5, .8)), (.5, 3, OPEN, .8), (1, 3, None, 0)])
assert l.carry.did == ["lift", "right"] and l.throws == 1 and boxes == [None], "the landing place is gone while the window flies"
shown.clear()
l, _ = reach([(4, 3, None, 0), (1, 3, OPEN, .5), (1, 3, OPEN, (.5, .7)), (.3, 3, HALF, (.7, .6)), (1, 3, FIST, (.6, .5))])
assert abs(l.carry.last_pointed - 1.7) < .2, f"an open hand points, and a closed one doesn't: {l.carry.last_pointed}"
Arms.across = "left"
l, _ = reach(grabbing())
assert l.carry.did == ["lift", "left"] and ("holding", ["left"] * 4) in shown, "pushed over the edge, and the bar says so before it lets go"
Arms.across = ""
shown.clear()
two = lambda *rows: [(4, 3, None, 0), *((seconds, 3, None if shape is None else shape | dict(gap=gap), .3) for seconds, shape, gap in rows), (1, 3, None, 0)]
l, _ = reach(two((1.2, OPEN, 2), (.4, FIST, 2), (.4, FIST, (2, 4)), (.3, FIST, 4), (.3, OPEN, 4)))
assert l.carry.did == ["hold", "leave"] and l.carry.last > .7 and l.stretched == 1, (l.carry.did, l.carry.last)
hands = [x for x in shown if x[0]]
assert ("ready", [3] * 4) in hands and ("spread", [3] * 4) in hands and hands.index(("ready", [3] * 4)) < hands.index(("spread", [3] * 4)) and shown[-1] == ("", None), hands
Hand.pairs.clear(); reach(grabbing())
assert 1 <= Hand.pairs.count(2) <= 14, f"one hand stays quick to follow: {Hand.pairs.count(2)}"
Hand.pairs.clear(); reach([(4, 3, None, 0), (1, 3, OPEN, .5), (4, 3, FIST, .5)])
assert 2 not in Hand.pairs[-100:], "nothing is looked for next to a hand that carries"
l, _ = reach(two((1.2, OPEN, 2), (.5, FIST, 2)), Desktop(lambda: 105 < now[0] < 105.9))
assert "hold" not in l.carry.did, "a locked screen keeps its windows"
l, _ = reach(two((1.2, OPEN, 2), (4, FIST, 2)), Desktop(lambda: now[0] > 107))
assert l.carry.did == ["hold", "leave"], "locking the screen lets go"
live.State.show = real
l, steps = reach(grabbing(25))
assert l.carry.did == ["lift", "drop"] and steps == [], "leaning while carrying is not a tilt"
assert reach([(4, 3, None, 0), (1.2, 23, None, 0), (1, 3, None, 0)])[1] == ["+1"], "the tilt still works next to it"
assert reach([(4, 3, None, 0), (1.2, 23, None, 0), (1, 3, None, 0)], tilt=False)[1] == [], "and can be switched off"
l, _ = reach(grabbing(), tilt=False)
assert l.carry.did == ["lift", "drop"]
Hand.looked.clear(); reach([(20, 3, None, 0)], tilt=False)
assert sum(face for face, _ in Hand.looked) <= 22 and all(hand for _, hand in Hand.looked) and len(Hand.looked) <= 130, "without the tilt a face only has to be seen now and then"
l, _ = reach([(4, 3, None, 0), (1, 3, OPEN, .5), (20, 3, FIST, .5)], Desktop(lambda: now[0] > 107))
assert l.carry.did == ["lift", "drop"], "locking the screen lets go"
l, _ = reach([(4, 3, None, 0), (1, 3, OPEN, .5), (1, 3, FIST, .5)])
assert l.carry.did == ["lift", "drop"] and l.state.now["hand"] == "", "switching it off lets go"
l, _ = reach(grabbing(), grab=False)
assert l.carry is None, "off unless asked for"

state.update(auto_exposure=1, gain=8)
track.saved_controls("a").write_text(json.dumps(OWN))
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp()
live.clean()
assert state == OWN and json.loads(live.State().path.read_text())["phase"] == "off", "a killed run still ends with the camera as it was and the bar off"

# The guided practice says what to do next, and why something did not work.
from omakinesis import learn
class Room(Desktop):
  def __init__(self):
    super().__init__()
    self.went, self.at, self.here = [], [0, 0], 2
  def ask(self, command):
    if "focus" in command:
      self.went.append(command.split('"')[1])
      self.here = int(self.went[-1])
      return "ok"
    windows = []
    if self.practice.round:
      first = (Pupil.titles or [3])[0]
      windows = [dict(address=f"0x{a}", at=self.at, size=[2, 2], pid=67, workspace=dict(id=7),
                     title=f"{self.practice.prefix}67 {i}") for a, i in zip("abc", [first] + [j for j in (1,2,3) if j != first])]
    return json.dumps({"j/activewindow": windows[0] if windows and self.here == 7 else {}, "j/activeworkspace": dict(id=self.here),
                       "j/workspaces": [dict(id=2), dict(id=5), dict(id=-98)], "j/clients": windows}[command])
class Pupil(Arms):
  to, titles = [0, 0], []
  def lift(self): super().lift(); self.held = dict(address="0xa", start=[1, 1]); return True
  def drop(self): super().drop(); room.at = self.to
  def cancel(self): self.held = self.sides = None
  def hold(self): super().hold(); self.sides = dict(full=False); return True
every, learn.RUNS, said = learn.LESSONS, track.Path(tempfile.mkdtemp()), []
def practise(lesson, segments, save=False, **options):
  global room, page
  room, now[0] = Room(), 100.0
  learn.LESSONS = tuple(x for x in every if x["id"] in lesson.split())
  p = learn.Practice(live.DEFAULTS | options, room, live.State(), save=save, camera=Hand(segments), clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s), carry=Pupil)
  room.practice = p
  said.clear(); real = p.write
  def write(**page):
    if page.get("text") and page["text"] not in said[-1:]: said.append(page["text"])
    real(**page)
  p.write = write
  try: p.run()
  except KeyboardInterrupt: pass
  page = json.loads((track.runtime_folder() / "learn.json").read_text())
  return p, p.results[p.lesson["id"]] if p.lesson else None
hold = lambda *to: [(1, 3, None, 0), (1, 3, OPEN, .5), (.4, 3, FIST, .5), *to]
put = [(.5, 3, FIST, (.5, .6)), (.5, 3, OPEN, .6)]
p, r = practise("carry", hold(*put), grab=False)
assert r["done"] == 0 and [*r["misses"]] == ["It is back where it was. Move it over another window"], (r, said)
Pupil.to = [40, 0]
p, r = practise("carry", hold(*put) + hold(*put))
assert r["done"] == 2 and not r["misses"], r
assert said[1:6] == ["Hold up one open hand", "Keep it still until the border closes", "Now close your hand", "Move it over another window, then open your hand", "Got it"], said
assert room.went == ["7", "2"] and page["on"] is False, "among no windows of theirs, and back again"
p, r = practise("throw", hold(*put))
assert r["done"] == 0 and "until you see the arrow" in [*r["misses"]][0] and "Push it past the right edge" in said, r
Pupil.titles = [1]
p, r = practise("pick", hold(*put) + hold(*put))
assert r["done"] == 1 and [*r["misses"]] == ["That was window 1. Move your open hand until the border is around window 3"], (r, said)
assert said[3] == "Now close your hand" and "Move your hand toward window 3" in said, said
p, r = practise("stretch", hold() + [(1, 3, None, 0)] + two((1.2, OPEN, 2), (.4, FIST, 2), (.4, FIST, (2, 4)), (.3, OPEN, 4)) * 2)
assert r["done"] == 1 and [*r["misses"]][0] == "That was one hand. Close both at the same time" and [*r["misses"]][-1] == "That made it bigger. Push your hands together", (r, said)
p, r = practise("tilt", [(4, 3, None, 0), (1.2, 23, None, 0), (3, 3, None, 0), (1.2, 23, None, 0)], tilt=False)
assert r["done"] == 1 and r["misses"], (r, said)
assert "9" not in room.went, "further tilts cannot leave the practice workspaces"
p, r = practise("hello type", [(3, 3, OPEN, .5), (25, 3, None, 0)])
assert p.state.now["phase"] == "results" and not (track.runtime_folder() / "hands.json").exists(), "results release the camera and clear measurements"
assert p.lesson is None and [x["done"] for x in p.results.values()] == [1, 1] and not list(learn.RUNS.iterdir()), "and nothing is written down"
practise("hello", [(3, 3, OPEN, .5), (1, 3, None, 0)], save=True)
assert '"reach"' in next(learn.RUNS.iterdir()).read_text(), "unless asked for"
p, r = practise("hello", [(1, 3, None, 0)]); p.stop()
try: p.feed(Sample(t=now[0])); raise AssertionError("it goes on")
except learn.Finished: pass
p.index, p.asked, p.began, now[0] = len(learn.LESSONS), "next", now[0], now[0] + 5
try: p.lost(RuntimeError("The camera stopped sending pictures.")); raise AssertionError("Done has to close the results without a camera too")
except learn.Finished: pass
p.asked, now[0] = "", now[0] + 90
try: p.lost(cameras.NoCamera("")); raise AssertionError("and so does the time")
except learn.Finished: pass
track.write_json(track.runtime_folder() / "learn.json", dict(on=True, home=4, base=7))
went, real = [], live.Hyprland.ask
live.Hyprland.ask = lambda self, command: went.append(command) or json.dumps({"id": 7, "locked": False})
live.clean(); live.Hyprland.ask = real
assert '"4"' in went[-1] and json.loads((track.runtime_folder() / "learn.json").read_text()) == dict(on=False), "a killed practice ends too"

# Half a file, from a version that could leave one, must not stop every later start.
track.saved_controls("a").write_text(""); (track.runtime_folder() / "held.json").write_text("")
live.State().show(phase="watching")
live.clean()
assert json.loads(live.State().path.read_text())["phase"] == "off" and not track.saved_controls("a").exists()
assert Carry(P(ask=None)).held is None

# Whatever ends it is said on the screen, also an error nobody thought of.
said, real = [], (live.subprocess, live.Live.run)
live.subprocess = P(run=lambda command, **kwargs: said.append(command[-1]))
for error, words in ((RuntimeError("No camera found."), "No camera found."), (KeyError("id"), "KeyError")):
  def fall(self): raise error
  live.Live.run = fall
  with contextlib.redirect_stderr(io.StringIO()): assert live.run() == 1
  assert words in said[-1], said
live.subprocess, live.Live.run = real

live.settings_path().parent.mkdir(exist_ok=True); live.settings_path().write_text('{"hold": 1}')
assert live.settings()["hold"] == 1 and live.settings()["angle"] == 16
for bad in ('{"hold": 0}', '{"angle": "x"}', '{', '[1]', '{"reverse": 1}', '{"grab": "yes"}', '{"tilt": false}', '{"camera": 0}'):
  live.settings_path().write_text(bad)
  try: live.settings()
  except RuntimeError: continue
  raise AssertionError(bad)
PY

# The command itself, with the camera software, systemd and notifications replaced.
TEMPORARY=$(mktemp -d)
trap 'rm -rf "$TEMPORARY"' EXIT
FAKE="$TEMPORARY/with a space"
mkdir -p "$FAKE"/{bin,data/omakinesis/{models,venv/bin},stubs,config,home}
SOFTWARE="$FAKE/data/omakinesis"
cp "$ROOT/bin/omakinesis" "$FAKE/bin/"
cp "$ROOT/requirements.txt" "$FAKE/"
printf '#!/bin/bash\necho inactive\nexit 3\n' >"$FAKE/stubs/systemctl"
printf '#!/bin/bash\necho started >>"%s/started"\n' "$FAKE" >"$FAKE/stubs/systemd-run"
# shellcheck disable=SC2016 # Expanded when the stub runs.
printf '#!/bin/bash\n[[ $2 == --body-text ]] || exit 1\necho "$3" >>"%s/said"\n' "$FAKE" >"$FAKE/stubs/omarchy-notification-send"
printf '#!/bin/bash\n' >"$FAKE/stubs/omarchy-shell"
# shellcheck disable=SC2016 # Expanded when the stub runs.
printf '#!/bin/bash\necho "$1" >>"%s/opened"\n' "$FAKE" >"$FAKE/stubs/omarchy-launch-floating-terminal-with-presentation"
cat >"$SOFTWARE/venv/bin/python" <<'SH'
#!/bin/bash
echo "$$ $(id -u) $(tail -n +3 /proc/net/dev | cut -d: -f1 | xargs) $([[ -S /run/systemd/resolve/io.systemd.Resolve ]] && echo resolver)"
SH
chmod +x "$FAKE"/stubs/* "$SOFTWARE/venv/bin/python"
omakinesis() {
  HOME="$FAKE/home" PATH="$FAKE/stubs:$PATH" XDG_CONFIG_HOME="$FAKE/config" XDG_DATA_HOME="$FAKE/data" \
    XDG_STATE_HOME="$FAKE/state" "$FAKE/bin/omakinesis" "$@" 2>/dev/null
}
export XDG_RUNTIME_DIR="$FAKE/home"
mkdir -p "$FAKE/config/omarchy"
for bad in 'null' '{}{}' '[]'; do
  echo "$bad" >"$FAKE/config/omarchy/omakinesis.json"
  if omakinesis grab on; then echo "Refuse malformed settings" >&2; exit 1; fi
  [[ $(<"$FAKE/config/omarchy/omakinesis.json") == "$bad" ]]
done
rm "$FAKE/config/omarchy/omakinesis.json"
omakinesis throw on >/dev/null
jq -e '.grab and .throw and (.stretch | not)' "$FAKE/config/omarchy/omakinesis.json" >/dev/null
omakinesis fullscreen on >/dev/null
jq -e '.grab and .stretch and .fullscreen' "$FAKE/config/omarchy/omakinesis.json" >/dev/null
omakinesis grab off >/dev/null
jq -e '(.grab or .stretch or .fullscreen or .throw) | not' "$FAKE/config/omarchy/omakinesis.json" >/dev/null

if omakinesis toggle || [[ -e $FAKE/started ]] || [[ $(<"$FAKE/opened") != "'$FAKE/bin/omakinesis' setup" ]]; then
  echo "the first click must open the setup" >&2
  exit 1
fi
echo model | tee "$SOFTWARE/models/face_landmarker.task" >"$SOFTWARE/models/gesture_recognizer.task"
echo "for an older Python" >"$SOFTWARE/made-for"
if omakinesis on || [[ -e $FAKE/started ]]; then
  echo "camera software made for another version must not be started" >&2
  exit 1
fi
version=$(/usr/bin/python3 -V)
{ echo "${version%.*}"; cat "$ROOT/requirements.txt"; } | sha256sum | cut -d' ' -f1 >"$SOFTWARE/made-for"
env INVOCATION_ID=fake PATH="$FAKE/stubs:$PATH" XDG_DATA_HOME="$FAKE/data" "$FAKE/bin/omakinesis" worker run >"$FAKE/ran" 2>/dev/null &
wait $!
if [[ $(<"$FAKE/ran") != "$! $(id -u) lo " ]]; then
  echo "the camera software must run without a network, as this user and in place of the command: $(<"$FAKE/ran")" >&2
  exit 1
fi
printf '{"tilt": false, "grab": true}' >"$FAKE/config/omarchy/omakinesis.json"
if omakinesis grab toggle || ! grep -q "has to stay on" "$FAKE/said"; then
  echo "a click that can't switch the last movement off must say so" >&2
  exit 1
fi

cat >"$FAKE/stubs/systemctl" <<'SH'
#!/bin/bash
set -eu
fake=$(dirname "$0")/..
case "$*" in
  "--user is-active omakinesis")
    if [[ -e $fake/no-bus ]]; then exit 1; fi
    if [[ ! -e $fake/on ]]; then echo inactive; exit 3; fi
    if [[ -s $fake/on ]]; then cat "$fake/on"; exit 3; fi
    echo active ;;
  "--user stop omakinesis") rm "$fake/on" ;;
  *) exit 1 ;;
esac
SH
cat >"$FAKE/stubs/systemd-run" <<'SH'
#!/bin/bash
set -eu
fake=$(dirname "$0")/..
# The service start is the gap between a restart's Stop and the next worker.
# Background restarts must serialize with Stop, long diagnostics must not.
if [[ $* == *" --wait "* ]]; then
  flock -n "$XDG_RUNTIME_DIR/omakinesis.lock" true
elif flock -n "$XDG_RUNTIME_DIR/omakinesis.lock" true; then
  exit 1
fi
echo "${@: -3}" >>"$fake/started"
echo "$*" >>"$fake/units"
touch "$fake/on"
SH
for phase in activating deactivating; do
  echo "$phase" >"$FAKE/on"
  omakinesis off >/dev/null
  [[ ! -f $FAKE/on ]]
done
[[ $(omakinesis status) == "Camera control is off" ]]
touch "$FAKE/no-bus"
for command in status off on; do
  if omakinesis "$command" >/dev/null; then
    echo "Cannot confirm camera state without the user service manager" >&2
    exit 1
  fi
done
rm "$FAKE/no-bus"
if omakinesis on --help || omakinesis preview --unknown || omakinesis uninstall --yes --unknown || [[ -e $FAKE/started ]]; then
  echo "Unexpected arguments must not start the camera or remove software" >&2
  exit 1
fi
omakinesis learn --save >/dev/null
omakinesis learn >/dev/null
if omakinesis learn --other || [[ $(sed "s|.*/||" "$FAKE/started" | xargs) != "run --learn --save worker run --learn" ]]; then
  echo "the practice must leave camera control as it was: $(<"$FAKE/started")" >&2
  exit 1
fi
echo '{"mode":"learn","phase":"watching"}' >"$XDG_RUNTIME_DIR/omakinesis/state.json"
if omakinesis grab on; then echo "Cannot activate live controls during practice" >&2; exit 1; fi
omakinesis preview >/dev/null
echo '{"mode":"preview","phase":"watching"}' >"$XDG_RUNTIME_DIR/omakinesis/state.json"
omakinesis throw on >/dev/null
[[ $(tail -1 "$FAKE/started") == "worker run --preview" ]]
starts=$(wc -l <"$FAKE/started")
omakinesis throw on >/dev/null
[[ $(wc -l <"$FAKE/started") == "$starts" ]]
echo '{"mode":"off","phase":"off","stopping":true}' >"$XDG_RUNTIME_DIR/omakinesis/state.json"
[[ $(omakinesis status) == "Camera control is off (finishing cleanup)" ]]
omakinesis off >/dev/null
for command in check "watch tilt" "test --count 1"; do
  read -ra arguments <<<"$command"
  omakinesis "${arguments[@]}" >/dev/null
  echo "{\"mode\":\"${arguments[0]}\",\"phase\":\"watching\"}" >"$XDG_RUNTIME_DIR/omakinesis/state.json"
  last=$(tail -1 "$FAKE/units")
  [[ $last == *"--unit=omakinesis"* && $last == *"clean ${arguments[0]} --pipe --wait"* && $last == *"worker $command" ]]
  [[ $last == *"--setenv=XDG_CONFIG_HOME=$FAKE/config"* && $last == *"--setenv=XDG_DATA_HOME=$FAKE/data"* && $last == *"--setenv=XDG_STATE_HOME=$FAKE/state"* ]]
  if omakinesis grab toggle; then echo "Diagnostics must not restart live mode" >&2; exit 1; fi
  omakinesis off >/dev/null
  [[ ! -e $FAKE/on ]]
done
mkdir -p "$FAKE/home/.local/bin"
echo mine >"$FAKE/home/.local/bin/omakinesis"
if omakinesis uninstall || [[ ! -e $SOFTWARE ]]; then
  echo "nothing is removed without a yes" >&2
  exit 1
fi
omakinesis uninstall --yes >/dev/null
if [[ -e $SOFTWARE || -e $FAKE/config/omarchy/omakinesis.json || $(<"$FAKE/home/.local/bin/omakinesis") != "mine" ]]; then
  echo "uninstall must remove what setup made, and only that" >&2
  exit 1
fi
echo "ok - movements fire only when meant, and the camera is always put back"
