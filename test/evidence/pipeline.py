"""Run the installed models against simulated camera frames, with a virtual clock and desktop.

From the project root run bin/omakinesis python test/evidence/pipeline.py [portrait.jpg]
"""
import argparse
import contextlib
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

from measure import Scene
from omakinesis import cameras, live, track, window


def check_display():
  """The mirrored diagnostic view keeps every corner and the landmark coordinates."""
  for width, height in ((640, 480), (1280, 720), (1280, 480)):
    picture = np.full((height, width, 3), 64, dtype=np.uint8)
    picture[:8, :8], picture[-8:, -8:] = 100, 200
    m = SimpleNamespace(picture=picture, eyes=None)
    view = window.Window(m, show=False)
    for footer in ("", "1 of 6"):
      image = view.paint(None, footer=footer)
      x, y = view.place((0, 0))
      right, bottom = view.place((1, 1))
      assert image[y, right, 0] == 100 and image[bottom, x, 0] == 200
      assert abs((right - x + 1) - (bottom - y + 1) * width / height) < 2
    view.close()


def check_brightening():
  """The native 16-bit lookup must match the original tone curve, even at 3 × 255."""
  rng = np.random.default_rng(37)
  measure = track.Measure(face=False, hand=False)
  frames = []
  for light in (30, 7, 5, 6, 25):
    frame = rng.integers(0, 2 * light, (96, 128, 3), dtype=np.uint8)
    frame[:8, :8] = 255
    frames = frames[-2:] + [frame] if light < track.VERY_DARK else [frame]
    total = cv2.GaussianBlur(np.sum(frames, axis=0, dtype=np.uint16), (5, 5), 0)
    white = max(8.0 * len(frames), float(np.percentile(total[::4, ::4], 97)))
    expected = (np.clip(total / white, 0, 1) ** 0.7 * 235).astype(np.uint8)
    np.testing.assert_array_equal(measure.brighten(frame, light), expected)
  measure.close()


def trial(path, brightness):
  # Use deterministic frames so the camera can genuinely enter its motion-saving mode.
  scene = Scene(path, np.random.default_rng(1))
  frames = {angle: scene.frame(angle, light=brightness) for angle in (-24, 0, 24)}
  fps = 30
  now, actions = [100.0], []
  rate = 1 / fps

  class Fixture:
    def __init__(self, device, *_):
      assert device == "fixture"
      self.index = 0
      self.open = True

    def isOpened(self): return self.open
    def set(self, *_): return True
    def release(self): self.open = False

    def grab(self):
      if self.index >= len(sequence):
        raise KeyboardInterrupt  # exercise the normal stop and restore path
      self.index += 1
      now[0] += rate
      return True

    def retrieve(self):
      return True, frames[sequence[self.index - 1]]

    def read(self):
      return self.grab(), self.retrieve()[1]

  sequence, expected, cancelled = [0] * (7 * fps), [], []
  for i in range(30):
    side = 24 if i % 2 == 0 else -24
    short = i % 3 == 2
    start = 100 + len(sequence) / fps
    if short:
      cancelled.append(start)
    else:
      expected.append((start, "+1" if side > 0 else "-1"))
    sequence += [side] * (6 if short else 42) + [0] * 60

  seen = cameras.Found("fixture", "Fixture", "test", True, frozenset(["MJPG"]))
  desk = SimpleNamespace(locked=lambda: False, shown=lambda: True,
                         switch=lambda side: actions.append((now[0], side)))
  with (tempfile.TemporaryDirectory() as scratch, patch.dict(os.environ, XDG_RUNTIME_DIR=scratch),
        patch.object(cv2, "VideoCapture", Fixture), patch.object(track, "time", SimpleNamespace(monotonic=lambda: now[0])),
        patch.object(cameras, "connected", return_value=[seen]), patch.object(cameras, "controls", return_value={}),
        patch.object(cameras, "modes", return_value=[("MJPG", 640, 480, fps)]),
        patch.object(cameras, "set_controls", side_effect=AssertionError("unexpected camera write"))):
    app = live.Live(live.DEFAULTS, desk, live.State(), camera=track.Camera,
                    clock=lambda: now[0], plugged=lambda: [])
    with contextlib.redirect_stdout(sys.stderr), contextlib.suppress(KeyboardInterrupt):
      app.run()
    assert now[0] >= 100 + len(sequence) / fps - rate, "stream did not complete"
  correct = [(begin, side) for begin, side in expected if any(
    .8 <= t - begin < 1.8 and actual == side for t, actual in actions)]
  early = sum(any(0 <= t - begin < 2 for t, _ in actions) for begin in cancelled)
  print(f"Brightness {brightness:.0%}: {len(correct)}/{len(expected)} intended, "
        f"{early}/{len(cancelled)} short tilts fired, {len(actions)-len(correct)} unexpected", flush=True)
  if len(correct) != len(expected) or len(actions) != len(correct) or early:
    raise AssertionError(f"Unexpected actions: {actions}")


if __name__ == "__main__":
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("portrait", type=Path, nargs="?")
  args = parser.parse_args()
  if not args.portrait:
    from matplotlib import get_data_path
    args.portrait = Path(get_data_path()) / "sample_data/grace_hopper.jpg"
  if not args.portrait.is_file():
    parser.error("Supply a test portrait with a single visible face.")
  cv2.setNumThreads(1)
  check_display()
  check_brightening()
  for light in (1., .1):
    trial(args.portrait, light)
