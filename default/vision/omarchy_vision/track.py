"""Read the camera and measure the head and hand. Frames stay in memory and are never written."""

import math
import os
from pathlib import Path
import subprocess
import time

from .decide import Sample

MODELS = Path(__file__).resolve().parents[3] / "models"
RIGHT_EYE, LEFT_EYE = 33, 263  # outer corners, the person's own right and left


def eye_roll(right, left, width, height) -> float:
  """Degrees of head tilt from the eye corners in an unmirrored image, positive to the person's right."""
  return math.degrees(math.atan2((right.y - left.y) * height, (left.x - right.x) * width))


def matrix_yaw(m) -> float:
  return math.degrees(math.atan2(m[0][2], m[2][2]))


# In a dim room the webcam lengthens its exposure and drops to 5 or 10 pictures a second, too slow to follow a
# movement. A short exposure at full gain keeps 30, and the dark picture is brightened before it is measured.
SLOW = 20
VERY_DARK = 9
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

  def sample(self, frame, t, dim=False) -> Sample:
    light = float(frame[::8, ::8].mean())
    if dim:
      frame = self.brighten(frame, light)
    ms = self.last_ms = max(self.last_ms + 1, int(t * 1000))
    image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=self.cv2.cvtColor(frame, self.cv2.COLOR_BGR2RGB))
    s = Sample(t=t, light=light)
    self.picture, self.eyes, self.palm_at = frame, None, None
    if self.face:
      r = self.face.detect_for_video(image, ms)
      if r.face_landmarks:
        points = r.face_landmarks[0]
        s.roll = eye_roll(points[RIGHT_EYE], points[LEFT_EYE], frame.shape[1], frame.shape[0])
        s.yaw = matrix_yaw(r.facial_transformation_matrixes[0])
        self.eyes = [(1 - points[i].x, points[i].y) for i in (LEFT_EYE, RIGHT_EYE)]
    if self.hand:
      r = self.hand.recognize_for_video(image, ms)
      if r.hand_landmarks:
        s.hand_x = 1 - r.hand_landmarks[0][9].x  # middle knuckle, mirrored to the person's side
        self.palm_at = (s.hand_x, r.hand_landmarks[0][9].y)
        s.hand = r.handedness[0][0].category_name
        s.palm = bool(r.gestures) and r.gestures[0][0].category_name == "Open_Palm"
    return s

  def close(self):
    for model in (self.face, self.hand):
      if model:
        model.close()


class Camera:
  def __init__(self, device="/dev/video0", face=True, hand=True):
    # MediaPipe's native code logs to stderr whatever its log level, over whatever is on the screen.
    self.stderr = os.dup(2)
    quiet = os.open(os.devnull, os.O_WRONLY)
    os.dup2(quiet, 2)
    os.close(quiet)
    self.cap, self.measure, self.device, self.restore = None, None, device, {}
    try:
      self._open(device, face, hand)
    except BaseException:
      self.close()
      raise

  def _open(self, device, face, hand):
    import cv2

    self.measure = Measure(face, hand)
    self.cap = cv2.VideoCapture(device, cv2.CAP_V4L2)
    if not self.cap.isOpened():
      raise RuntimeError(f"Could not open the camera {device}. Another app may be using it.")
    self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    for _ in range(5):
      self.cap.read()
    began = time.monotonic()
    for _ in range(6):
      self.cap.read()
    self.dim = 6 / (time.monotonic() - began) < SLOW
    if self.dim:
      saved = camera_controls(device, FAST_EXPOSURE)
      if len(saved) == len(FAST_EXPOSURE):
        # Automatic exposure goes back last, since it locks the other two.
        self.restore = {k: saved[k] for k in ("exposure_time_absolute", "gain", "auto_exposure")}
        set_camera_controls(device, FAST_EXPOSURE)
      else:
        self.dim = False

  def samples(self):
    misses = 0
    while True:
      ok, frame = self.cap.read()
      if ok:
        misses = 0
        yield self.measure.sample(frame, time.monotonic(), self.dim)
      else:
        misses += 1
        if misses > 30:
          raise RuntimeError("The camera stopped sending pictures.")

  def close(self):
    if self.restore:
      set_camera_controls(self.device, self.restore)
      self.restore = {}
    if self.cap:
      self.cap.release()
    if self.measure:
      self.measure.close()
      self.measure = None
    if self.stderr is not None:
      os.dup2(self.stderr, 2)
      os.close(self.stderr)
      self.stderr = None

  def __enter__(self):
    return self

  def __exit__(self, *_):
    self.close()
