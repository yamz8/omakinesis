"""Exercise the real control parser and writes against a simulated v4l2-ctl."""

import os
from subprocess import CompletedProcess
import tempfile
import unittest
from unittest.mock import patch

from omakinesis import cameras, track


class Restore(unittest.TestCase):
  def setUp(self):
    tmp = self.enterContext(tempfile.TemporaryDirectory())
    self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=tmp))
    self.lens = cameras.Found("/dev/fixture", "Test", "test", True, frozenset({"MJPG"}))
    self.record = track.saved_controls(self.lens.key)
    self.original = dict(exposure_time_absolute=600, gain=4, auto_exposure=3)
    track.write_json(self.record, self.original)
    self.current = dict(auto_exposure=3, gain=8, exposure_time_absolute=300)
    self.rejected, self.sent = set(), []
    self.enterContext(patch.object(cameras.subprocess, "run", self.command))

  def command(self, args, **options):
    self.assertEqual(args[:3], ["v4l2-ctl", "-d", self.lens.device])
    if args[3] == "-l":
      controls = "".join(f"{k} 0x001 (int) : value={v}\n" for k, v in self.current.items())
      return CompletedProcess(args, 0, controls, "")
    self.assertEqual(args[3], "--set-ctrl")
    key, value = args[4].split("=")
    self.sent.append((key, int(value)))
    if key in self.rejected or (self.current["auto_exposure"] != 1 and key in ("exposure_time_absolute", "gain")):
      return CompletedProcess(args, 1, "", "control is inactive")
    self.current[key] = int(value)
    return CompletedProcess(args, 0, "", "")

  def test_replug_in_auto_mode_restores_manual_values_first(self):
    track.restore_controls([])
    self.assertTrue(self.record.exists())
    self.lens.device = "/dev/replugged-fixture"
    track.restore_controls([self.lens])
    self.assertEqual(self.current, self.original)
    self.assertEqual(self.sent[0], ("auto_exposure", 1))
    self.assertEqual(self.sent[-1], ("auto_exposure", 3))
    self.assertFalse(self.record.exists())

  def test_retry_after_partial_failure_leaves_auto_on_and_restores_missing_gain(self):
    self.current["auto_exposure"] = 1
    self.rejected.add("gain")
    with self.assertRaisesRegex(RuntimeError, "Will retry"):
      track.restore_controls([self.lens])
    self.assertEqual(self.current["auto_exposure"], 3)
    self.assertEqual(track.read_json(self.record), self.original)
    self.rejected.clear()
    track.restore_controls([self.lens])
    self.assertEqual(self.current, self.original)
    self.assertFalse(self.record.exists())

  def test_unrelated_controls_do_not_switch_exposure(self):
    track.write_json(self.record, dict(exposure_dynamic_framerate=1))
    track.restore_controls([self.lens])
    self.assertEqual(self.sent, [("exposure_dynamic_framerate", 1)])
