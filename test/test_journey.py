"""Run all eight lessons through Live, with fake 30 Hz camera measurements and floating windows."""
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from omakinesis import calibration, learn, live
from omakinesis.decide import Sample


class Room:
  """Follow page changes as Learn.qml would. A personal window stays on workspace 2."""
  def __init__(self):
    self.here, self.round, self.active = 2, 0, {}
    self.personal = dict(address="0xff", workspace=dict(id=2), title="Private", pid=40)
    self.windows, self.transfers = [], []
    self.lock = False

  def locked(self): return self.lock
  def shown(self): return True

  def sync(self):
    page = self.app.page
    if not page.get("windows"):
      self.windows = []
    elif self.round != page["round"]:
      self.round = page["round"]
      self.windows = [
        dict(workspace=dict(id=page["base"]), pid=42, address=f"0x{i}", title=f"{page['prefix']}42 {i}",
             monitor=0, at=[400*i-400, 200], size=[400, 400], floating=True, fullscreen=0, pinned=False, grouped=[])
        for i in (1, 2, 3)]
      self.active = self.windows[1]

  def ask(self, cmd):
    self.sync()
    if cmd.startswith("j/"):
      m = dict(id=0, width=1200, height=800, x=0, y=0, scale=1, transform=0, reserved=[0]*4)
      return json.dumps({"j/activeworkspace": dict(id=self.here), "j/activewindow": self.active,
                         "j/clients": [self.personal, *self.windows], "j/workspaces": [dict(id=2)], "j/monitors": [m]}[cmd])
    if self.lock or "0xff" in cmd:
      raise AssertionError(cmd)
    if 'workspace = "' in cmd:
      self.here = int(cmd.split('"')[-2])
      if "window.move" in cmd:
        self.transfers.append(self.here)
        self.active["workspace"]["id"] = self.here
      else:
        self.active = next((w for w in [self.personal, *self.windows] if w["workspace"]["id"] == self.here), {})
      return "ok"
    addr = cmd.split('address:')[1].split('"')[0]
    w = next(w for w in self.windows if w["address"] == addr)
    # Cancellation may restore a previously held lesson window after the user leaves.
    if w["workspace"]["id"] != self.here and "window.move" not in cmd:
      raise AssertionError(cmd)
    if "focus" in cmd:
      self.active = w
    elif "fullscreen" in cmd:
      w["fullscreen"] = 2 if '"set"' in cmd else 0
    elif "window.move" in cmd or "window.resize" in cmd:
      w["at" if "move" in cmd else "size"] = [int(n) for n in re.search(r"x = (\d+), y = (\d+)", cmd).groups()]
    else:
      raise AssertionError(cmd)
    return "ok"


class Journey(unittest.TestCase):
  pictures, hands = 0, 1
  dim, face, hand = False, True, True

  def setUp(self):
    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=tmp.name, XDG_CONFIG_HOME=tmp.name))
    self.enterContext(patch.object(calibration, "RUNS", Path(tmp.name) / "records"))
    self.desk = Room()
    self.now, self.opened = 100., False
    self.app = self.desk.app = learn.Practice(live.DEFAULTS, self.desk, live.State(), calibrate=True,
                camera=lambda *a, **kw: self, plugged=lambda: [], clock=lambda: self.now, sleep=self.sleep)

  def __enter__(self):
    self.opened = True
    return self

  def __exit__(self, *_):
    self.assertNotIn("end", self.app.page, "Results announced camera off before release")
    self.opened = False

  def sleep(self, seconds):
    self.now += seconds
    self.assertLess(self.now, 400)
    self.assertFalse(self.opened)
    self.assertFalse((self.app.folder / "hands.json").exists())
    self.assertEqual(self.app.state.now["phase"], "results")
    self.assertEqual(len(self.app.page["end"]), 8)
    self.app.next()

  def frames(self, seconds, palm=None, x=.5, gap=None, roll=0):
    n = round(seconds * 30)
    for i in range(n):
      self.now += 1/30
      self.pictures += 1
      if self.skip():
        continue
      def at(v): return v[0] + (v[1]-v[0])*i/n if isinstance(v, tuple) else v
      hand = {}
      if self.hand and palm is not None:
        hand = dict(hand_x=at(x), hand_y=.4, hand_size=.1, palm=palm, reach=1.8 if palm else .8)
        if gap is not None and self.hands == 2:
          hand["other"] = (at(x)+at(gap), .4, .1, palm, hand["reach"])
      yield Sample(t=self.now, light=80, roll=roll if self.face else None, yaw=0, **hand)

  def move(self, delta, choose=False):
    yield from self.frames(.9, True)
    if choose:
      yield from self.frames(.7, True, (.5,.5+delta))
    else:
      yield from self.frames(.3, False)
      yield from self.frames(.6, False, (.5,.5+delta))
    yield from self.frames(.3, False, .5+delta)
    yield from self.frames(.25, True, .5+delta)
    yield from self.frames(.9)

  def spread(self, start, end):
    yield from self.frames(1.2, True, .25, start)
    yield from self.frames(.3, False, .25, start)
    yield from self.frames(.5, False, .25, (start,end))
    yield from self.frames(.3, False, .25, end)
    yield from self.frames(.3, True, .25, end)
    yield from self.frames(.8)

  def advance(self, name):
    self.assertEqual(self.app.lesson["id"], name)
    self.assertEqual(self.app.goal, "", self.app.results)
    wait = self.app.next_at - self.now
    self.assertGreater(wait, 0)
    self.assertLessEqual(wait, self.app.PAUSE + .01)
    yield from self.frames(wait+.15)
    self.assertNotEqual(self.app.lesson["id"], name)

  def complete(self):
    yield from self.frames(2.3, True)
    yield from self.advance("hello")
    for delta in (-.13, .25, -.13):
      yield from self.move(delta, choose=True)
    yield from self.advance("pick")
    for delta in (.10, -.10, .10):
      yield from self.move(delta)
    yield from self.advance("carry")
    for delta in (.32, -.32)*2:
      yield from self.move(delta)
    yield from self.advance("throw")
    for start, end in ((.2,.34), (.34,.2), (.2,.34)):
      yield from self.spread(start, end)
    yield from self.advance("stretch")
    for start, end in ((.2,.5), (.4,.2))*2:
      yield from self.spread(start, end)
    yield from self.advance("full")
    for roll in (25,-25)*2:
      yield from self.frames(3)
      yield from self.frames(1.2, roll=roll)
    yield from self.advance("tilt")
    yield from self.frames(19)
    self.assertEqual(self.app.goal, "quiet")
    yield from self.frames(4)

  def samples(self, skip):
    self.skip = skip
    yield from self.script()
    self.fail("Did not close after last lesson")

  def run_practice(self, script):
    self.script = script
    self.app.run()
    self.assertFalse(self.opened)
    self.assertFalse(self.app.page["on"])
    self.assertFalse((self.app.folder / "hands.json").exists())
    self.assertFalse((self.app.folder / "held.json").exists())

  def test_all_eight(self):
    self.run_practice(self.complete)
    self.assertEqual(self.desk.here, 2)
    self.assertEqual(self.desk.transfers, [5,4,5,4])
    self.assertEqual([r["done"] for r in self.app.results.values()], [1,3,3,4,3,4,4,1])
    self.assertFalse(any(r["misses"] for r in self.app.results.values()))
    self.assertTrue((calibration.RUNS / "calibration.json").exists())
    self.assertFalse(live.settings_path().exists())

  def partial_carry(self):
    for name in ("hello", "pick"):
      yield from self.frames(.2)
      self.assertEqual(self.app.lesson["id"], name)
      self.app.next()
      self.app.next()  # repeated presses before the next frame should advance only once
      yield from self.frames(.2)
    self.assertEqual(self.app.lesson["id"], "carry")
    yield from self.frames(1, True)
    yield from self.frames(.4, False)
    yield from self.frames(.5, False, (.5,.6))
    self.assertIsNotNone(self.app.carry.held)
    self.assertNotEqual(self.desk.active["at"], [400,200])

  def test_next_does_not_complete_unreleased_move(self):
    def script():
      yield from self.partial_carry()
      self.app.next()
      yield from self.frames(.2)
      self.assertEqual(self.app.lesson["id"], "throw")
      self.app.stop()
      yield from self.frames(.2)
    self.run_practice(script)
    self.assertEqual(self.desk.here, 2)
    self.assertEqual(self.app.results["carry"]["done"], 0)
    self.assertFalse(self.app.results["carry"]["misses"])

  def test_stop_while_holding(self):
    def script():
      yield from self.partial_carry()
      self.app.stop()
      self.app.next()
      yield from self.frames(.2)
    self.run_practice(script)
    self.assertEqual(self.desk.here, 2)
    self.assertEqual(self.app.results["carry"]["done"], 0)
    self.assertIsNone(self.app.carry.held)
    self.assertFalse(self.desk.transfers)

  def test_focus_loss_does_not_force_return(self):
    def script():
      yield from self.partial_carry()
      self.desk.here, self.desk.active = 9, {}
      yield from self.frames(1.5)
      self.assertIsNone(self.app.carry.held)
      self.assertIn("paused", self.app.page["text"])
      self.app.stop()
      yield from self.frames(.2)
    self.run_practice(script)
    self.assertEqual(self.desk.here, 9)

  def test_disconnect_during_carry(self):
    def script():
      yield from self.partial_carry()
      raise RuntimeError("disconnected")
    def lost(seconds):
      self.assertFalse(self.opened)
      self.assertFalse((self.app.folder / "hands.json").exists())
      self.app.stop()
    self.app.sleep = lost
    self.run_practice(script)
    self.assertEqual(self.desk.here, 2)
    self.assertIsNone(self.app.carry.held)

  def test_all_skipped_then_results_timeout(self):
    def script():
      for lesson in learn.LESSONS:
        yield from self.frames(.2)
        self.assertEqual(self.app.lesson["id"], lesson["id"])
        self.app.next()
        yield from self.frames(.1)
    def wait(seconds):
      self.assertFalse(self.opened)
      self.assertEqual(self.app.state.now["phase"], "results")
      self.now += seconds
      self.assertLess(self.now, 170)
    self.app.sleep = wait
    self.run_practice(script)
    self.assertGreaterEqual(self.now, 100 + self.app.END)
    self.assertFalse(any(r["done"] for r in self.app.results.values()))
    self.assertFalse((calibration.RUNS / "calibration.json").exists())

  def test_no_quiet_credit_during_missing_focus(self):
    def script():
      for lesson in learn.LESSONS[:-1]:
        yield from self.frames(.2)
        self.app.next()
        yield from self.frames(.1)
      yield from self.frames(12)
      active = self.desk.active
      self.desk.here, self.desk.active = 9, {}
      yield from self.frames(4)
      self.desk.here, self.desk.active = 4, active
      yield from self.frames(1)
      self.assertNotIn("paused", self.app.page["text"])
      yield from self.frames(10)
      self.assertEqual(self.app.goal, "quiet")
      yield from self.frames(12)
    self.run_practice(script)
    self.assertEqual(self.app.results["type"]["done"], 1)

  def test_reconnected_stream_clears_warning(self):
    def script():
      if self.app.tries == 0:
        yield from self.frames(.5)
        raise RuntimeError("disconnected")
      yield from self.frames(.2)
      self.assertNotIn("No camera", self.app.page["text"])
      self.app.stop()
      yield from self.frames(.2)
    def retry(seconds):
      self.assertFalse(self.opened)
      self.assertIn("No camera", self.app.page["text"])
      self.now += seconds
    self.app.sleep = retry
    self.run_practice(script)
