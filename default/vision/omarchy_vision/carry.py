"""Pick up the active window, carry it with the hand, and put it down."""

import json

from .track import runtime_folder


class Carry:
  SPAN = 3.5    # how many hand sizes the hand moves to cross the whole screen, about 35 cm
  LARGEST = 0.6  # of the screen; a larger tile shrinks while it is carried, or there would be nowhere to go

  def __init__(self, desktop):
    self.ask = desktop.ask
    self.path = runtime_folder() / "held.json"  # so that a window still goes back if this program is killed
    self.held = json.loads(self.path.read_text()) if self.path.exists() else None

  def _get(self, what):
    return json.loads(self.ask(f"j/{what}"))

  def _window(self, action, values) -> bool:
    return self.ask(f'dispatch hl.dsp.window.{action}({{ window = "address:{self.held["address"]}", {values} }})') == "ok"

  def lift(self) -> bool:
    w = self._get("activewindow")
    # A special workspace, such as the scratchpad, has no number in some Hyprland versions and a negative one in others.
    if not w or w["fullscreen"] or w["pinned"] or w["grouped"] or w["workspace"].get("id", -1) < 0:
      return False
    m = next(m for m in self._get("monitors") if m["id"] == w["monitor"])
    width, height = m["width"] / m["scale"], m["height"] / m["scale"]
    if m["transform"] % 2:
      width, height = height, width
    left, top, right, bottom = m["reserved"]
    area = [m["x"] + left, m["y"] + top, m["x"] + width - right, m["y"] + height - bottom]
    size = w["size"]
    if not w["floating"]:
      size = [int(min(size[0], (area[2] - area[0]) * self.LARGEST)), int(min(size[1], (area[3] - area[1]) * self.LARGEST))]
    center = [w["at"][i] + w["size"][i] / 2 for i in (0, 1)]
    self.held = dict(address=w["address"], floating=w["floating"], workspace=w["workspace"]["id"], area=area, size=size,
                     start=center, center=center)
    self.path.write_text(json.dumps(self.held))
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

  def _side(self, tiles) -> str:
    """The nearest edge of the nearest tile, which may be across a gap: that is where the window goes."""
    x, y = self.held["center"]
    def places(t):
      return (x - t["at"][0]) / t["size"][0], (y - t["at"][1]) / t["size"][1]
    def outside(t):
      return sum(max(0, -part, part - 1) * size for part, size in zip(places(t), t["size"]))
    if not tiles:
      return ""
    across, down = places(min(tiles, key=outside))
    return min((across, "l"), (1 - across, "r"), (down, "u"), (1 - down, "d"))[1]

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
    tiles = [w for w in self._get("clients") if w["workspace"].get("id") == h["workspace"]
             and not w["floating"] and w["address"] != h["address"]]
    self.ask(f'dispatch hl.dsp.cursor.move({{ x = {round(h["center"][0])}, y = {round(h["center"][1])} }})')
    if side := self._side(tiles):
      self.ask(f'dispatch hl.dsp.layout("preselect {side}")')
