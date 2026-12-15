#!/bin/bash

set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
PYTHONPATH="$ROOT/default/vision" /usr/bin/python3 - <<'PY'
import random
from types import SimpleNamespace as P
from omarchy_vision.decide import PalmSwipe, Sample, Tilt, Turn
from omarchy_vision.track import eye_roll
from omarchy_vision.__main__ import Session, guided, summary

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

# The camera's own settings always come back. Everything below is fake: no camera is opened.
import json, os, signal, sys, tempfile, time, types
import numpy as np
from omarchy_vision import track
os.environ["XDG_RUNTIME_DIR"] = tempfile.mkdtemp()
OWN = {"auto_exposure": "3", "exposure_time_absolute": "600", "gain": "1"}
state, room, calls = dict(OWN), {"dark": True, "delay": .06}, []

class Capture:
  def __init__(self, *_): calls.append("open")
  def isOpened(self): return True
  def set(self, *_): pass
  def read(self):
    fast = state["auto_exposure"] != "3"
    time.sleep(.001 if fast else room["delay"])
    return True, np.full((48, 64, 3), 18 if fast and room["dark"] else 120, np.uint8)
  def release(self):
    calls.append("release")
    if room.get("broken"): raise OSError("camera unplugged")
class Measure:
  def __init__(self, *_): pass
  def sample(self, frame, t, dim): return Sample(t=t, light=float(frame.mean()))
  def close(self): calls.append("models closed")
sys.modules["cv2"] = types.SimpleNamespace(VideoCapture=Capture, CAP_V4L2=0, CAP_PROP_FOURCC=0, CAP_PROP_FRAME_WIDTH=0, CAP_PROP_FRAME_HEIGHT=0, VideoWriter_fourcc=lambda *_: 0)
def put(device, values):
  for k, v in values.items():
    state[k] = str(v)
    if room.get("impatient"): os.kill(os.getpid(), signal.SIGINT)
track.Measure, track.set_camera_controls = Measure, put
track.camera_controls = lambda device, names: {k: state[k] for k in names}

with track.Camera() as c:
  assert c.dim and state["auto_exposure"] == "1"
assert state == OWN, "a normal exit restores the camera"
assert not track.saved_controls("/dev/video0").exists(), "old settings are not kept to overwrite newer ones"
c = track.Camera(); c.close = None  # killed: nothing is cleaned up
assert state["auto_exposure"] == "1"
os.dup2(c.stderr, 2)
with track.Camera() as c:
  assert c.dim
assert state == OWN, "the next run restores what a killed one left behind"
c = track.Camera(); room["impatient"] = True
c.close(); room["impatient"] = False
assert state == OWN and calls[-2:] == ["release", "models closed"], "pressing Ctrl+C again does not stop the cleanup"
before = os.fstat(2).st_ino
c = track.Camera(); room["broken"] = True
quiet = os.dup(c.stderr); os.dup2(os.open(os.devnull, os.O_WRONLY), c.stderr)
c.close(); os.dup2(quiet, 2); room["broken"] = False
assert state == OWN and calls[-1] == "models closed", "a camera that fails to close does not stop the rest"
room["dark"] = False
with track.Camera() as c:
  assert not c.dim and state == OWN, "a slow computer in a bright room keeps automatic exposure"
room["dark"] = True
with track.Camera() as c:
  room["dark"] = False
  for s in c.samples():
    if not c.dim: break
  assert state == OWN, "turning on a light goes back to automatic exposure"
# Live: a tilt switches workspaces. The person, desktop and clock are fake.
from omarchy_vision import live
now = [0.0]
class Desktop:
  def __init__(self, locked=lambda: False): self.locked, self.steps = locked, []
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
state.update(auto_exposure="1", gain="8")
track.saved_controls("/dev/video0").write_text(json.dumps(OWN))
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp()
live.clean()
assert state == OWN and json.loads(live.State().path.read_text())["phase"] == "off", "a killed run still ends with the camera as it was and the bar off"
live.settings_path().parent.mkdir(); live.settings_path().write_text('{"hold": 1}')
assert live.settings()["hold"] == 1 and live.settings()["angle"] == 16
for bad in ('{"hold": 0}', '{"angle": "x"}', '{', '[1]', '{"reverse": 1}'):
  live.settings_path().write_text(bad)
  try: live.settings()
  except RuntimeError: continue
  raise AssertionError(bad)
PY
echo "ok - movements fire only when meant, and the camera is always put back"
