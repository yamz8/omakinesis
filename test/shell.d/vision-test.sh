#!/bin/bash

set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
PYTHONPATH="$ROOT/default/vision" /usr/bin/python3 - <<'PY'
import io, random
from types import SimpleNamespace as P
from omarchy_vision.decide import PalmSwipe, Sample, Tilt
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
assert play(Tilt(), [(1, 20), (1, 0), (1, 20)]) == ["tilt-right"] * 2
assert play(Tilt(), [(1, 0), (.25, 20), (1, 0)]) == [], "a quick tilt is ignored"
assert play(Tilt(), [(3, 9)]) == [], "a lean below the angle is ignored"
assert play(Tilt(), [(1, 0), (2, (0, 24)), (1, 24)]) == [], "slowly sinking to one side is ignored"
assert play(Tilt(), [(1, 0)] + [(.2, (17, 32)), (.2, (32, 17))] * 4) == [], "a head that keeps moving is ignored"
assert play(Tilt(), [(1, 20), (.1, 0), (1, -20)]) == ["tilt-right"], "swinging straight to the other side is ignored"
assert play(Tilt(), [(1, 0), (.3, 20), (.3, -20), (1, 0)]) == [], "swapping sides restarts the hold"
assert play(Tilt(), [(1, 0), (1, 25)], yaw=40) == [], "a turned head is ignored"
assert play(Tilt(), [(1, 20), (1, None), (1, 20)]) == ["tilt-right"], "losing the face is not a return to center"
assert play(Tilt(), [(1, 0), (.3, 20), (.3, None), (.3, 20), (1, 0)]) == [], "losing the face restarts the hold"
bent = Tilt(); bent.neutral = 10
assert play(bent, [(2, 12), (1, 28)]) == ["tilt-right"], "angles count from the person's own posture"
aside = Tilt(); aside.neutral_yaw = -38
assert play(aside, [(1, 0), (1, 20)], yaw=-40) == ["tilt-right"], "a laptop beside the main screen still works"
rng = random.Random(1)
noisy = Tilt()
assert [e for i in range(2000) if (e := noisy.feed(Sample(t=i / FPS, roll=rng.gauss(0, 4))))] == [], "jitter never fires"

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

# The eye line in an unmirrored picture: the person's right eye is on the left, and drops when they tilt right.
assert abs(eye_roll(P(x=.4, y=.5), P(x=.6, y=.5), 640, 480)) < 1e-6
assert eye_roll(P(x=.4, y=.55), P(x=.6, y=.45), 640, 480) > 15

# The guided test, with a person who follows every head cue and never uses their hand.
class Out(io.StringIO):
  roll = 0.0
  def write(self, text):
    self.roll = -20.0 if "LEFT" in text else 20.0 if "RIGHT" in text else 0.0
out = Out()
def person():
  t = 0.0
  while True:
    yield Sample(t=t, roll=3 + (out.roll if t > 9 else 0))
    t += 1 / FPS
r = guided(Session(person(), None, out), count=6, natural=5, rng=random.Random(2))
assert r["tilt"]["right"] == 6 and r["swipe"]["missed"] == 6 and r["accidents"] == {"seconds": 5, "tilt": 0, "swipe": 0}, r
assert "6 of 6" in summary(r)
PY
echo "ok - head tilts and palm swipes fire only when meant"
