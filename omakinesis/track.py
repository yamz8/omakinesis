"""Read the camera and measure the head and hand. Frames stay in memory and are never written."""

import json
import math
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import threading
import time

from . import cameras
from .decide import Sample

# Seconds that OpenCV waits for a picture, 10 by itself. It has to be known before OpenCV is loaded.
os.environ.setdefault("OPENCV_VIDEOIO_V4L_SELECT_TIMEOUT", "3")

# Outside this folder, because Omarchy wants no links in a plugin and Python's own environments are full of them.
MODELS = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "omakinesis/models"
# What someone asked to be written down, as numbers. Not in this folder either: Omarchy loads a plugin again whenever a
# file in it changes.
RUNS = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "omakinesis"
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


# In a dim room a webcam lengthens its exposure and drops to 5 or 10 pictures a second, too slow to follow a
# movement. Then the exposure is set by hand to what still fits in one picture, and the gain is raised as far as
# this camera needs. If that is still dark, the picture is brightened before it is measured.
SLOW = 0.66      # of the rate the camera promised
BLACK = 4        # a closed lid or a covered lens: nothing to adjust to
VERY_DARK = 9
BRIGHT = 90
DIM = 60          # below this the picture is brightened before it is measured
GLARING = 215
MAINS = (100, 83.33)  # half a wave of 50 and 60 Hz lamps, in the camera's unit of 1/10000 s
RESTORE = ("exposure_time_absolute", "gain", "auto_exposure", "exposure_dynamic_framerate")  # automatic locks the first two


def on_a_network(proc=Path("/proc/net")) -> bool:
  """Whether anything could be sent from here."""
  try:
    routes = (proc / "route").read_text().splitlines()
    ipv6 = (proc / "ipv6_route").read_text().splitlines()
  except OSError:
    return True  # Cannot establish isolation.
  # An empty namespace can have either no IPv4 lines or just a header.
  return (any(line.split()[:1] != ["Iface"] for line in routes) or
          any(line.split()[-1:] != ["lo"] for line in ipv6))


class Measure:
  """Finds the face and hand in one picture. The camera and the recorded test data both go through here."""

  def __init__(self, face=True, hand=True, two_hands=True):
    if on_a_network():
      raise RuntimeError("The camera software only runs without a network. Start it with the omakinesis command.")
    import cv2
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision

    self.cv2, self.mp, self.last_ms = cv2, mp, -1
    self.face = self.hand = self.both = None
    self.recent, self.last_hand = [], None
    self.lines = []  # the 21 points of each hand, mirrored, for the practice to draw
    self.picture, self.eyes, self.palm_at = None, None, None  # what the window draws, mirrored
    video = vision.RunningMode.VIDEO
    def recognizer(n):
      return vision.GestureRecognizer.create_from_options(vision.GestureRecognizerOptions(
        base_options=BaseOptions(model_asset_path=str(MODELS / "gesture_recognizer.task")), running_mode=video, num_hands=n))
    try:
      if face:
        self.face = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
          base_options=BaseOptions(model_asset_path=str(MODELS / "face_landmarker.task")),
          running_mode=video, output_facial_transformation_matrixes=True))
      if hand:
        # Two-hand searches are slower. Only load that extra model for modes
        # that can stretch a window, before the first gesture begins.
        self.hand = recognizer(1)
        if two_hands:
          self.both = recognizer(2)
    except BaseException:
      self.close()
      raise

  def brighten(self, frame, light):
    """Stretch a dark picture. Only when it is very dark, average three first: that calms the noise which hides
    the hand, but also smears a fast one."""
    import numpy as np
    self.recent = [*self.recent[-2:], frame] if light < VERY_DARK else [frame]
    # The sum keeps the steps between dark shades that an average in whole numbers would lose.
    total = self.recent[0].astype(np.uint16)
    for one in self.recent[1:]:
      total += one
    total = self.cv2.GaussianBlur(total, (5, 5), 0)
    white = max(8.0 * len(self.recent), float(np.percentile(total[::4, ::4], 97)))
    # OpenCV's native lookup expects one entry per uint16 value. At most
    # three 8-bit frames contribute, so only 0..765 need a tone curve.
    table = np.zeros(65536, np.uint8)
    table[:766] = np.clip(np.arange(766) / white, 0, 1) ** 0.7 * 235
    return self.cv2.LUT(total, table)

  def sample(self, frame, t, dim=False, face=True, hand=True, hands=1) -> Sample:
    light = float(frame[::8, ::8].mean())
    if dim:
      frame = self.brighten(frame, light)
    else:
      self.recent.clear()
    ms = self.last_ms = max(self.last_ms + 1, int(t * 1000))
    image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=self.cv2.cvtColor(frame, self.cv2.COLOR_BGR2RGB))
    s = Sample(t=t, light=light)
    self.picture, self.eyes, self.palm_at, self.lines = frame, None, None, []
    if self.face and face:
      r = self.face.detect_for_video(image, ms)
      if r.face_landmarks:
        points = r.face_landmarks[0]
        s.roll = eye_roll(points[RIGHT_EYE], points[LEFT_EYE], frame.shape[1], frame.shape[0])
        s.yaw = matrix_yaw(r.facial_transformation_matrixes[0])
        self.eyes = [(1 - points[i].x, points[i].y) for i in (LEFT_EYE, RIGHT_EYE)]
    if self.hand and hand:
      r = (self.both if hands == 2 else self.hand).recognize_for_video(image, ms)
      tall = frame.shape[0] / frame.shape[1]
      def at(i):  # middle knuckle, mirrored to the person's side
        return 1 - r.hand_landmarks[i][9].x, r.hand_landmarks[i][9].y * tall
      def size(i):
        wrist, knuckle = r.hand_landmarks[i][0], r.hand_landmarks[i][9]
        return math.hypot(wrist.x - knuckle.x, (wrist.y - knuckle.y) * tall)
      def pose(i):
        return r.gestures[i][0].category_name if len(r.gestures) > i and r.gestures[i] else ""
      # The order of two hands can change from one picture to the next, so the one that was followed stays first.
      order = sorted(range(len(r.hand_landmarks)), key=lambda i: math.dist(at(i), self.last_hand) if self.last_hand else i)
      self.lines = [[(1 - p.x, p.y * tall) for p in r.hand_landmarks[i]] for i in order]
      if order:
        i = order[0]
        s.hand_x, s.hand_y = self.last_hand = at(i)
        self.palm_at = (s.hand_x, r.hand_landmarks[i][9].y)
        s.hand, s.pose, s.hand_size = r.handedness[i][0].category_name, pose(i), size(i)
        s.palm = s.pose == "Open_Palm"
        s.pinch, s.reach = hand_shape(r.hand_world_landmarks[i])
      else:
        self.last_hand = None
      if len(order) > 1:
        i = order[1]
        s.other = (*at(i), size(i), pose(i) == "Open_Palm", hand_shape(r.hand_world_landmarks[i])[1])
    return s

  def close(self):
    for model in (self.face, self.hand, self.both):
      if model:
        model.close()


def runtime_folder() -> Path:
  folder = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "omakinesis"
  folder.mkdir(mode=0o700, exist_ok=True)
  return folder


def write_json(path, value, *, indent=None) -> None:
  """Replaced in one step, so that being killed halfway never leaves half a file."""
  with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as f:
    new = Path(f.name)
    try:
      json.dump(value, f, indent=indent, allow_nan=False)
      f.write("\n")
      f.flush()
      new.replace(path)
    finally:
      new.unlink(missing_ok=True)


def read_json(path):
  """What was written there, or None. A file that can't be read must not stop every later start."""
  try:
    return json.loads(path.read_text())
  except (OSError, ValueError):
    return None


class Movement:
  """Whether anything moved since the picture that was measured last. Looking costs a tenth of measuring."""
  LONGEST = 1.0  # seconds between two measured pictures when nothing moves
  AWAKE = 1.5    # seconds that every picture counts after something did
  PARTS = 10     # of the 32x24 parts of the picture, that have to change; a small hand covers twenty
  LEAST = 0.3    # of the brightness, that each of them changes

  def __init__(self):
    self.last, self.at, self.until = None, 0.0, 0.0

  def since(self, frame, now) -> bool:
    import cv2
    import numpy as np
    # The average of many points hardly shows the noise of the camera.
    small = cv2.resize(frame, (32, 24), interpolation=cv2.INTER_AREA).astype(np.float32).mean(axis=2)
    if self.last is None or np.partition(np.abs(small - self.last), -self.PARTS, axis=None)[-self.PARTS] > max(1.5, self.LEAST * float(small.mean())):
      self.until = now + self.AWAKE
    if now < self.until or now - self.at >= self.LONGEST:
      self.last, self.at = small, now
      return True
    return False


def saved_controls(key) -> Path:
  """Where a camera's own settings wait while ours are in use, so that a crash can't lose them."""
  return runtime_folder() / f"{key}.controls.json"


def _restore_device(device, values):
  # A replug or partial restore can leave exposure automatic again. The
  # camera then refuses the exposure time and gain that _settle changed.
  if {"auto_exposure", "exposure_time_absolute"} <= values.keys():
    values = {name: values[name] for name in RESTORE if name in values}
    mode = cameras.controls(device).get("auto_exposure", {}).get("value")
    if mode is not None and mode != 1:
      try:
        cameras.set_controls(device, {"auto_exposure": 1})
      finally:
        # Even a timed-out mode switch may have reached the camera.
        cameras.set_controls(device, values)
      return
  cameras.set_controls(device, values)


def restore_controls(found=None) -> None:
  """Every camera gets back what was saved for it, whatever /dev/video number it has by now."""
  waiting = list(runtime_folder().glob("*.controls.json"))
  if waiting and found is None:
    found = cameras.connected()
  failures = []
  for saved in waiting:
    values = read_json(saved)
    if not isinstance(values, dict) or not values:
      saved.unlink(missing_ok=True)
      continue
    for camera in found:
      if camera.usable and saved == saved_controls(camera.key):
        try:
          _restore_device(camera.device, values)
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
          failures.append(str(error))
        else:
          saved.unlink(missing_ok=True)
        break
    # A disconnected or busy camera keeps its record until the same device returns.
  if failures:
    raise RuntimeError("Could not restore camera controls. Will retry. " + " ".join(failures))


class Camera:
  def __init__(self, wanted="auto", face=True, hand=True, guard=lambda: None, two_hands=True):
    self.guard = guard
    # MediaPipe's native code logs to stderr whatever its log level, over whatever is on the screen.
    self.stderr = os.dup(2)
    self.cap, self.measure, self.device, self.dim = None, None, "", False
    self.name, self.key, self.exposure = "", "", "automatic"
    self.promised = self.rate = 30.0
    self.pictures = 0
    self.face, self.hand = face, hand
    self.hands = 1
    self.resting = False  # nothing is going on: only pictures in which something moved are measured
    self.movement = Movement()
    self._kept = {}
    try:
      quiet = os.open(os.devnull, os.O_WRONLY)
      os.dup2(quiet, 2)
      os.close(quiet)
      self._open(wanted, face, hand, two_hands)
    except BaseException:
      self.close()
      raise

  def _open(self, wanted, face, hand, two_hands):
    import cv2

    found = cameras.connected()
    restore_controls(found)  # left behind when an earlier run was killed
    chosen = cameras.choose(found, wanted)
    self.device, self.name, self.key = chosen.device, chosen.name, chosen.key
    fourcc, width, height, self.promised = cameras.best_mode(cameras.modes(self.device)) or ("MJPG", 640, 480, 30.0)
    self.size = (width, height)
    self.measure = Measure(face, hand, two_hands)
    for _ in range(3):
      self.guard()
      self.cap = cv2.VideoCapture(self.device, cv2.CAP_V4L2)
      if not self.cap.isOpened():
        raise RuntimeError(f"Could not open the camera {self.name}. Another app may be using it.")
      self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*fourcc))
      self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
      self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
      self.cap.set(cv2.CAP_PROP_FPS, self.promised)
      if self.cap.grab():
        break
      # A webcam can open and then never send a picture: a Logitech C505 did in 4 of 15 tries. Opening it again helps.
      self.cap.release()
    else:
      raise RuntimeError(f"The camera {self.name} is not sending pictures.")
    self._settle()

  def _pace(self, count) -> tuple[float, float]:
    """Read some pictures. Returns how many arrive in a second and how bright they are."""
    began, lights = time.monotonic(), []
    for _ in range(count):
      self.guard()
      ok, frame = self.cap.read()
      if ok:
        lights.append(float(frame[::8, ::8].mean()))
    if not lights:
      raise RuntimeError("The camera is not sending pictures.")
    self._flicker = (max(lights) - min(lights)) / (sum(lights) / len(lights) + 1)
    return len(lights) / max(1e-6, time.monotonic() - began), lights[-1]

  def _set(self, **values):
    """Change the camera's controls, after writing down what they were."""
    # The gain search can try many settings, all with the same original value.
    if not values.keys() <= self._kept.keys():
      kept = self._kept | {name: self._own[name]["value"] for name in values}
      write_json(saved_controls(self.key), {name: kept[name] for name in RESTORE if name in kept})
      self._kept = kept
    cameras.set_controls(self.device, values)

  def _settle(self):
    """The camera's automatic exposure where it keeps up, and one set by hand from this camera's own ranges
    where it does not."""
    own = self._own = cameras.controls(self.device)
    if own.get("exposure_dynamic_framerate", {}).get("value") == 1:
      # This lets a camera send fewer pictures in order to expose each for longer.
      self._set(exposure_dynamic_framerate=0)
    self._pace(5)
    self.rate, self.light = self._pace(8)
    self.dim = BLACK <= self.light < DIM
    if self.light < BLACK or self.rate >= SLOW * self.promised or not {"auto_exposure", "exposure_time_absolute"} <= own.keys():
      return
    before, period, limits = self.rate, 10000 / self.promised, own["exposure_time_absolute"]
    # As long as fits in one picture, and a whole number of lamp flickers, or the brightness wobbles. Which
    # mains the room has is not known, so both are tried.
    lengths = {int(min(max(int(period / half) * half or period * 0.9, limits.get("min", 1)), limits.get("max", period))) for half in MAINS}
    self._set(auto_exposure=1)
    tried = []
    for length in sorted(lengths):
      self._set(exposure_time_absolute=length)
      self._pace(3)
      self._pace(6)
      tried.append((self._flicker, length))
    length = min(tried)[1]
    self._set(exposure_time_absolute=length)
    gain = own.get("gain", {})
    if "max" in gain:
      # Each camera counts gain in its own way, so the lowest that is bright enough is searched for.
      low, high = gain["min"], gain["max"]
      while low < high:
        middle = (low + high) // 2
        self._set(gain=middle)
        self._pace(2)
        if self._pace(2)[1] < BRIGHT + 10:
          low = middle + 1
        else:
          high = middle
      self._set(gain=low)
    self._pace(3)
    self.rate, self.light = self._pace(8)
    if self.rate < before * 1.2:
      # The pictures were slow for another reason, such as a busy computer.
      self._automatic()
    else:
      self.dim, self.exposure = self.light < BRIGHT, f"{length / 10:.0f} ms, set by hand"

  def _automatic(self):
    self._restore()
    self.exposure = "automatic"
    if self._own.get("exposure_dynamic_framerate", {}).get("value") == 1:
      self._set(exposure_dynamic_framerate=0)

  @property
  def by_hand(self) -> bool:
    return "auto_exposure" in self._kept

  def _restore(self):
    self._kept = {}
    restore_controls()

  def samples(self, skip=lambda: False):
    """Measures each picture, except those that skip() says to let pass."""
    misses = quick = dropped = 0
    since = changing = None
    last = time.monotonic()
    guard = getattr(self, "guard", lambda: None)
    while True:
      guard()
      began = time.monotonic()
      if not self.cap.grab():
        misses += 1
        if misses > 30 or began - last > 5:
          raise RuntimeError("The camera stopped sending pictures.")
        continue
      now = time.monotonic()
      self.pictures += 1
      # Pictures that were already waiting are old. One is fine, but two in a row mean the measuring is slower
      # than the camera, and everything shown would lag further and further behind the hand.
      quick = quick + 1 if now - began < 0.002 else 0
      if quick >= 2 and dropped < 5:
        dropped += 1
        continue
      dropped = 0
      if skip():
        continue
      ok, frame = self.cap.retrieve()
      if not ok or frame is None:
        misses += 1
        if misses > 30 or now - last >= 4:
          raise RuntimeError("The camera stopped sending usable pictures.")
        continue
      last, misses = now, 0
      if self.resting and not self.movement.since(frame, now):
        continue
      s = self.measure.sample(frame, now, self.dim, self.face, self.hand, self.hands)
      # The light changes over a day. A dark picture is brightened and a bright one is not, whoever sets the
      # exposure, and each change has to last a second.
      other = s.light > BRIGHT if self.dim else BLACK <= s.light < DIM
      changing = (changing or now) if other else None
      if changing and now - changing > 1:
        self.dim, changing = not self.dim, None
      if self.by_hand:
        # With a lot of light the camera can decide again.
        since = (since or now) if s.light > GLARING else None
        if since and now - since > 1:
          since = None
          self._automatic()
      guard()
      yield s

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
            os.write(stderr, f"omakinesis: {error}\n".encode())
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
