"""Turn head and hand measurements into intentional movements. No camera and no drawing here."""

from dataclasses import dataclass
import math


@dataclass
class Sample:
  """One camera frame's measurements. Left and right are the person's own."""
  t: float
  roll: float | None = None  # degrees, positive toward the person's right shoulder
  yaw: float | None = None  # degrees away from facing the camera
  palm: bool = False
  hand_x: float | None = None  # 0 at the person's far left, 1 at their far right
  light: float | None = None  # how bright the picture is, 0 to 255
  hand: str = ""  # which hand the tracker sees, Left or Right


class Tilt:
  """A head tilt held past an angle fires once, then needs a return to center.

  People tilt their heads all the time while talking. A meant tilt starts from a calm head, gets there quickly and
  then stays still while facing the screen, so anything else is ignored.
  """

  def __init__(self, angle=16.0, hold=0.6, release=0.5, max_yaw=28.0, smooth=0.07, steady=6.0, rise=0.5, calm=0.4):
    self.steady, self.rise, self.calm = steady, rise, calm
    self.low = self.high = 0.0
    self._calm_from = self._left = None
    self.angle, self.hold, self.release = angle, hold, angle * release
    self.max_yaw, self.smooth = max_yaw, smooth
    self.neutral = self.neutral_yaw = 0.0
    self.value = None
    self.side = ""
    self.since = 0.0
    self.armed = True
    self.progress = 0.0
    self._last = None

  name = "tilt"

  def read(self, s: Sample) -> float | None:
    """Degrees away from this person's normal posture, positive to their right. None when it can't count."""
    if s.roll is None or (s.yaw is not None and abs(s.yaw - self.neutral_yaw) > self.max_yaw):
      return None
    return s.roll - self.neutral

  def feed(self, s: Sample) -> str | None:
    raw = self.read(s)
    if raw is None:
      # A lost or turned-away face drops the hold, but does not count as a return to center.
      self.value, self.side, self.progress, self._last = None, "", 0.0, None
      self._calm_from = self._left = None
      return None
    if self.value is None or self._last is None:
      self.value = raw
    else:
      self.value += (raw - self.value) * (1 - math.exp(-max(0.0, s.t - self._last) / self.smooth))
    self._last = s.t

    size, side = abs(self.value), "right" if self.value > 0 else "left"
    if size < self.release:
      self.side, self.progress, self._left = "", 0.0, None
      if self._calm_from is None:
        self._calm_from = s.t
      if s.t - self._calm_from >= self.calm:
        self.armed = True
      return None
    self._calm_from = None
    if self._left is None:
      self._left = s.t
    if not self.armed:
      return None
    if self.side != side:
      self.side, self.progress = "", 0.0
      if size < self.angle:
        return None
      if s.t - self._left > self.rise:
        self.armed = False
        return None
      self.side, self.since, self.low, self.high = side, s.t, size, size
    self.low, self.high = min(self.low, size), max(self.high, size)
    if self.high - self.low > self.steady:
      # Still moving: start the hold again from here.
      self.since, self.low, self.high = s.t, size, size
    self.progress = min(1.0, (s.t - self.since) / self.hold)
    if self.progress >= 1.0 and size >= self.angle * 0.8:
      self.armed, self.side, self.progress = False, "", 0.0
      return f"{self.name}-{side}"
    return None


class Turn(Tilt):
  """The same held movement, but looking to one side and back."""

  name = "turn"

  def __init__(self, angle=25.0, hold=0.5, steady=12.0, rise=0.6, **more):
    super().__init__(angle=angle, hold=hold, steady=steady, rise=rise, **more)

  def read(self, s: Sample) -> float | None:
    return None if s.yaw is None else self.neutral_yaw - s.yaw


class PalmSwipe:
  """An open palm held still arms it; a quick sideways move of the hand then fires."""

  def __init__(self, arm=0.5, distance=0.2, window=0.5, cooldown=0.8, still=0.05, lost=0.35, mixup=0.2):
    self.mixup = mixup
    self.arm, self.distance, self.window = arm, distance, window
    self.cooldown, self.still, self.lost = cooldown, still, lost
    self.armed = False
    self.progress = 0.0
    self._trail: list[tuple[float, float]] = []
    self._still_from: tuple[float, float] | None = None
    self._seen = None
    self._hand, self._other = "", None
    self._quiet_until = -1.0

  def _reset(self):
    self.armed, self.progress, self._trail, self._still_from = False, 0.0, [], None

  def feed(self, s: Sample) -> str | None:
    if s.hand_x is None:
      if self._seen is not None and s.t - self._seen > self.lost:
        self._reset()
      return None
    self._seen = s.t
    if s.hand != self._hand:
      # The tracker changed to the other hand, and the distance between two hands is not a movement. In a blurred
      # picture it can also name the same hand wrongly for a moment, so wait before believing it.
      if self._other is None:
        self._other = s.t
      if self._hand and s.t - self._other < self.mixup:
        return None
      self._hand = s.hand
      self._reset()
    self._other = None
    if not self.armed:
      if not s.palm or s.t < self._quiet_until:
        self._still_from, self.progress = None, 0.0
        return None
      if self._still_from is None or abs(s.hand_x - self._still_from[1]) > self.still:
        self._still_from = (s.t, s.hand_x)
      self.progress = min(1.0, (s.t - self._still_from[0]) / self.arm)
      if self.progress >= 1.0:
        self.armed, self._trail = True, [(s.t, s.hand_x)]
      return None
    # A fast hand blurs, so a swipe only needs the hand, not a recognized palm.
    self._trail = [p for p in self._trail if s.t - p[0] <= self.window] + [(s.t, s.hand_x)]
    move = s.hand_x - self._trail[0][1]
    if abs(move) < self.distance:
      return None
    # Moving back must not count as the opposite swipe: the palm has to be held still again.
    self._reset()
    self._quiet_until = s.t + self.cooldown
    return "swipe-right" if move > 0 else "swipe-left"
