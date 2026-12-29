"""Gesture continuity at camera frame boundaries, without hardware."""

import unittest

from omakinesis.decide import Grab, Sample, Stretch, Tilt


class Gestures(unittest.TestCase):
  def test_looking_away_cannot_recalibrate_facing(self):
    for fps in (5, 30, 60):
      with self.subTest(fps=fps):
        d = Tilt(hold=.8)
        d.center(0, -35)
        # The camera is off to one side. Look away from the screen for five
        # seconds, then return, settle and deliberately tilt.
        events = []
        for i in range(9 * fps):
          t = i / fps
          event = d.feed(Sample(t, yaw=10 if 1 <= t < 6 else -35,
                                roll=24 if 4 <= t < 6 or t >= 7 else 0))
          if event:
            events.append((t, event))
        self.assertEqual([event for _, event in events], ["tilt-right"])
        self.assertGreaterEqual(events[0][0], 7.8)

  def test_two_glimpses_of_a_palm_cannot_arm_a_grab(self):
    d = Grab()
    for i in range(25):
      palm = i in (0, 12)
      s = Sample(i / 25) if 0 < i < 12 else Sample(i / 25, hand_x=.5, reach=2 if palm else .8, palm=palm)
      self.assertIsNone(d.feed(s))
    self.assertFalse(d.engaged)

  def test_brief_loss_during_palm_hold_is_tolerated(self):
    d = Grab()
    for i in range(15):
      d.feed(Sample(i / 25) if i == 5 else Sample(i / 25, hand_x=.5, reach=2, palm=True))
    self.assertTrue(d.armed)

  def test_fist_confirmation_does_not_bridge_missing_frames(self):
    for d in (Grab(), Stretch()):
      with self.subTest(detector=type(d).__name__):
        for i in range(30):
          palm = i < 18
          reach = 2 if palm else .8
          s = Sample(i / 25, hand_x=.2, hand_y=.4, hand_size=.1, palm=palm, reach=reach,
                     other=(.6, .4, .1, palm, reach))
          self.assertIsNone(d.feed(Sample(s.t) if 18 < i < 29 else s))
        self.assertFalse(d.holding)

  def test_a_stretch_can_start_at_time_zero(self):
    d = Stretch()
    for i in range(11):
      d.feed(Sample(i / 20, hand_x=.2, hand_y=.4, hand_size=.1, palm=True, reach=2,
                    other=(.6, .4, .1, True, 2)))
    self.assertTrue(d.armed)

  def test_one_hand_detected_twice_cannot_start_a_stretch(self):
    d = Stretch()
    for i in range(25):
      palm = i < 18
      reach = 2 if palm else .8
      s = Sample(i / 25, hand_x=.5, hand_y=.4, hand_size=.1, palm=palm, reach=reach,
                 other=(.501, .41, .1, palm, reach))
      self.assertIsNone(d.feed(s))
    self.assertFalse(d.interested)
