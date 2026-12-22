"""Pick up the active window, carry it with the hand, and put it down or throw it to the next workspace. Or take
it by its sides with both hands, and stretch it."""

import json
import time

from .track import read_json, runtime_folder, write_json


class Carry:
  SPAN = 3.5    # how many hand sizes the hand moves to cross the whole screen, about 35 cm
  LARGEST = 0.6  # of the screen; a larger tile shrinks while it is carried, or there would be nowhere to go

  FLIGHT = 0.08  # seconds a thrown window gets to leave the screen before the workspace changes
  FRAME = 0.03   # seconds until Hyprland has surely drawn once
  EDGE = 6       # pixels that keep the border of a whole screen on the screen
  SMALLEST = 0.4  # of its size, for a window that both hands push together
  LEAST = 0.12    # of the screen, that every neighbour of a stretched window keeps
  WIDEST = 0.8    # of the screen, for one they pull apart; more would crush its neighbours, and full screen comes next

  def __init__(self, desktop, sleep=time.sleep):
    self.ask, self.sleep = desktop.ask, sleep
    self.path = runtime_folder() / "held.json"  # so that a window still goes back if this program is killed
    self.held = read_json(self.path)
    self.sides = None  # the window that both hands hold

  def _get(self, what):
    return json.loads(self.ask(f"j/{what}"))

  def _window(self, action, values) -> bool:
    return self.ask(f'dispatch hl.dsp.window.{action}({{ window = "address:{self.held["address"]}", {values} }})') == "ok"

  def _next(self):
    """The window a grab would take, or None."""
    w = self._get("activewindow")
    # A special workspace, such as the scratchpad, has no number in some Hyprland versions and a negative one in others.
    if not w or w["fullscreen"] or w["pinned"] or w["grouped"] or w["workspace"].get("id", -1) < 0:
      return None
    return w

  def _monitor(self, w):
    return next(m for m in self._get("monitors") if m["id"] == w["monitor"])

  def target(self):
    """Where on its screen the window is that a grab would take: left, top, width, height."""
    if w := self._next():
      m = self._monitor(w)
      return [w["at"][0] - m["x"], w["at"][1] - m["y"], *w["size"]]

  def _screen(self, m):
    """The size of a monitor as windows count it."""
    width, height = m["width"] / m["scale"], m["height"] / m["scale"]
    return (height, width) if m["transform"] % 2 else (width, height)

  def around(self):
    """Where the active window is on its screen: left, top, width, height. A whole screen is drawn just inside its edge."""
    if w := self._get("activewindow"):
      m = self._monitor(w)
      if w["fullscreen"]:
        width, height = self._screen(m)
        return [self.EDGE, self.EDGE, round(width) - 2 * self.EDGE, round(height) - 2 * self.EDGE]
      return [w["at"][0] - m["x"], w["at"][1] - m["y"], *w["size"]]

  def hold(self) -> bool:
    """Take the active window by its two sides."""
    w = self._get("activewindow")
    if not w or w["pinned"]:
      return False
    m = self._monitor(w)
    left, top, right, bottom = m["reserved"]
    width, height = self._screen(m)
    room = [width - left - right, height - top - bottom]
    self.sides = dict(address=w["address"], workspace=w["workspace"].get("id"), floating=w["floating"], began=bool(w["fullscreen"]), full=bool(w["fullscreen"]),
                      mode="maximized" if w["fullscreen"] == 1 else "fullscreen", size=w["size"], signs=[0, 0],
                      center=[w["at"][i] + w["size"][i] / 2 for i in (0, 1)], room=room, least=[self.LEAST * x for x in room], most=[*room])
    return True

  def pull(self, part) -> bool:
    """Its size, from how far the hands went apart: 1 is full screen, and less than 0 makes it smaller. A window that
    was full screen only goes back to its place. False when the window is gone."""
    h = self.sides
    if self._get("activewindow").get("address") != h["address"]:
      return False
    # The way back is a little further, or a hand that trembles would switch it on and off.
    full = part > (-0.4 if h["full"] else -0.2) if h["began"] else part >= (0.75 if h["full"] else 1)
    if full != h["full"]:
      if full and not h["began"]:
        self._grow(h["size"])  # so that it comes back to the place and size it had
      h["full"] = full
      self.ask(f'dispatch hl.dsp.window.fullscreen({{ window = "address:{h["address"]}", mode = "{h["mode"]}", action = "{"set" if full else "unset"}" }})')
    if not full and not h["began"]:
      part = max(-1, min(1, part))
      self._grow([a + (max(a, b * self.WIDEST) - a) * part if part > 0 else a * (1 + part * (1 - self.SMALLEST)) for a, b in zip(h["size"], h["room"])])
    return True

  def _neighbours(self):
    h = self.sides
    return [w for w in self._get("clients") if w["workspace"].get("id") == h["workspace"] and w["address"] != h["address"] and not w["floating"] and not w.get("hidden")]

  def _grow(self, size):
    h = self.sides
    target = f'window = "address:{h["address"]}"'
    if h["floating"]:
      self.ask(f'dispatch hl.dsp.window.resize({{ {target}, x = {round(size[0])}, y = {round(size[1])} }})')
      self.ask(f'dispatch hl.dsp.window.move({{ {target}, x = {round(h["center"][0] - size[0] / 2)}, y = {round(h["center"][1] - size[1] / 2)} }})')
      return
    for axis in (0, 1):
      # A step moves the line between two tiles, so on its far side the window gets smaller. Which side it is on
      # shows in what the first step does.
      def move(by):
        self.ask(f'dispatch hl.dsp.window.resize({{ {target}, x = {by if axis == 0 else 0}, y = {by if axis else 0}, relative = true }})')
        return self._get("activewindow")["size"][axis]

      for sign in (h["signs"][axis],) if h["signs"][axis] else (1, -1):
        now = self._get("activewindow")["size"][axis]
        step = round(min(size[axis], h["most"][axis]) - now)
        if abs(step) < 3:
          break
        moved = move(step * sign) - now
        if moved:
          h["signs"][axis] = sign if moved * step > 0 else -sign
          if moved * step < 0:
            moved = move(-2 * step * sign) - now
          # Its neighbours stay usable: what one of them lacks is given back.
          lacks = h["least"][axis] - min([w["size"][axis] for w in self._neighbours()], default=h["least"][axis])
          if moved > 0 and lacks > 0:
            h["most"][axis] = move(-round(min(moved, lacks)) * h["signs"][axis])
          break
        # Nothing moved: this way the line is at its end already, so it is tried the other way.

  def leave(self) -> str:
    """Let go of both sides. The window stays as it is; says what became of it."""
    h, self.sides = self.sides, None
    if h["full"] != h["began"]:
      return "full screen" if h["full"] else "back from full screen"
    now = self._get("activewindow")
    if h["full"] or now.get("address") != h["address"]:
      return "the same"
    change = now["size"][0] * now["size"][1] - h["size"][0] * h["size"][1]
    return "bigger" if change > 0 else "smaller" if change < 0 else "the same"

  def lift(self) -> bool:
    w = self._next()
    if not w:
      return False
    m = self._monitor(w)
    width, height = self._screen(m)
    left, top, right, bottom = m["reserved"]
    area = [m["x"] + left, m["y"] + top, m["x"] + width - right, m["y"] + height - bottom]
    size = w["size"]
    if not w["floating"]:
      size = [int(min(size[0], (area[2] - area[0]) * self.LARGEST)), int(min(size[1], (area[3] - area[1]) * self.LARGEST))]
    center = [w["at"][i] + w["size"][i] / 2 for i in (0, 1)]
    self.held = dict(address=w["address"], floating=w["floating"], workspace=w["workspace"]["id"], area=area, size=size,
                     start=center, center=center, screen=[m["x"], m["y"]])
    write_json(self.path, self.held)
    if not w["floating"]:
      self._window("float", 'action = "on"')
      self._window("resize", f"x = {size[0]}, y = {size[1]}")
    return self.move(0, 0)

  def move(self, right, down) -> bool:
    """Where the window is now, from how far the hand went since the grab. False when the window is gone."""
    h = self.held
    x1, y1, x2, y2 = h["area"]
    scale = (x2 - x1) / self.SPAN
    h["center"] = [min(max(h["start"][0] + right * scale, x1), x2), min(max(h["start"][1] + down * scale, y1), y2)]
    return self._window("move", f'x = {round(h["center"][0] - h["size"][0] / 2)}, y = {round(h["center"][1] - h["size"][1] / 2)}')

  def _landing(self):
    """The tile nearest to the window, which may be across a gap, and the nearest side of it: that is where the
    window goes. None on another workspace, and in a layout that decides for itself."""
    h = self.held
    here = self._get("activeworkspace")
    if here.get("id") != h["workspace"] or here.get("tiledLayout", "dwindle") != "dwindle":
      return None
    tiles = [w for w in self._get("clients") if w["workspace"].get("id") == h["workspace"]
             and not w["floating"] and w["address"] != h["address"]]
    if not tiles:
      return None, ""
    x, y = h["center"]
    def places(t):
      return (x - t["at"][0]) / t["size"][0], (y - t["at"][1]) / t["size"][1]
    def outside(t):
      return sum(max(0, -part, part - 1) * size for part, size in zip(places(t), t["size"]))
    tile = min(tiles, key=outside)
    across, down = places(tile)
    return tile, min((across, "l"), (1 - across, "r"), (down, "u"), (1 - down, "d"))[1]

  def _option(self, name) -> int:
    value = self._get(f"getoption {name}")
    return int(value["int"] if "int" in value else value["css"].split()[0])

  def place(self):
    """Where on its screen the window would land now: left, top, width, height. None when that isn't known."""
    h = self.held
    if h["floating"] or not (landing := self._landing()):
      return None
    tile, side = landing
    border = self._option("general:border_size")
    if not tile:
      edge = self._option("general:gaps_out") + border
      x1, y1, x2, y2 = h["area"]
      box = [x1 + edge, y1 + edge, x2 - x1 - 2 * edge, y2 - y1 - 2 * edge]
    else:
      box = [*tile["at"], *tile["size"]]
      axis = 0 if side in "lr" else 1
      half = (box[axis + 2] - 2 * (self._option("general:gaps_in") + border)) / 2
      if side in "rd":
        box[axis] += box[axis + 2] - half
      box[axis + 2] = half
    return [round(box[0] - h["screen"][0]), round(box[1] - h["screen"][1]), round(box[2]), round(box[3])]

  def drop(self):
    h = self.held
    if not h:
      return
    try:
      if not h["floating"]:
        try:
          self._aim()
        except (KeyError, ValueError, TypeError, OSError) as error:
          # Where it lands matters less than that it lands: the window always goes back among the tiles.
          print(f"could not choose where the window goes: {error!r}", flush=True)
        self._window("float", 'action = "off"')
    finally:
      self.held = None
      self.path.unlink(missing_ok=True)

  def _aim(self):
    """Point Hyprland at the side of the tile the window is over, so that it lands there."""
    h = self.held
    if self._get("activeworkspace").get("id") != h["workspace"]:
      return
    # The last pixel, because the one after it is already the next screen.
    x, y = (min(round(at), end - 1) for at, end in zip(h["center"], h["area"][2:]))
    self.ask(f"dispatch hl.dsp.cursor.move({{ x = {int(x)}, y = {int(y)} }})")
    landing = self._landing()
    if landing and landing[1]:
      self.ask(f'dispatch hl.dsp.layout("preselect {landing[1]}")')

  def _beside(self, side):
    """Just off that side of the screen."""
    h = self.held
    left = h["area"][0] - h["size"][0] - 20 if side == "left" else h["area"][2] + 20
    self._window("move", f'x = {round(left)}, y = {round(h["center"][1] - h["size"][1] / 2)}')

  def throw(self, side):
    """The window leaves over that side of the screen, and comes in from the other side of the next workspace there."""
    h = self.held
    other = "left" if side == "right" else "right"
    self._beside(side)
    self.sleep(self.FLIGHT)
    self._window("move", f'workspace = "r{"+1" if side == "right" else "-1"}"')
    here = self._get("activeworkspace").get("id")
    entered = other if here != h["workspace"] else side  # there is nothing before the first workspace
    if entered == other:
      # Without this it would fly back across the whole screen on its way to the other side.
      self._window("set_prop", 'prop = "no_anim", value = "1"')
      self._beside(other)
      self.sleep(self.FRAME)
      self._window("set_prop", 'prop = "no_anim", value = "unset"')
    h["workspace"] = here
    h["center"] = h["start"] if h["floating"] else [h["area"][0 if entered == "left" else 2], h["center"][1]]
    write_json(self.path, h)
    if h["floating"]:
      self.move(0, 0)
    self.drop()
