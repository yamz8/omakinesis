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
  pose: str = ""  # the recognizer's name for it, such as Open_Palm or Closed_Fist
  pinch: float | None = None  # thumb tip to index tip, in palm lengths
  reach: float | None = None  # how far the fingertips are from the wrist, in palm lengths: about 1 in a fist, 2 when open
  hand_size: float | None = None  # wrist to middle knuckle as seen, in picture widths: larger when nearer
  other: tuple | None = None  # the second hand, when there is one: x, y, size, palm and reach as above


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
    self._before = None
    self._hold: list[tuple[float, float]] = []
    self.reset()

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
      if abs(away) > self.max_yaw:
        return None
      # A rejected frame must not gradually redefine where the screen is.
      self.facing += away * self._share(s.t, 2 * self.follow)
    return s.roll

  def _share(self, t, seconds) -> float:
    return 0.0 if self._last is None else 1 - math.exp(-max(0.0, t - self._last) / seconds)

  def _drop(self):
    self.side, self.progress, self._left = "", 0.0, None
    self._hold.clear()

  def reset(self):
    """Discard an interrupted movement but keep the calibrated neutral posture."""
    self._drop()
    self.armed, self.value = False, None
    self._at = self._last = self._calm_from = None
    self._settled = (self.neutral, 0.0)

  def feed(self, s: Sample) -> str | None:
    # Stalled capture must never supply the missing part of a hold. A centered
    # detector can still wake after intentionally skipping quiet frames.
    if self._last is not None and s.t - self._last > self.gap and not self.centered:
      self.reset()
    raw = self.read(s)
    if raw is None:
      # One missed picture is nothing. After a longer gap the head may be anywhere, so it has to be calm again first.
      if self._last is None or s.t - self._last > self.gap:
        self.reset()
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
      self._hold.clear()
      if size < self.angle:
        return None
      if s.t - self._left > self.rise:
        self.armed = False
        return None
      self.side = side
    self._keep_steady(s.t, size)
    if not self._hold:
      self.side, self.progress = "", 0.0
      return None
    # Four 200 ms intervals can subtract to 0.7999999999999972 seconds.
    # Don't require a fifth frame just because the camera clock is a float.
    elapsed = s.t - self._hold[0][0]
    self.progress = 1.0 if math.isclose(elapsed, self.hold, abs_tol=1e-8) else min(1.0, elapsed / self.hold)
    if self.progress < 1.0 or size < self.angle * 0.8:
      return None
    self._drop()
    self.armed = False
    if self._before is not None and abs(self._at - self._before) < self.release:
      # Back from the posture they had settled in, such as a second screen. That is going home, not a movement.
      self.neutral, self._before = self._before, None
      return None
    return f"{self.name}-{side}"

  def _keep_steady(self, now, size):
    """Keep the steady part of a tilt as the head settles farther over."""
    # Existing samples are already within tolerance of each other. Discard
    # the approach up to the last sample outside the new range. A retreat
    # beyond that tolerance cancels the entire hold.
    for i in range(len(self._hold) - 1, -1, -1):
      t, prior = self._hold[i]
      if prior - size > self.steady:
        self._hold.clear()
        break
      if size - prior > self.steady or now - t > self.hold + self.gap:
        del self._hold[:i + 1]
        break
    self._hold.append((now, size))
    while self._hold and self._hold[0][1] < self.angle:
      self._hold.pop(0)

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


class Steady:
  """Calms a trembling value without lagging behind a fast one (a One Euro filter)."""

  def __init__(self, calm=1.5, quick=8.0):
    self.calm, self.quick = calm, quick
    self.value = self._t = None
    self._speed = 0.0

  def feed(self, t, x) -> float:
    if self.value is None:
      self.value, self._t = x, t
      return x
    dt = max(1e-3, t - self._t)
    share = lambda cutoff: 1 / (1 + 1 / (2 * math.pi * cutoff * dt))
    self._speed += ((x - self.value) / dt - self._speed) * share(1.0)
    self.value += (x - self.value) * share(self.calm + self.quick * abs(self._speed))
    self._t = t
    return self.value


class Grab:
  """An open palm held still arms it, closing the hand grabs, and opening it or taking it away drops. It throws when
  the hand flicked sideways just before, or when the window was pushed over the edge (`over`, from whoever carries it).

  On photos of people the fingertips are under 1.0 palm lengths from the wrist in a fist, and over 1.4 in an open
  hand. A pinch was measured too, and overlaps with both.
  """

  USUAL = 0.1  # a hand's size at a laptop, for measurements that came without one
  NEAR = 0.115  # a larger hand still crosses the screen in two fifths of the picture: more, and it would leave it
  GAP = 0.25   # a longer gap breaks an unconfirmed palm, fist or release
  GONE = 0.2   # seconds without a flying hand before it counts as thrown
  FLICK = 0.4  # seconds that a flick still counts: people stop their hand before they open it
  LEAVE = 1.5  # hand sizes a second that are enough for a hand on its way out of the picture

  def __init__(self, arm=0.4, still=0.5, fresh=0.6, closed=1.05, opened=1.35, sure=0.1, lost=0.8, jump=1.5, speed=60.0,
               cooldown=0.5, throw=5.0):
    self.arm, self.still, self.fresh, self.closed, self.opened = arm, still, fresh, closed, opened
    self.sure, self.lost, self.jump, self.speed, self.cooldown = sure, lost, jump, speed, cooldown
    self.throw = throw  # hand sizes of at most NEAR a second. Real flicks were 5.6 to 9, and carried windows at most 4.4
    self._quiet_until = -1.0
    self.reset()

  def reset(self):
    self._trail = []
    self.armed = self.holding = False
    self.flying = self.over = ""  # left or right, where letting go now would throw it
    self.progress = 0.0
    self.move = (0.0, 0.0)  # since the grab, to the person's right and down, in hand sizes of at most NEAR
    self._size = None
    self._at = self._seen = self._still_from = self._palm = self._turning = self._start = None
    self._jumped = False

  @property
  def engaged(self) -> bool:
    return self.armed or self.holding

  @property
  def interested(self) -> bool:
    return self.engaged or self._still_from is not None

  def nearer(self, x, y, s):
    return self._at is None or s.hand_x is None or math.dist(self._at, (x, y)) < math.dist(self._at, (s.hand_x, s.hand_y or 0))

  def _same_hand(self, s) -> bool:
    """Another hand shows as an impossible speed. Its name is no help: a fist is often taken for the other hand."""
    if self._at is None:
      return True
    far = math.dist(self._at, (s.hand_x, s.hand_y or 0.0)) / self._size
    self._jumped = far > self.jump and (self._jumped or far / max(1e-3, s.t - self._seen) > self.speed)
    return not self._jumped

  def _lasted(self, t, seen) -> bool:
    """True once `seen` has been true for long enough to be sure."""
    if not seen:
      self._turning = None
      return False
    self._turning = t if self._turning is None else self._turning
    return t - self._turning >= self.sure

  def ready(self, s: Sample):
    """Armed without the wait: this hand has been seen open, next to another one."""
    self.reset()
    self.armed, self.progress, self._palm = True, 1.0, s.t
    self._at, self._seen, self._size = (s.hand_x, s.hand_y or 0.0), s.t, s.hand_size or self.USUAL

  def feed(self, s: Sample) -> str | None:
    if self._seen is not None and s.t - self._seen > self.GAP:
      self._turning = self._still_from = None
      if not self.engaged:
        self.progress = 0.0
    if s.hand_x is None or s.reach is None or not self._same_hand(s):
      if self._seen is not None:
        flying = self.holding and (self.over or self._flying(self._seen) or self._left())
        # A thrown hand blurs or leaves the picture, and waiting for it would make the throw feel slow.
        if s.t - self._seen > (self.GONE if flying else self.lost if self.holding else self.fresh):
          return self._end(s.t, flying)
      return None
    here = self._at = (s.hand_x, s.hand_y or 0.0)
    self._seen = s.t
    if not self.holding:
      # Everything is counted in hand sizes, so that it feels the same near a wide lens and far from a narrow
      # one. The size is taken from the flat open palm and kept while carrying: a fist turns and looks smaller.
      size = s.hand_size or self.USUAL
      self._size = size if self._size is None or not self.engaged else self._size + (size - self._size) * 0.3 * s.palm
    if self.holding:
      self._trail = [p for p in self._trail if s.t - p[0] <= 0.6] + [(s.t, *here)]
      if self._lasted(s.t, s.palm or s.reach > self.opened):
        return self._end(s.t, self.over or self._flying(self._turning))
      self.flying = self._flying(self._turning if self._turning is not None else s.t)
      # An opening hand shifts a little, and that must not nudge the window.
      if s.reach < (self.closed + self.opened) / 2:
        self.move = tuple((f.feed(s.t, x) - a) / min(self._size, self.NEAR) for f, x, a in zip(self._filters, here, self._start))
      return None
    if self.armed:
      if s.palm:
        self._palm = s.t
      if self._lasted(s.t, s.pose == "Closed_Fist" or s.reach < self.closed):
        self.holding, self._turning, self._start = True, None, here
        self._filters = (Steady(), Steady())
        for f, x in zip(self._filters, here):
          f.feed(s.t, x)
        return "grab"
      if s.t - self._palm > self.fresh:
        self.reset()
      return None
    if not s.palm or s.t < self._quiet_until:
      self._still_from, self.progress = None, 0.0
      return None
    if self._still_from is None or math.dist(here, self._still_from[1]) > self.still * self._size:
      self._still_from = (s.t, here)
    self.progress = min(1.0, (s.t - self._still_from[0]) / self.arm)
    if self.progress >= 1.0:
      self.armed, self._palm = True, s.t
    return None

  def _speed(self, t) -> float:
    """The fastest the hand went sideways around this moment, in picture widths a second, or 0 when mostly up or down."""
    fastest = 0.0
    end = 0
    for t1, x1, y1 in self._trail:
      # Measure across at least 90 ms to ignore shake. The first qualifying
      # endpoint only moves forward as we walk the time-ordered samples.
      while end < len(self._trail) and self._trail[end][0] - t1 < 0.09:
        end += 1
      if end == len(self._trail):
        break
      t2, x2, y2 = self._trail[end]
      # What it does after it opened, such as going down to the table, is no flick.
      if -0.03 <= t - t2 <= self.FLICK and abs(x2 - x1) > 1.5 * abs(y2 - y1):
        speed = (x2 - x1) / (t2 - t1)
        if abs(speed) > abs(fastest):
          fastest = speed
    return fastest

  def _flying(self, t) -> str:
    """Which way the hand was thrown around this moment, or "" when it was only moving or already still."""
    speed = self._speed(t)
    return "" if abs(speed) < self.throw * min(self._size, self.NEAR) else "right" if speed > 0 else "left"

  def _left(self) -> str:
    """Which side of the picture a lost hand went out of. Near the edge only the slow beginning of a flick is seen."""
    speed, x = self._speed(self._seen), self._at[0]
    if abs(speed) < self.LEAVE * self._size:
      return ""
    out = x + speed * self.GONE
    return "right" if out + self._size / 2 > 1 else "left" if out - self._size / 2 < 0 else ""

  def _end(self, t, thrown="") -> str | None:
    held = self.holding
    self.reset()
    if held:
      self._quiet_until = t + self.cooldown
    return None if not held else f"throw-{thrown}" if thrown else "drop"


class Point:
  """How far open hands moved since the last picture, in hand sizes of at most NEAR, to point at a window with."""

  def __init__(self):
    self._who = self._seen = self._at = None

  def feed(self, t, who, x, y, size) -> tuple[float, float]:
    """`who` is one hand or both. Nothing has moved yet when that changed, or after a while without."""
    if who != self._who or t - self._seen > 0.4:
      self._who, self._at, self._filters = who, None, (Steady(), Steady())
    self._seen = t
    now = [f.feed(t, v) for f, v in zip(self._filters, (x, y))]
    then, self._at = self._at or now, now
    return tuple((a - b) / min(size or Grab.USUAL, Grab.NEAR) for a, b in zip(now, then))


class Stretch:
  """Two open palms arm it, closing both hands takes the window by its sides, and opening them lets go.

  In between `pull` says how far the hands went apart since then: 1 is all the way, below 0 they came together.
  """

  OPENED = 1.5  # reach of a hand with stretched fingers

  def __init__(self, arm=0.5, blink=0.15, level=1.5, closed=1.15, opened=1.35, sure=0.08, alone=0.3, fresh=0.8, lost=0.8,
               gone=0.2, far=2.2):
    self.arm, self.blink, self.level, self.closed, self.opened = arm, blink, level, closed, opened
    self.sure, self.alone, self.fresh, self.lost, self.gone = sure, alone, fresh, lost, gone
    self.far = far  # hand sizes of at most Grab.NEAR for all the way: a quarter of the picture for a near hand
    self.reset()

  def reset(self):
    self.armed = self.holding = False
    self.progress = self.pull = 0.0
    self._since = self._palms = self._seen = self._turning = self._single = self._start = None
    self._trail, self._outside = [], False

  @property
  def interested(self) -> bool:
    return self.armed or self.holding or self._since is not None

  def _missing(self, t) -> str | None:
    if self._seen is None:
      return None
    away = t - self._seen
    if not self.holding:
      if away > (self.fresh if self.armed else self.blink * 2):
        self.reset()
      return None
    # Near the camera a wide pull takes a hand out of the picture, and that is as far apart as it gets.
    if away > self.gone and self._outside and self.pull > 0.25 and self._trail[-1][1] - self._trail[0][1] > 0.02:
      self.pull = 1.0
    if away <= self.lost:
      return None
    self.holding = False
    return "release"

  def feed(self, s: Sample) -> str | None:
    if self._seen is not None and s.t - self._seen > 2 * self.blink:
      self._turning = self._single = None
      if not self.armed and not self.holding:
        self.reset()
    if s.hand_x is None or s.reach is None or s.other is None:
      return self._missing(s.t)
    x, y, size, palm, reach = s.other
    mean = ((s.hand_size or Grab.USUAL) + (size or Grab.USUAL)) / 2
    gap, t = abs(s.hand_x - x), s.t
    if gap < 0.3 * mean and (not self.holding or self._start > mean):
      return self._missing(t)  # one hand, found twice
    self._seen = t
    if self.holding:
      if min(s.reach, reach) > self.opened:
        self._turning = t if self._turning is None else self._turning
        if t - self._turning >= self.sure:
          self.holding = False
          return "release"
        return None
      self._turning = None
      # An opening hand shifts a little, and that must not change the window.
      if max(s.reach, reach) < (self.closed + self.opened) / 2 + 0.1:
        self._trail = [p for p in self._trail if t - p[0] <= 0.3] + [(t, gap)]
        self.pull = (self._filter.feed(t, gap) - self._start) / self._unit
        self._outside = max(s.hand_x, x) + mean / 2 > 1 or min(s.hand_x, x) - mean / 2 < 0
      return None
    if self.armed:
      if max(s.reach, reach) < self.closed:
        self._turning = t if self._turning is None else self._turning
        if t - self._turning >= self.sure:
          self.reset()
          self.holding, self._seen, self._start = True, t, gap
          self._unit = min(mean, Grab.NEAR) * self.far
          self._filter, self._trail = Steady(), [(t, gap)]
          self._filter.feed(t, gap)
          return "hold"
        return None
      self._turning = None
      if min(s.reach, reach) < self.closed and max(s.reach, reach) > self.OPENED:
        side = "one" if s.reach < self.closed else "other"
        if self._single is None or self._single[0] != side:
          self._single = side, t
        if t - self._single[1] >= self.alone:
          self.reset()
          return side
        return None
      self._single = None
    # One of two palms is often not recognized in a picture, though its fingers are clearly stretched.
    both = min(s.reach, reach) > self.OPENED and (s.palm or palm) and abs((s.hand_y or 0.0) - (y or 0.0)) <= self.level * mean
    if both:
      self._palms, self._since = t, t if self._since is None else self._since
      self.progress = min(1.0, (t - self._since) / self.arm)
      self.armed = self.armed or self.progress >= 1.0
    elif self._palms is not None and t - self._palms > (self.fresh if self.armed else self.blink):
      self.reset()
    return None
