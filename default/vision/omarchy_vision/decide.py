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
  hand_y: float | None = None  # 0 at the top, in the same unit as hand_x
  hand: str = ""  # which hand the tracker sees, Left or Right


class Tilt:
  """A head tilt held past an angle fires once, then needs a return to center.

  People tilt their heads all the time while talking. A meant tilt starts from a calm head, gets there quickly and
  then stays still while facing the screen, so anything else is ignored.
  """

  name = "tilt"

  def __init__(self, angle=16.0, hold=0.6, release=0.5, max_yaw=28.0, smooth=0.07, steady=6.0, rise=0.5, calm=0.4,
               gap=0.25, follow=8.0, settle=20.0):
    self.angle, self.hold, self.release = angle, hold, angle * release
    self.steady, self.rise, self.calm, self.gap = steady, rise, calm, gap
    self.max_yaw, self.smooth, self.follow, self.settle = max_yaw, smooth, follow, settle
    self.neutral = self.facing = 0.0
    self.value = None
    self.side = ""
    self.armed = False
    self.progress = 0.0
    self._at = self._last = self._calm_from = self._left = self._before = None
    self._since = self._low = self._high = 0.0
    self._settled = (0.0, 0.0)

  def center(self, roll, yaw):
    """This person's normal posture."""
    self.neutral, self.facing = roll, yaw

  @property
  def centered(self) -> bool:
    return self.armed and self.value is not None and abs(self.value) < self.release

  def read(self, s: Sample) -> float | None:
    """Degrees, positive to the person's right. None when this picture can't count."""
    if s.roll is None:
      return None
    if s.yaw is not None:
      away = s.yaw - self.facing
      self.facing += away * self._share(s.t, 2 * self.follow)
      if abs(away) > self.max_yaw:
        return None
    return s.roll

  def _share(self, t, seconds) -> float:
    return 0.0 if self._last is None else 1 - math.exp(-max(0.0, t - self._last) / seconds)

  def _drop(self):
    self.side, self.progress, self._left = "", 0.0, None

  def feed(self, s: Sample) -> str | None:
    raw = self.read(s)
    if raw is None:
      # One missed picture is nothing. After a longer gap the head may be anywhere, so it has to be calm again first.
      if self._last is None or s.t - self._last > self.gap:
        self._drop()
        self.armed, self.value, self._at, self._calm_from = False, None, None, None
      return None
    self._at = raw if self._at is None else self._at + (raw - self._at) * self._share(s.t, self.smooth)
    drift = self._share(s.t, self.follow)
    self._last = s.t
    self._settle(s.t)
    self.value = self._at - self.neutral

    size, side = abs(self.value), "right" if self.value > 0 else "left"
    if size < self.release:
      self._drop()
      # People sink and shift over the hours, so the center follows them while they are calm.
      self.neutral += self.value * drift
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
      self.side, self._since, self._low, self._high = side, s.t, size, size
    self._low, self._high = min(self._low, size), max(self._high, size)
    if self._high - self._low > self.steady:
      # Still moving: start the hold again from here.
      self._since, self._low, self._high = s.t, size, size
    self.progress = min(1.0, (s.t - self._since) / self.hold)
    if self.progress < 1.0 or size < self.angle * 0.8:
      return None
    self._drop()
    self.armed = False
    if self._before is not None and abs(self._at - self._before) < self.release:
      # Back from the posture they had settled in, such as a second screen. That is going home, not a movement.
      self.neutral, self._before = self._before, None
      return None
    return f"{self.name}-{side}"

  def _settle(self, t):
    """A posture kept for a long time away from the center becomes the new center."""
    at, since = self._settled
    if abs(self._at - at) > self.steady or abs(self._at - self.neutral) < self.release:
      self._settled = (self._at, t)
    elif t - since > self.settle:
      self._before, self.neutral, self._settled = self.neutral, self._at, (self._at, t)


class Turn(Tilt):
  """The same held movement, but looking to one side and back."""

  name = "turn"

  def __init__(self, angle=25.0, hold=0.5, steady=12.0, rise=0.6, **more):
    super().__init__(angle=angle, hold=hold, steady=steady, rise=rise, **more)

  def center(self, roll, yaw):
    self.neutral = -yaw

  def read(self, s: Sample) -> float | None:
    return None if s.yaw is None else -s.yaw


class PalmSwipe:
  """An open palm held still arms it; a quick sideways move of the hand then fires."""

  def __init__(self, arm=0.5, distance=0.2, window=0.5, cooldown=0.8, still=0.05, lost=0.35, mixup=0.2, fresh=0.8,
               speed=6.0):
    self.arm, self.distance, self.window = arm, distance, window
    self.cooldown, self.still, self.lost = cooldown, still, lost
    self.mixup, self.fresh, self.speed = mixup, fresh, speed
    self.armed = False
    self.progress = 0.0
    self._trail: list[tuple[float, float, float]] = []
    self._still_from = self._seen = self._at = self._other = None
    self._hand, self._jumped = "", False
    self._still_at = 0.0
    self._quiet_until = -1.0

  @property
  def centered(self) -> bool:
    return self.armed

  def _reset(self):
    self.armed, self.progress, self._trail, self._still_from = False, 0.0, [], None

  def _same_hand(self, s: Sample) -> bool:
    """The distance between two hands is not a movement. The tracker can change to another hand, seen as another
    name or an impossible speed. In a blurred picture it also misreads one hand for a moment, so wait before
    believing the change."""
    if self._at is None:
      return True
    far = abs(s.hand_x - self._at)
    if self._jumped:
      same = s.hand == self._hand and far < 0.15
    else:
      self._jumped = far > 0.15 and far / max(1e-3, s.t - self._seen) > self.speed
      same = s.hand == self._hand and not self._jumped
    if same:
      self._other, self._jumped = None, False
    return same

  def feed(self, s: Sample) -> str | None:
    if s.hand_x is None:
      if self._seen is not None and s.t - self._seen > self.lost:
        self._reset()
        self._at = self._other = None
        self._jumped = False
      return None
    if not self._same_hand(s):
      self._other = s.t if self._other is None else self._other
      if s.t - self._other < self.mixup:
        return None
      self._reset()
      self._other, self._jumped = None, False
    self._hand, self._at, self._seen = s.hand, s.hand_x, s.t
    if not self.armed:
      if not s.palm or s.t < self._quiet_until:
        self._still_from, self.progress = None, 0.0
        return None
      if self._still_from is None or abs(s.hand_x - self._still_from[1]) > self.still:
        self._still_from = (s.t, s.hand_x)
      self.progress = min(1.0, (s.t - self._still_from[0]) / self.arm)
      if self.progress >= 1.0:
        self.armed, self._still_at, self._trail = True, s.t, [(s.t, s.hand_x, s.hand_y or 0.0)]
      return None
    # A fast hand blurs, so a swipe only needs the hand, not a recognized palm.
    self._trail = [p for p in self._trail if s.t - p[0] <= self.window] + [(s.t, s.hand_x, s.hand_y or 0.0)]
    recent = [p[1] for p in self._trail if s.t - p[0] <= 0.25]
    if s.palm and max(recent) - min(recent) < self.still:
      self._still_at = s.t
    move, rise = s.hand_x - self._trail[0][1], (s.hand_y or 0.0) - self._trail[0][2]
    if abs(move) >= self.distance and abs(move) > abs(rise):
      # Moving back must not count as the opposite swipe: the palm has to be held still again.
      self._reset()
      self._quiet_until = s.t + self.cooldown
      return "swipe-right" if move > 0 else "swipe-left"
    if s.t - self._still_at > self.fresh:
      self._reset()
    return None
