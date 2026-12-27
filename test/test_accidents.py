"""Exercise the evidence runner's virtual clock and desktop without OpenCV or hardware."""

from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from omakinesis import track
from omakinesis.carry import Carry
from omakinesis.decide import Sample
from test.evidence import accidents


class Replay(unittest.TestCase):
  def setUp(self):
    folder = self.enterContext(tempfile.TemporaryDirectory())
    self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=folder))

  def test_clock_and_sampling_follow_source_fps(self):
    film = Mock()
    film.get.return_value = 14
    film.retrieve.return_value = True, SimpleNamespace(shape=(480, 640, 3))
    cv2 = Mock()
    cv2.VideoCapture.return_value = film
    with patch.dict(sys.modules, cv2=cv2), patch.object(track, "Measure") as measure, redirect_stdout(io.StringIO()):
      measure.return_value.sample.side_effect = lambda frame, t, *args: Sample(t)
      _, duration, measured, _, actions = accidents.measure(Path("fixture.mp4"), 0, 1, dict(tilt=True, awake=True))
    self.assertAlmostEqual(duration, 1)
    self.assertEqual(measured, 14)
    self.assertEqual(actions, [])
    film.release.assert_called_once()

  def test_fake_desktop_tracks_window_lifecycle(self):
    d = accidents.Desktop()
    c = Carry(d)
    w = d.windows[d.active]
    self.assertTrue(c.lift() and c.move(1, 0))
    self.assertTrue(w["floating"])
    self.assertGreater(w["at"][0], 640)
    self.assertTrue(c.throw("right"))
    self.assertEqual((w["workspace"]["id"], d.workspace), (3, 3))
    self.assertFalse(w["floating"])
    d.switch("-1")
    self.assertEqual(d.workspace, 2)
    self.assertEqual(d.windows[d.active]["workspace"]["id"], 2)
    d.switch("-1")
    self.assertEqual(d.windows[d.active]["workspace"]["id"], 1)
    self.assertTrue(c.hold() and c.pull(.4))
    self.assertEqual(c.leave(), "bigger")
