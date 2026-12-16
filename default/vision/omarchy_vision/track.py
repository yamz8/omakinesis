"""Read the camera and measure the head and hand. Frames stay in memory and are never written."""

import json
import math
import os
from pathlib import Path
import signal
import subprocess
import threading
import time

from .decide import Sample

MODELS = Path(__file__).resolve().parents[3] / "models"
RIGHT_EYE, LEFT_EYE = 33, 263  # outer corners, the person's own right and left


def eye_roll(right, left, width, height) -> float:
  """Degrees of head tilt from the eye corners in an unmirrored image, positive to the person's right."""
  return math.degrees(math.atan2((right.y - left.y) * height, (left.x - right.x) * width))


def matrix_yaw(m) -> float:
  return math.degrees(math.atan2(m[0][2], m[2][2]))


def hand_shape(points) -> tuple[float, float]:
  """How closed a hand is, from its landmarks in space, so that turning the hand changes little."""
  def far(a, b):
    return math.dist((points[a].x, points[a].y, points[a].z), (points[b].x, points[b].y, points[b].z))
  palm = far(0, 9) or 1e-6
  return far(4, 8) / palm, sum(far(0, tip) for tip in (8, 12, 16, 20)) / 4 / palm


# In a dim room the webcam lengthens its exposure and drops to 5 or 10 pictures a second, too slow to follow a
# movement. A short exposure at full gain keeps 30, and the dark picture is brightened before it is measured.
SLOW = 20
VERY_DARK = 9
BRIGHT = 90
FAST_EXPOSURE = {"auto_exposure": 1, "exposure_time_absolute": 300, "gain": 8}


def camera_controls(device, names) -> dict[str, str]:
  done = subprocess.run(["v4l2-ctl", "-d", device, "--get-ctrl", ",".join(names)], capture_output=True, text=True)
  return {k: v.split()[0] for k, _, v in (line.partition(": ") for line in done.stdout.splitlines()) if v}


def set_camera_controls(device, values) -> None:
  # One at a time: the exposure time and gain are refused while the exposure is automatic.
  for name, value in values.items():
    subprocess.run(["v4l2-ctl", "-d", device, "--set-ctrl", f"{name}={value}"], capture_output=True)


class Measure:
  """Finds the face and hand in one picture. The camera and the recorded test data both go through here."""

  def __init__(self, face=True, hand=True):
    import cv2
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision

    self.cv2, self.mp, self.last_ms = cv2, mp, -1
    self.face = self.hand = None
    self.recent = []
    self.picture, self.eyes, self.palm_at = None, None, None  # what the window draws, mirrored
    video = vision.RunningMode.VIDEO
    if face:
      self.face = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(MODELS / "face_landmarker.task")),
        running_mode=video, output_facial_transformation_matrixes=True))
    if hand:
      self.hand = vision.GestureRecognizer.create_from_options(vision.GestureRecognizerOptions(
        base_options=BaseOptions(model_asset_path=str(MODELS / "gesture_recognizer.task")), running_mode=video))

  def brighten(self, frame, light):
    """Stretch a dark picture. Only when it is very dark, average three first: that calms the noise which hides
    the hand, but also smears a fast one."""
    import numpy as np
    self.recent = [*self.recent[-2:], frame] if light < VERY_DARK else [frame]
    # The sum keeps the steps between dark shades that an average in whole numbers would lose.
    total = np.zeros(frame.shape, np.uint16)
    for one in self.recent:
      total = self.cv2.add(total, one, dtype=self.cv2.CV_16U)
    total = self.cv2.GaussianBlur(total, (5, 5), 0)
    white = max(8.0 * len(self.recent), float(np.percentile(total[::4, ::4], 97)))
    table = (np.clip(np.arange(766) / white, 0, 1) ** 0.7 * 235).astype(np.uint8)
    return table[total]

  def sample(self, frame, t, dim=False, face=True, hand=True) -> Sample:
    light = float(frame[::8, ::8].mean())
    if dim:
      frame = self.brighten(frame, light)
    ms = self.last_ms = max(self.last_ms + 1, int(t * 1000))
    image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=self.cv2.cvtColor(frame, self.cv2.COLOR_BGR2RGB))
    s = Sample(t=t, light=light)
    self.picture, self.eyes, self.palm_at = frame, None, None
    if self.face and face:
      r = self.face.detect_for_video(image, ms)
      if r.face_landmarks:
        points = r.face_landmarks[0]
        s.roll = eye_roll(points[RIGHT_EYE], points[LEFT_EYE], frame.shape[1], frame.shape[0])
        s.yaw = matrix_yaw(r.facial_transformation_matrixes[0])
        self.eyes = [(1 - points[i].x, points[i].y) for i in (LEFT_EYE, RIGHT_EYE)]
    if self.hand and hand:
      r = self.hand.recognize_for_video(image, ms)
      if r.hand_landmarks:
        s.hand_x = 1 - r.hand_landmarks[0][9].x  # middle knuckle, mirrored to the person's side
        self.palm_at = (s.hand_x, r.hand_landmarks[0][9].y)
        s.hand_y = self.palm_at[1] * frame.shape[0] / frame.shape[1]
        s.hand = r.handedness[0][0].category_name
        s.pose = r.gestures[0][0].category_name if r.gestures else ""
        s.palm = s.pose == "Open_Palm"
        s.pinch, s.reach = hand_shape(r.hand_world_landmarks[0])
    return s

  def close(self):
    for model in (self.face, self.hand):
      if model:
        model.close()


def runtime_folder() -> Path:
  folder = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "omarchy-vision"
  folder.mkdir(mode=0o700, exist_ok=True)
  return folder


def saved_controls(device) -> Path:
  """Where the camera's own settings wait while ours are in use, so that a crash can't lose them."""
  return runtime_folder() / f"{Path(device).name}.json"


def restore_controls(device) -> None:
  saved = saved_controls(device)
  if saved.exists():
    set_camera_controls(device, json.loads(saved.read_text()))
    saved.unlink()


class Camera:
  def __init__(self, device="/dev/video0", face=True, hand=True):
    # MediaPipe's native code logs to stderr whatever its log level, over whatever is on the screen.
    self.stderr = os.dup(2)
    self.cap, self.measure, self.device, self.dim = None, None, device, False
    self.pictures = 0
    self.face = self.hand = True  # what to look for in the next picture; each costs about 30 ms
    try:
      quiet = os.open(os.devnull, os.O_WRONLY)
      os.dup2(quiet, 2)
      os.close(quiet)
      self._open(device, face, hand)
    except BaseException:
      self.close()
      raise

  def _open(self, device, face, hand):
    import cv2

    self._restore()  # left behind when an earlier run was killed
    self.measure = Measure(face, hand)
    self.cap = cv2.VideoCapture(device, cv2.CAP_V4L2)
    if not self.cap.isOpened():
      raise RuntimeError(f"Could not open the camera {device}. Another app may be using it.")
    self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    self._light(5)
    began = time.monotonic()
    self._light(6)
    if 6 / (time.monotonic() - began) < SLOW:
      self._go_fast()

  def _light(self, count) -> float:
    """Read some pictures and return how bright the last one is."""
    light = None
    for _ in range(count):
      ok, frame = self.cap.read()
      light = float(frame[::8, ::8].mean()) if ok else light
    if light is None:
      raise RuntimeError("The camera is not sending pictures.")
    return light

  def _go_fast(self):
    own = camera_controls(self.device, FAST_EXPOSURE)
    if len(own) < len(FAST_EXPOSURE):
      return
    # Automatic exposure goes back last, since it locks the other two.
    own = {k: own[k] for k in ("exposure_time_absolute", "gain", "auto_exposure")}
    saved_controls(self.device).write_text(json.dumps(own))
    set_camera_controls(self.device, FAST_EXPOSURE)
    # Automatic exposure hides how dark a room is. If it is bright after all, the pictures were slow for another reason.
    self.dim = self._light(8) < BRIGHT
    if not self.dim:
      self._restore()

  def _restore(self):
    restore_controls(self.device)

  def samples(self, skip=lambda: False):
    """Measures each picture, except those that skip() says to let pass."""
    misses, bright_since = 0, None
    while True:
      if skip() and self.cap.grab():
        self.pictures += 1
        misses = 0
        continue
      ok, frame = self.cap.read()
      if ok:
        self.pictures += 1
        misses, now = 0, time.monotonic()
        s = self.measure.sample(frame, now, self.dim, self.face, self.hand)
        if self.dim:
          # Someone turned on a light.
          bright_since = (bright_since or now) if s.light > BRIGHT else None
          if bright_since and now - bright_since > 1:
            self._restore()
            self.dim = False
        yield s
      else:
        misses += 1
        if misses > 30:
          raise RuntimeError("The camera stopped sending pictures.")

  def close(self):
    """Every step runs, whatever happens to the others, and a second Ctrl+C can't stop it halfway."""
    main = threading.current_thread() is threading.main_thread()
    before = {n: signal.signal(n, signal.SIG_IGN) for n in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)} if main else {}
    cap, measure, stderr = self.cap, self.measure, self.stderr
    self.cap = self.measure = self.stderr = None
    try:
      for step in (self._restore, cap and cap.release, measure and measure.close):
        try:
          if step:
            step()
        except Exception as error:
          if stderr is not None:
            os.write(stderr, f"omarchy-vision: {error}\n".encode())
    finally:
      if stderr is not None:
        os.dup2(stderr, 2)
        os.close(stderr)
      for n, handler in before.items():
        signal.signal(n, handler)

  def __enter__(self):
    return self

  def __exit__(self, *_):
    self.close()
