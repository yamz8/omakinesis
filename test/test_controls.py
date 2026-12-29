"""Exercise the real control parser and writes against a simulated v4l2-ctl."""

import os
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
import tempfile
import unittest
from unittest.mock import patch

from omakinesis import cameras, track


class Discovery(unittest.TestCase):
  def test_unresponsive_node_does_not_hide_a_working_camera(self):
    root = Path(self.enterContext(tempfile.TemporaryDirectory()))
    for name in ("video0", "video1"):
      (root / name).mkdir()
      (root / name / "name").write_text(name)
    with patch.object(cameras, "ask", side_effect=[TimeoutExpired("v4l2-ctl", 2), "[0]: 'MJPG'"]):
      found = cameras.connected(root)
    self.assertEqual(cameras.choose(found).device, "/dev/video1")
    with self.assertRaises(cameras.NoCamera):
      cameras.choose(found, "video0")

  def test_frame_intervals_belong_only_to_their_own_discrete_size(self):
    listing = """[0]: 'MJPG'
      Size: Discrete 800x600
        Interval: Discrete 0.033s (30.000 fps)
      Size: Stepwise 320x240 - 1280x720
        Interval: Discrete 0.010s (100.000 fps)
    [1]: 'YUYV'
      Interval: Discrete 0.015s (66.667 fps)
    """
    with patch.object(cameras, "ask", return_value=listing):
      modes = cameras.modes("/dev/fixture")
    self.assertEqual(modes, [("MJPG", 800, 600, 30.)])
    self.assertIsNone(cameras.best_mode([("MJPG", 0, 0, 300.), ("MJPG", 640, 480, 0.)]))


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

  def test_gain_search_saves_each_original_once_before_first_write(self):
    camera = object.__new__(track.Camera)
    camera.device, camera.key = self.lens.device, self.lens.key
    camera._own = cameras.controls(camera.device)
    camera._kept = {}
    with patch.object(track, "write_json", wraps=track.write_json) as save:
      camera._set(auto_exposure=1)
      camera._set(exposure_time_absolute=250)
      for value in (40, 20, 10, 5):
        camera._set(gain=value)
      self.assertEqual(save.call_count, 3)
      self.assertEqual(track.read_json(self.record), dict(auto_exposure=3, gain=8, exposure_time_absolute=300))
    track.restore_controls([self.lens])
    self.assertEqual(self.current, dict(auto_exposure=3, gain=8, exposure_time_absolute=300))

  def test_failed_recovery_write_leaves_camera_untouched(self):
    camera = object.__new__(track.Camera)
    camera.device, camera.key = self.lens.device, self.lens.key
    camera._own = cameras.controls(camera.device)
    camera._kept = {}
    with patch.object(track, "write_json", side_effect=OSError("disk full")):
      with self.assertRaises(OSError):
        camera._set(auto_exposure=1)
    self.assertEqual(camera._kept, {})
    self.assertEqual(self.sent, [])
