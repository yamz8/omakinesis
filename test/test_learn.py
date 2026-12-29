"""No display or camera. Run from the repository root with python3 -m unittest test.test_learn."""

import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from omakinesis import calibration, learn, live
from omakinesis.decide import Sample


class Desk:
  def __init__(self):
    self.workspace, self.active, self.clients, self.commands = 2, {}, [], []
    self.fail = False

  def locked(self): return False
  def shown(self): return True

  def ask(self, command):
    if command.startswith("j/"):
      return json.dumps({"j/activewindow": self.active, "j/activeworkspace": dict(id=self.workspace),
                         "j/clients": self.clients, "j/workspaces": [dict(id=2)]}[command])
    self.commands.append(command)
    if self.fail:
      return "failed"
    if command.startswith("dispatch hl.dsp.focus({ workspace"):
      self.workspace = int(command.split('"')[1])
      self.active = next((w for w in self.clients if w["workspace"]["id"] == self.workspace), {})
      return "ok"
    raise AssertionError(f"Unexpected desktop command: {command}")


class Lessons(unittest.TestCase):
  def setUp(self):
    temp = tempfile.TemporaryDirectory()
    self.addCleanup(temp.cleanup)
    self.folder = Path(temp.name)
    self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=temp.name, XDG_CONFIG_HOME=temp.name))
    self.enterContext(patch.object(calibration, "RUNS", self.folder / "records"))
    self.enterContext(patch.object(learn, "RUNS", calibration.RUNS))
    self.desk = Desk()
    self.now = 100.0

  def lesson(self, name, **kw):
    p = learn.Practice(live.DEFAULTS, self.desk, live.State(), clock=lambda: self.now, **kw)
    p.home, p.base = 2, 4
    p.turn_to(next(i for i, l in enumerate(learn.LESSONS) if l["id"] == name))
    self.desk.clients = [dict(pid=37, title=f"{p.prefix}37 {i}", address=f"0x{i}", workspace=dict(id=4)) for i in range(1,4)]
    self.desk.active = self.desk.clients[0]
    return p

  def feed(self, p, seconds, **kw):
    for _ in range(round(30 * seconds)):
      self.now += 1 / 30
      p.feed(Sample(t=self.now, yaw=0, **kw))

  def test_focus_dispatch_rejected(self):
    self.desk.fail = True
    p = self.lesson("pick")
    self.feed(p, 1, hand_x=.3, hand_y=.5, reach=1.8, palm=True)
    self.feed(p, 1, hand_x=.3, hand_y=.5, reach=.8)
    self.assertEqual(len(self.desk.commands), 1)
    self.assertEqual(p.at, 0)
    self.assertEqual(p.page["windows"], 0)

  def test_no_personal_clients(self):
    p = self.lesson("carry")
    self.assertTrue(p.ready())
    self.assertTrue(p.allowed(self.desk.active, 4))
    self.assertFalse(p.allowed(self.desk.active, 3))
    self.assertFalse(p.allowed(self.desk.active | {"pid": 38}, 4))
    self.assertFalse(p.allowed(self.desk.active | {"title": "private 1"}, 4))
    self.desk.active = dict(pid=38, title="personal 1", address="0x1", workspace=dict(id=4))
    self.assertFalse(p.ready())
    self.feed(p, 1, hand_x=.3, hand_y=.5, reach=1.8, palm=True)
    self.assertFalse(p.grab.armed)
    self.assertEqual(len(self.desk.commands), 1)

  def test_no_extra_clients_or_other_round(self):
    p = self.lesson("tilt")
    self.desk.clients.append(dict(pid=37, title="unrelated", address="0x4", workspace=dict(id=5)))
    self.assertFalse(p.ready())
    self.assertFalse(p.switch("+1"))
    self.desk.clients.pop()
    self.assertTrue(p.ready())
    p.fresh_windows()
    self.assertFalse(p.ready())

  def test_stay_in_bounds(self):
    p = self.lesson("tilt")
    self.assertTrue(p.switch("-1"))
    self.assertFalse(p.switch("-1"))
    self.assertEqual(self.desk.workspace, 3)
    self.assertTrue(p.switch("+1"))
    self.assertTrue(p.switch("+1"))
    self.assertFalse(p.switch("+1"))
    self.assertEqual(self.desk.workspace, 5)

  def test_accidental_tilt_interrupts_typing(self):
    p = self.lesson("type")
    self.assertEqual(p.options, live.DEFAULTS)
    self.feed(p, 4, roll=0)
    self.feed(p, 1.4, roll=24)
    self.feed(p, 15, roll=0)
    self.assertEqual(p.results["type"]["done"], 0)
    self.assertTrue(p.results["type"]["misses"])
    self.assertEqual(self.desk.workspace, 4)

  def test_no_credit_for_unobserved_typing(self):
    p = self.lesson("type")
    self.feed(p, 21, roll=None)
    self.assertEqual(p.results["type"]["done"], 0)
    self.assertTrue(p.results["type"]["misses"])

  def test_returning_for_last_seconds_does_not_verify_quiet_typing(self):
    p = self.lesson("type")
    self.feed(p, 15, roll=None)
    self.feed(p, 6, roll=0)
    self.assertEqual(p.results["type"]["done"], 0)
    self.assertTrue(p.results["type"]["misses"])

  def test_camera_gaps_do_not_complete_palm_or_typing_goals(self):
    p = self.lesson("hello")
    palm = dict(hand_x=.3, hand_y=.4, hand_size=.1, reach=1.9, palm=True)
    self.feed(p, .1, **palm)
    self.now += 3
    self.feed(p, .1, **palm)
    self.assertEqual(p.goal, "seen")
    self.assertTrue((p.folder / "hands.json").exists())
    self.desk = Desk()
    p = self.lesson("type")
    self.feed(p, 3, roll=0)
    self.now += 25
    self.feed(p, .1, roll=0)
    self.assertEqual(p.goal, "quiet")
    self.assertFalse((p.folder / "hands.json").exists())
    # Intentional idle sampling can leave a second between observations.
    for _ in range(21):
      self.now += 1
      p.feed(Sample(t=self.now, yaw=0, roll=0))
    self.assertEqual(p.results["type"]["done"], 1)

  def test_focus_loss_clears_tracking_coordinates(self):
    p = self.lesson("pick")
    p.lens = SimpleNamespace(measure=SimpleNamespace(lines=[[(.3, .4)] * 21]))
    self.feed(p, .1, hand_x=.3, hand_y=.4, reach=1.8, palm=True)
    self.assertEqual(p.points["hands"], [[300, 400] * 21])
    self.desk.workspace = 2
    self.feed(p, .1)
    self.assertIsNone(p.points)
    self.assertEqual(json.loads((p.folder / "hands.json").read_text()), {"hands": []})

  def test_lock_clears_hands_and_stop_needs_no_frames(self):
    p = self.lesson("pick")
    self.feed(p, 0.1, hand_x=.3, hand_y=.5, reach=1.8, palm=True)
    hands = p.folder / "hands.json"
    self.assertTrue(hands.exists())
    self.desk.locked = lambda: True
    with patch.object(p, "look", return_value=None):
      p.watch()
    self.assertFalse(hands.exists())
    p.stop()
    with self.assertRaises(learn.Finished):
      p.look_around()

  def test_proposal_and_explicit_apply(self):
    p = self.lesson("tilt", calibrate=True)
    for roll in (25, -25, 25, -25):
      self.feed(p, 3, roll=0)
      self.feed(p, 1.2, roll=roll)
    self.assertEqual(p.results["tilt"]["done"], 4)
    for move in (1, 1.5, 1.5):
      p.calibration.carried(move)
    p.turn_to(len(learn.LESSONS))
    self.assertNotIn("end", p.page)
    p.next()
    p.results_screen()
    self.assertTrue(p.page["recommendation"])
    proposal = calibration.RUNS / "calibration.json"
    values = json.loads(proposal.read_text())
    self.assertEqual(values["angle"], 20)
    self.assertEqual(values["hand_scale"], 0.78)
    self.assertGreaterEqual(values["hold"], 0.5)
    self.assertEqual(proposal.stat().st_mode & 0o777, 0o600)
    self.assertFalse(live.settings_path().exists())
    linked = self.folder / "original"
    linked.write_text('{"camera": "desk", "grab": true}')
    live.settings_path().parent.mkdir(parents=True)
    live.settings_path().symlink_to(linked)
    self.assertEqual(calibration.apply(), 0)
    self.assertFalse(proposal.exists())
    self.assertTrue(live.settings_path().is_symlink())
    self.assertEqual(live.settings(), live.DEFAULTS | dict(camera="desk", grab=True) | values)

  def test_no_invalid_keys_or_incomplete_proposals(self):
    self.assertIsNone(calibration.Calibration().proposal())
    for bad in (dict(angle=22, hold=1, grab=True), dict(angle=True, hold=1), dict(hold=.6), dict(angle=21, hold=0)):
      calibration.save(bad)
      self.assertEqual(calibration.apply(), 1)
      self.assertFalse(live.settings_path().exists())

  def test_private_log_and_cleanup_on_error(self):
    p = learn.Practice(live.DEFAULTS, self.desk, live.State(), save=True)
    self.desk.fail = True
    with self.assertRaises(RuntimeError):
      p.run()
    self.assertFalse((p.folder / "hands.json").exists())
    self.assertEqual(calibration.RUNS.stat().st_mode & 0o777, 0o700)
    self.assertEqual(Path(p.log.name).stat().st_mode & 0o777, 0o600)
    self.assertTrue(p.log.closed)


if __name__ == "__main__":
  unittest.main()
