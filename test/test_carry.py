"""Fault injection for native workspace transfers and read-only previews. No compositor needed."""

from contextlib import nullcontext
import json
import os
from pathlib import Path
import re
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from omakinesis.carry import Carry, PracticeCarry, PreviewCarry
from omakinesis.decide import Sample
from omakinesis.live import DEFAULTS, Live, State


class Desktop:
  def __init__(self, floating=True):
    self.window = dict(address="0xa", pid=111, at=[400, 200], size=[400, 300], floating=floating,
                       fullscreen=0, pinned=False, grouped=[], workspace=dict(id=2), monitor=0)
    self.windows = [self.window]
    self.monitor = dict(id=0, x=0, y=0, width=1200, height=800, scale=1, transform=0, reserved=[0, 20, 0, 0])
    self.sent = []
    self.lock = False
    self.reject = self.interrupt = None

  def locked(self):
    return self.lock

  def ask(self, command):
    w = self.window
    if command.startswith("j/"):
      return json.dumps({"activeworkspace": w["workspace"], "activewindow": w, "clients": self.windows,
                         "monitors": [self.monitor], "getoption": {"int": 2}}[command[2:].split()[0]])
    self.sent.append(command)
    if self.reject and self.reject in command:
      return "failed"
    if 'workspace = "' in command:
      dest = command.split('workspace = "')[1].split('"')[0]
      w["workspace"]["id"] = w["workspace"]["id"] + int(dest[1:]) if dest.startswith("r") else int(dest)
    elif "window.float" in command:
      w["floating"] = '"on"' in command
    elif "window.move" in command or "window.resize" in command:
      w["at" if "window.move" in command else "size"] = [int(x) for x in re.search(r'x = (-?\d+), y = (-?\d+)', command).groups()]
    if self.interrupt == len(self.sent):
      raise InterruptedError("lost the reply")
    return "ok"


class Transfers(unittest.TestCase):
  def setUp(self):
    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    env = patch.dict(os.environ, XDG_RUNTIME_DIR=tmp.name)
    env.start()
    self.addCleanup(env.stop)
    self.record = Path(tmp.name) / "omakinesis" / "held.json"

  def test_interrupt_after_each_dispatch(self):
    for floating in (True, False):
      d = Desktop(floating)
      c = Carry(d)
      self.assertTrue(c.lift() and c.throw("right"))
      self.assertFalse(any("no_anim" in x for x in d.sent))
      for n in range(1, len(d.sent) + 1):
        with self.subTest(floating=floating, dispatch=n):
          d = Desktop(floating)
          c = Carry(d)
          d.interrupt = n
          self.assertTrue(c.lift())
          try:
            c.throw("right")
          except InterruptedError:
            pass  # the cursor preview can fail without preventing a safe landing
          d.sent.clear()
          d.interrupt = None
          Carry(d).drop()
          self.assertFalse(self.record.exists())
          self.assertEqual(d.window["floating"], floating)
          self.assertEqual(d.window["at"], [400, 200])
          self.assertFalse(any("cursor" in x or "workspace" in x or "layout" in x for x in d.sent))

  def test_rejected_return_can_retry(self):
    d = Desktop(False)
    c = Carry(d)
    self.assertTrue(c.lift() and c.move(1, 0))
    d.reject = 'action = "off"'
    with self.assertRaises(OSError):
      c.drop()
    self.assertTrue(self.record.exists())
    d.reject = None
    Carry(d).cancel()
    self.assertFalse(d.window["floating"])
    self.assertFalse(self.record.exists())

  def test_interrupted_throw_on_smaller_monitor(self):
    d = Desktop()
    c = Carry(d)
    c.lift()
    d.interrupt = 1
    with self.assertRaises(InterruptedError):
      c.throw("right")
    d.monitor.update(width=640, height=400, x=-640)
    Carry(d).cancel()
    self.assertEqual(d.window["at"], [-400, 100])

  def test_geometry_change_during_carry_or_resize(self):
    for gesture in ("move", "drop", "throw", "resize"):
      with self.subTest(gesture=gesture):
        d = Desktop()
        c = Carry(d)
        if gesture == "resize":
          self.assertTrue(c.hold() and c.pull(.2))
        else:
          self.assertTrue(c.lift() and c.move(2, 0))
        d.sent.clear()
        d.monitor.update(width=640, height=400, x=-640)
        if gesture == "resize":
          self.assertFalse(c.pull(.4))
          self.assertFalse(d.sent)
        else:
          if gesture == "move":
            self.assertFalse(c.move(2, 0))
          elif gesture == "throw":
            self.assertFalse(c.throw("right"))
          else:
            c.drop()
          self.assertFalse(any("workspace" in cmd for cmd in d.sent))
          self.assertEqual(d.window["at"], [-400, 100])
          self.assertFalse(self.record.exists())

  def test_stale_inference_cannot_commit_a_throw(self):
    for delayed in (False, True):
      d = Desktop()
      d.shown = lambda: True
      now = [100.]

      def samples(skip):
        for i in range(120):
          t = 100 + i / 30
          now[0] = t + (2 if delayed and i >= 91 else 0)
          x = .35 + .44 * min(1, max(0, i - 35) / 45)
          palm = i < 25 or i >= 91
          yield Sample(t=t, hand_x=x, hand_y=.4, hand_size=.1, palm=palm, reach=1.9 if palm else .95)

      camera = SimpleNamespace(samples=samples, pictures=0, face=True, hand=True, dim=False)
      app = Live(DEFAULTS | dict(grab=True, throw=True), d, State(), camera=lambda *a, **k: nullcontext(camera),
                 clock=lambda: now[0], plugged=lambda: [])
      app.watch()
      self.assertEqual(app.grabs, 1)
      self.assertEqual(app.throws, int(not delayed))
      self.assertEqual(d.window["workspace"]["id"], 2 if delayed else 3)
      self.assertFalse(self.record.exists())

  def test_reused_address_is_not_restored(self):
    d = Desktop()
    c = Carry(d)
    self.assertTrue(c.lift() and c.move(1, 0))
    d.sent.clear()
    d.window["pid"] += 1
    Carry(d).cancel()
    self.assertFalse(d.sent)

  def test_focus_must_land_on_selected_window(self):
    d = Desktop()
    c = Carry(d)
    c.chosen = "0xb"
    self.assertFalse(c.lift(), "the marked client vanished")
    self.assertFalse(d.sent)
    d.windows.append(d.window | {"address": "0xb"})
    c.chosen = "0xb"
    self.assertFalse(c.hold(), "focus was acknowledged but remained on the first window")
    self.assertEqual(len(d.sent), 1)
    self.assertIn("focus", d.sent[0])
    self.assertFalse(self.record.exists())

  def test_target_cannot_change_while_the_hand_closes(self):
    for method in ("lift", "hold"):
      for change in (dict(address="0xb"), dict(pid=222), dict(workspace=dict(id=3))):
        with self.subTest(method=method, change=change):
          d = Desktop()
          c = Carry(d)
          c.point(0, 0)
          d.window.update(change)
          self.assertFalse(getattr(c, method)())
          self.assertFalse(d.sent)
          # A new open-hand selection can intentionally target the new client.
          c.point(0, 0)
          self.assertTrue(getattr(c, method)())

  def test_no_throw_when_locked_or_denied(self):
    for lock in (True, False):
      d = Desktop()
      c = Carry(d)
      self.assertTrue(c.lift() and c.move(.5, 0))
      d.lock = lock
      d.reject = "workspace"
      self.assertFalse(c.throw("right"))
      self.assertEqual(d.window["at"], [400, 200])
      if lock:
        self.assertFalse(any("workspace" in cmd for cmd in d.sent))
      self.assertFalse(self.record.exists())

  def test_locked_resize_and_disabled_fullscreen(self):
    d = Desktop()
    c = Carry(d)
    c.fullscreen = False
    self.assertTrue(c.hold() and c.pull(1.2))
    self.assertFalse(any("window.fullscreen" in x for x in d.sent))
    d.lock = True
    d.sent.clear()
    self.assertFalse(c.pull(.1))
    self.assertFalse(d.sent)
    d.lock = False
    d.window["fullscreen"] = 2
    self.assertFalse(c.hold())

  def test_holding_still_does_not_redispatch_geometry(self):
    d = Desktop()
    c = Carry(d)
    self.assertTrue(c.lift() and c.move(3, 0))
    self.assertEqual(d.window["at"], [800, 200])
    d.sent.clear()
    for i in range(30):
      self.assertTrue(c.move(3 + i / 30, 0))  # pinned to the right edge
    self.assertFalse(d.sent)
    self.assertEqual(c.over(), "right")
    c.drop()
    self.assertTrue(c.hold() and c.pull(.5))
    self.assertEqual(d.window["size"], [680, 462])
    d.sent.clear()
    for _ in range(30):
      self.assertTrue(c.pull(.5))
    self.assertFalse(d.sent)
    # Geometry still follows the hand if the compositor changes it.
    d.window["at"] = [0, 0]
    self.assertTrue(c.pull(.5))
    self.assertEqual(d.window["at"], [520, 119])
    self.assertEqual(len(d.sent), 1)
    d.lock = True
    self.assertFalse(c.pull(.5))

  def test_clamped_first_step_does_not_overshoot_on_far_side_of_divider(self):
    d = Desktop(False)
    d.window["size"] = [250, 624]
    ask = d.ask
    def resize(command):
      if "relative = true" in command:
        dx = int(re.search(r'x = (-?\d+)', command).group(1))
        d.window["size"][0] = max(100, d.window["size"][0] - dx)
        return "ok"
      return ask(command)
    d.ask = resize
    c = Carry(d)
    self.assertTrue(c.hold() and c.pull(.5))
    self.assertEqual(d.window["size"], [605, 624])

  def test_preview_never_dispatches_or_touches_record(self):
    self.record.parent.mkdir()
    self.record.write_text("preserve")
    for floating in (True, False):
      d = Desktop(floating)
      c = PreviewCarry(d)
      self.assertTrue(c.lift() and c.move(1, 0))
      self.assertIsNotNone(c.place())
      self.assertTrue(c.throw("right"))
      self.assertTrue(c.hold() and c.pull(.5))
      self.assertGreater(c.around()[2], 400)
      self.assertEqual(c.leave(), "bigger")
      self.assertTrue(c.hold() and c.pull(1.2))
      self.assertEqual(c.leave(), "full screen")
      c.cancel()
      self.assertFalse(d.sent)
      self.assertEqual(self.record.read_text(), "preserve")

  def test_flick_reversal_commits_displayed_direction(self):
    for preview, throws in ((False, True), (True, True), (False, False)):
      with self.subTest(preview=preview, throws=throws):
        d = Desktop()
        options = DEFAULTS | dict(grab=True, throw=throws)
        app = Live(options, d, State(), preview=preview)
        shown = ""
        for i in range(120):
          # Push right, flick back left while still beyond the edge, then open.
          x = .35 + .44 * min(1, max(0, i - 35) / 45) - min(.2, max(0, i - 84) * .027)
          palm = i < 25 or i >= 91
          before = app.state.now.get("way")
          app.feed(Sample(t=100 + i / 30, hand_x=x, hand_y=.4, hand_size=.1, palm=palm, reach=1.9 if palm else .95))
          if app.throws:
            shown = before
            break
        self.assertEqual(shown, "right" if throws else "")
        self.assertEqual(app.throws, int(throws))
        moves = [cmd for cmd in d.sent if "workspace" in cmd]
        if throws and not preview:
          self.assertEqual(len(moves), 1)
          self.assertIn('workspace = "r+1"', moves[0])
        else:
          self.assertFalse(moves)
        if preview:
          for i in range(180):
            app.feed(Sample(t=105 + i / 30, roll=0 if i < 100 else 22, yaw=0))
          self.assertEqual(app.switches, 1)
          self.assertFalse(d.sent)
          self.assertFalse(self.record.exists())

  def test_practice_restricts_target_and_destination(self):
    self.record.parent.mkdir()
    self.record.write_text("preserve")
    d = Desktop()
    c = PracticeCarry(d)
    self.assertFalse(c.lift() or c.hold())
    c.allowed = lambda w, here: w["address"] == "0xa" and here in (2, 3)
    c.destination = lambda here, side: 3 if side == "right" else None
    self.assertTrue(c.lift())
    self.assertFalse(c.throw("left"))
    self.assertFalse(d.sent)
    self.assertTrue(c.lift() and c.throw("right"))
    self.assertIn('workspace = "3"', d.sent[0])
    self.assertEqual(self.record.read_text(), "preserve")


if __name__ == "__main__":
  unittest.main()
