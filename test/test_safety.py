"""Exercise camera ownership, stop paths and diagnostic output with no hardware."""

from contextlib import nullcontext, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

from omakinesis import __main__ as cli, cameras, check, guard, live, track, window
from omakinesis.decide import Sample, Tilt


class Isolation(unittest.TestCase):
  def setUp(self):
    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    self.base = Path(tmp.name)
    self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=tmp.name, XDG_CONFIG_HOME=tmp.name,
                                 XDG_STATE_HOME=tmp.name, INVOCATION_ID=""))
    self.desktop = Mock()
    self.desktop.locked.return_value = False
    self.desktop.shown.return_value = True
    self.lens = cameras.Found("/dev/fake", "Fixture", "fixture", True, frozenset(["MJPG"]))

  def test_network_check_requires_readable_tables_but_allows_an_empty_namespace(self):
    self.assertTrue(track.on_a_network(self.base))
    (self.base / "route").write_text("")
    (self.base / "ipv6_route").write_text("0 80 0 lo\n")
    self.assertFalse(track.on_a_network(self.base))
    (self.base / "route").write_text("Iface Destination\neth0 0\n")
    self.assertTrue(track.on_a_network(self.base))

  def test_start_requires_unlocked_screen_and_visible_indicator(self):
    with patch.object(guard, "Camera") as camera:
      for locked, why in ((True, guard.Paused), (False, guard.Unseen)):
        self.desktop.locked.return_value = locked
        self.desktop.shown.return_value = False
        with self.assertRaises(why), guard.protected_camera(self.desktop, "auto"):
          self.fail("should have refused capture")
      camera.assert_not_called()

  def test_visibility_requires_a_positive_reply_each_time(self):
    desk = live.Hyprland()
    replies = [SimpleNamespace(returncode=code, stdout=out) for code, out in
               [(0, "yes\n"), (0, ""), (1, "yes"), (0, "no")]]
    with patch("subprocess.run", side_effect=replies + [subprocess.TimeoutExpired("shell", 1)]):
      self.assertEqual([desk.shown() for i in range(5)], [True, False, False, False, False])

  def test_notification_body_is_plain_text_and_a_timeout_is_nonfatal(self):
    desk = live.Hyprland()
    body = '<img src="https://example.invalid"> Desk camera'
    with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("notify", 2)) as send, redirect_stdout(io.StringIO()):
      desk.tell("Camera control", body)
    send.assert_called_once_with(["omarchy-notification-send", "Camera control", "--body-text", body], timeout=2)

  def test_resume_waits_for_overlay_before_opening(self):
    for phase in ("paused", "lost"):
      with self.subTest(phase=phase):
        sleep = Mock()
        app = live.Live(live.DEFAULTS, self.desktop, live.State(), sleep=sleep)
        app.state.show(phase=phase)
        self.desktop.shown.side_effect = [False, False, True]
        with patch.object(app, "look") as capture:
          app.watch()
          self.assertEqual(sleep.call_count, 2)
          capture.assert_called_once()
        app.state.show(phase=phase)
        self.desktop.shown.side_effect = None
        self.desktop.shown.return_value = False
        with patch.object(app, "look") as capture, self.assertRaises(guard.Unseen):
          app.watch()
        capture.assert_not_called()

  def test_two_hand_model_only_needed_for_stretch(self):
    for stretch in (False, True):
      with self.subTest(stretch=stretch), patch.object(live, "protected_camera") as camera:
        camera.return_value = nullcontext(SimpleNamespace(samples=lambda skip: [], pictures=0))
        app = live.Live(live.DEFAULTS | dict(grab=True, stretch=stretch), self.desktop, live.State(), plugged=lambda: [])
        app.watch()
        camera.assert_called_once_with(self.desktop, "auto", hand=True, two_hands=stretch)

  def test_supervision_does_not_need_frames(self):
    for method, bad, why in (("locked", True, guard.Paused), ("shown", False, guard.Unseen)):
      with self.subTest(method=method), patch.object(guard, "Camera") as camera:
        d = self.desktop
        d.locked.return_value, d.shown.return_value = False, True
        with guard.protected_camera(d, "auto"):
          setattr(getattr(d, method), "return_value", bad)
          check_access = camera.call_args.kwargs["guard"]
          deadline = time.monotonic() + 3
          with self.assertRaises(why):
            while time.monotonic() < deadline:
              check_access()
              time.sleep(.02)
        camera.return_value.__exit__.assert_called_once()

  def test_failed_decodes_end_stream(self):
    lens = object.__new__(track.Camera)
    lens.cap, lens.pictures = Mock(), 0
    lens.cap.grab.return_value = True
    lens.cap.retrieve.return_value = False, None
    with patch.object(track.time, "monotonic", side_effect=[i / 10 for i in range(100)]):
      with self.assertRaisesRegex(RuntimeError, "usable pictures"):
        next(lens.samples())
    self.assertLessEqual(lens.pictures, 31)

  def test_failed_control_writes_preserve_private_recovery_until_success(self):
    record = track.saved_controls(self.lens.key)
    values = {"gain": 45, "auto_exposure": 3}
    track.write_json(record, values)
    self.assertEqual(record.stat().st_mode & 0o777, 0o600)
    failed = subprocess.CompletedProcess(["fixture"], 1, "", "busy")
    with patch("subprocess.run", side_effect=[failed, subprocess.TimeoutExpired("v4l2-ctl", 1)]) as write:
      with self.assertRaisesRegex(RuntimeError, "Will retry"):
        track.restore_controls([self.lens])
      self.assertEqual(write.call_count, 2)
      self.assertTrue(all(c.kwargs["timeout"] <= 1 for c in write.call_args_list))
    track.restore_controls([])
    self.assertEqual(track.read_json(record), values)
    with patch.object(cameras, "set_controls") as apply:
      self.lens.device = "/dev/replugged"
      track.restore_controls([self.lens])
      apply.assert_called_once_with("/dev/replugged", values)
    self.assertFalse(record.exists())

  def test_failed_cleanup_reports_failure_but_clears_indicator(self):
    with patch.object(live, "restore_controls", side_effect=RuntimeError("busy")), \
         patch.object(live, "Hyprland") as desktop, redirect_stdout(io.StringIO()):
      for mode in ("preview", "watch", "check", "test"):
        live.State().show(phase="watching")
        self.assertEqual(live.clean(mode), 1)
        self.assertEqual(track.read_json(live.State().path)["phase"], "off")
      desktop.assert_not_called()

  def test_exact_hold_counts_at_five_fps_but_short_hold_does_not(self):
    for shortfall in (0, .001):
      d = Tilt(hold=.8)
      t = 0.
      for i in range(134):
        result = d.feed(Sample(t - (shortfall if i == 133 else 0), roll=0 if i < 129 else 24))
        t += .2
        if i < 133:
          self.assertIsNone(result)
      self.assertEqual(result, None if shortfall else "tilt-right")

  def test_settling_retains_only_the_steady_part_of_a_hold(self):
    # The first 19-degree reading falls outside the six-degree band.
    # Only the next five samples span a steady 0.8 seconds at 5 fps.
    for sign, side in ((1, "right"), (-1, "left")):
      d = Tilt(hold=.8, smooth=.001)
      events = [d.feed(Sample(i / 5, roll=sign * x))
                for i, x in enumerate([0]*6 + [19, 24, 26, 26, 26, 26])]
      self.assertEqual(events, [None]*11 + ["tilt-" + side])

  def test_unsteady_or_abandoned_tilts_do_not_bank_time(self):
    for motion in ([19, 24, 26, 26, 26, 12], [25]*4 + [14]*7,
                   [18, 27]*8, [18, 20, 22, 24, 26, 28, 30]):
      d = Tilt(hold=.8, smooth=.001)
      for i, x in enumerate([0]*6 + motion + [0]*6):
        self.assertIsNone(d.feed(Sample(i / 5, roll=x)), motion)

  def test_gap_cannot_complete_a_tilt(self):
    d = Tilt(hold=0.8)
    for i in range(26):
      self.assertIsNone(d.feed(Sample(i / 20, roll=0 if i < 20 else 24)))
    self.assertGreater(d.progress, 0)
    self.assertIsNone(d.feed(Sample(5.25, roll=24)))
    self.assertEqual(d.progress, 0)
    self.assertFalse(d.armed)

  def test_sparse_readings_do_not_establish_neutral_position(self):
    app = live.Live(live.DEFAULTS, self.desktop, live.State())
    for t in (1, 2.6):
      app.feed(Sample(t, roll=1, yaw=0))
    self.assertIsNone(app.tilt)
    for i in range(1, 17):
      app.feed(Sample(2.6 + i / 10, roll=1, yaw=0))
    self.assertIsNotNone(app.tilt)

  def test_idle_sampling_waits_for_rearm_after_a_lost_face(self):
    app = live.Live(live.DEFAULTS, self.desktop, live.State())
    camera = SimpleNamespace(resting=False)
    app.tilt = Tilt()
    now = 100.
    for roll in [0] * 8 + [None] * 5 + [0] * 8:
      sample = Sample(now, roll=roll, yaw=0)
      app.feed(sample)
      app.aim(camera, sample)
      if roll is not None and not app.tilt.armed:
        self.assertFalse(camera.resting)
      now += .1
    self.assertTrue(camera.resting and app.tilt.centered)

  def test_rejected_lift_releases_hand_tracking(self):
    carry = Mock(held=None, sides=None)
    carry.target.return_value = [0, 0, 100, 100]
    carry.lift.return_value = False
    app = live.Live(live.DEFAULTS | dict(grab=True), self.desktop, live.State(), carry=lambda d: carry)
    for i in range(24):
      palm = i < 15
      app.feed(Sample(100 + i / 20, hand_x=.5, hand_y=.4, hand_size=.1, palm=palm, reach=2 if palm else .8))
    carry.lift.assert_called_once()
    self.assertFalse(app.grab.interested)
    self.assertEqual((app.grabs, app.state.now["hand"], app.state.now["box"]), (0, "", None))

  def test_wake_after_blurred_frame_has_no_credit_for_idle_time(self):
    clock = [100.]
    def frames(skip):
      for i in [*range(60), 80, 100, *range(120, 151)]:
        clock[0] = 100 + i / 20
        camera.pictures = i
        yield Sample(clock[0], roll=0 if i < 120 else None if i == 120 else 24, yaw=0)
    camera = SimpleNamespace(samples=frames, rate=20, promised=20, face=True, dim=False, pictures=0)
    switched = []
    self.desktop.switch.side_effect = lambda step: switched.append((clock[0], step))
    app = live.Live(live.DEFAULTS, self.desktop, live.State(), clock=lambda: clock[0],
                    camera=lambda *a, **k: nullcontext(camera), plugged=lambda: [])
    with redirect_stdout(io.StringIO()):
      app.watch()
    self.assertEqual([step for _, step in switched], ["+1"])
    self.assertGreaterEqual(switched[0][0], 106.85)

  def test_camera_stall_while_centered_requires_a_new_neutral_hold(self):
    app = live.Live(live.DEFAULTS, self.desktop, live.State())
    for i in range(30):
      app.feed(Sample(i / 10, roll=3, yaw=0))
    self.assertTrue(app.tilt.centered)
    for i in range(25):
      app.feed(Sample(15 + i / 10, roll=25, yaw=0))
    self.assertEqual(app.switches, 0)
    self.assertEqual(app.tilt.neutral, 3)
    for i in range(25):
      app.feed(Sample(18 + i / 10, roll=3 if i < 10 else 25, yaw=0))
    self.desktop.switch.assert_called_once_with("+1")

  def test_either_fist_can_grab_after_two_palms(self):
    for which in (0, 1):
      with self.subTest(which=which), redirect_stdout(io.StringIO()):
        carry = Mock(held=None, sides=None)
        app = live.Live(live.DEFAULTS | dict(grab=True, stretch=True), self.desktop, live.State(), carry=lambda d: carry)
        carry.around.return_value = carry.target.return_value = [0, 0, 100, 100]
        for i in range(32):
          a, b = (i < 16 or which != 0), (i < 16 or which != 1)
          app.feed(Sample(i / 20, hand_x=.2, hand_y=.4, hand_size=.1, palm=a, reach=2 if a else .8,
                          other=(.7, .4, .1, b, 2 if b else .8)))
        self.assertTrue(app.grab.holding)
        self.assertEqual(app.grabs, 1)
        carry.lift.assert_called_once()

  def test_check_does_not_pass_a_missing_hand(self):
    camera = SimpleNamespace(name="Fixture", size=(800, 600), rate=30, promised=30, dim=False, exposure="auto")
    output = io.StringIO()
    with patch.object(cameras, "connected", return_value=[self.lens]), \
         patch.object(check, "timed", return_value=([Sample(1, roll=0, light=100)], 30, 24)), redirect_stdout(output):
      self.assertEqual(check.run("auto", lambda w: nullcontext(camera)), 0)
    self.assertIn("No hand was seen", output.getvalue())
    self.assertNotIn("Looks good", output.getvalue())

  def diagnostic(self, *args, interrupted=False, samples=None):
    face, hand = args[:2] != ("watch", "swipe"), args[0] == "test" or args[1] == "swipe"
    if samples is None:
      samples = [Sample(100 + i / 10, roll=0 if face else None, yaw=0 if face else None, light=160) for i in range(4000)]
    camera = Mock(name="fixture", rate=30, face=face, hand=hand)
    camera.name = "Fixture"
    camera.samples.return_value = iter(samples)
    display = MagicMock()
    if interrupted:
      display.paint.side_effect = window.Closed
    with patch.object(sys, "argv", ["omakinesis", *args]), patch.object(cli, "RUNS", self.base / "runs"), \
         patch.object(live, "Hyprland", return_value=self.desktop), patch("signal.signal"), \
         patch("subprocess.run"), patch.object(cli, "protected_camera", return_value=nullcontext(camera)) as guarded, \
         patch.object(window, "Window", return_value=display), redirect_stdout(io.StringIO()):
      self.assertEqual(cli.main(), 0)
      guarded.assert_called_once_with(self.desktop, "auto", face=face, hand=hand, two_hands=False)
    display.close.assert_called_once()
    self.assertEqual(track.read_json(live.State().path)["phase"], "off")
    return display.paint.call_args_list

  def test_watch_is_unrecorded_even_on_window_close(self):
    self.diagnostic("watch", "tilt", "--seconds", "1")
    self.diagnostic("watch", "turn", interrupted=True)
    self.assertFalse((self.base / "runs").exists())

  def test_swipe_watch_works_without_a_face_for_the_requested_duration(self):
    calls = self.diagnostic("watch", "swipe", "--seconds", "3")
    self.assertTrue(31 <= len(calls) <= 33)
    self.assertTrue(all(call.kwargs["kind"] == "swipe" for call in calls))

  def test_free_tilt_shows_reversed_workspace_direction(self):
    live.settings_path().parent.mkdir()
    live.settings_path().write_text('{"reverse": true}')
    samples = [Sample(100 + i / 20, roll=0 if i < 90 else 25, yaw=0, light=100) for i in range(200)]
    calls = self.diagnostic("watch", "tilt", "--seconds", "4", samples=samples)
    self.assertIn("Would switch left", [call.kwargs.get("line") for call in calls])

  def test_guided_recording_uses_live_thresholds_and_replays(self):
    live.settings_path().parent.mkdir()
    live.settings_path().write_text('{"hold": 1.1, "angle": 21}')
    self.diagnostic("test", "--count", "1", "--natural", "1")
    log, = (self.base / "runs").glob("*.jsonl")
    self.assertEqual(log.stat().st_mode & 0o777, 0o600)
    self.assertEqual(log.parent.stat().st_mode & 0o777, 0o700)
    notes = [json.loads(line)["note"] for line in log.read_text().splitlines() if '"note"' in line]
    self.assertEqual((notes[0]["hold"], notes[0]["angle"]), (1.1, 21))
    self.assertIn("result", notes[-1])
    replay = Path(__file__).parent / "evidence" / "replay.py"
    result = subprocess.run([sys.executable, str(replay), str(log)], capture_output=True, text=True, timeout=10)
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn("hold 1.1", result.stdout)
    self.assertIn("asked tilts that switched 0", result.stdout)


if __name__ == "__main__":
  unittest.main()
