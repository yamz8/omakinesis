"""Pick up the active window, carry it with the hand, and put it down or throw it to the next workspace. Or take
it by its sides with both hands, and stretch it."""

import json
import os
import re

from .track import read_json, runtime_folder, write_json


class Carry:
  SPAN = 3.5    # how many hand sizes the hand moves to cross the whole screen, about 35 cm
  LARGEST = 0.6  # of the screen; a larger tile shrinks while it is carried, or there would be nowhere to go

  EDGE = 6       # pixels that keep the border of a whole screen on the screen
  LOOSE = 0.3    # hand sizes that a closed hand moves before the window comes loose: until then it was only chosen
  NEXT = 0.05    # of the screen, that a pointing hand is out of a window before it is the turn of the next one
  OVER = 0.05    # of the screen, that the middle of a window is pushed past the edge to go to the next workspace
  SMALLEST = 0.4  # of its size, for a window that both hands push together
  LEAST = 0.12    # of the screen, that every neighbour of a stretched window keeps
  WIDEST = 0.8    # of the screen, for one they pull apart; more would crush its neighbours, and full screen comes next

  preview = False
  persistent = True
  fullscreen = True
  allowed = None      # practice checks each window and its current workspace
  destination = None  # practice has a fixed set of workspaces

  def __init__(self, desktop, sleep=None):
    self.ask, self.locked = desktop.ask, getattr(desktop, "locked", lambda: True)
    self.path = runtime_folder() / "held.json" if self.persistent else None
    saved = read_json(self.path) if self.path else None
    self.held = saved if self._valid_record(saved) else None
    if self.path and not self.held:
      self.path.unlink(missing_ok=True)  # a half-written record from an old version
    self.loose = self.recovering = bool(self.held)
    self.sides = None
    self.forget()

  @staticmethod
  def _address(w):
    return w and re.fullmatch("0x[0-9a-fA-F]+", str(w.get("address", "")))

  def _valid_record(self, saved):
    def pair(x):
      return isinstance(x, list) and len(x) == 2 and all(type(v) in (float, int) for v in x)
    return (isinstance(saved, dict) and self._address(saved) and type(saved.get("floating")) is bool
            and pair(saved.get("start")) and pair(saved.get("size")))

  def _get(self, what):
    return json.loads(self.ask(f"j/{what}"))

  def _usable(self, w):
    if not self._address(w) or w.get("hidden") or w.get("workspace", {}).get("id", -1) < 1:
      return False
    return not self.allowed or self.allowed(w, self._get("activeworkspace").get("id"))

  def _matches(self, w, h):
    # Window addresses can be reused by other processes or by a restarted compositor.
    return (w.get("address") == h["address"] and (not h.get("pid") or w.get("pid") == h["pid"])
            and (not h.get("instance") or h["instance"] == os.getenv("HYPRLAND_INSTANCE_SIGNATURE")))

  def _current(self, h):
    """Return the verified client so its geometry can be reused until the next write."""
    w = self._get("activewindow")
    if self.preview and w.get("address") != h["address"]:
      w = next((c for c in self._get("clients") if self._matches(c, h)), {})
    if (self._usable(w) and self._matches(w, h) and w["workspace"]["id"] == h["workspace"]
        and self._get("activeworkspace").get("id") == h["workspace"]
        # A monitor may have moved, been re-scaled or disconnected mid-gesture.
        and ("area" not in h or self._area(self._monitor(w)) == h["area"]) and not self.locked()):
      return w

  def _dispatch(self, command):
    # All writes, including recovery, use this boundary. Preview is strictly read-only.
    return self.preview or self.ask("dispatch hl.dsp." + command) == "ok"

  def _window(self, action, values, restore=False):
    h = self.held
    if not restore and not self._current(h):
      return False
    return self._dispatch(f'window.{action}({{ window = "address:{h["address"]}", {values} }})')

  def _pointed(self):
    """The pointed window, with both the active and selected client in scope."""
    w = self._get("activewindow")
    if not self._usable(w):
      self.forget()
      return None
    if self.chosen and w["address"] != self.chosen:
      w = next((x for x in self._get("clients") if x["address"] == self.chosen
                and x["workspace"].get("id") == w["workspace"]["id"] and self._usable(x)), w)
    return w

  @staticmethod
  def _identity(w):
    return dict(address=w["address"], pid=w.get("pid"), workspace=w["workspace"]["id"])

  def point(self, right, down):
    """Open hands moved this far: on to the next window, when they came to one."""
    w = self._pointed()
    if not w:
      return
    self._marked = self._identity(w)
    if w["fullscreen"]:
      return
    x1, y1, x2, y2 = self._area(self._monitor(w))
    # From the middle of the active window, and as far as a window would be carried by the same movement.
    x, y = self.pointer or [w["at"][i] + w["size"][i] / 2 for i in (0, 1)]
    scale = (x2 - x1) / self.SPAN
    self.pointer = x, y = min(max(x + right * scale, x1), x2), min(max(y + down * scale, y1), y2)

    def outside(c):
      return max(max(c["at"][i] - p, p - c["at"][i] - c["size"][i], 0) for i, p in enumerate((x, y)))

    if w["floating"] and not outside(w):
      return
    others = [c for c in self._get("clients") if c["workspace"].get("id") == w["workspace"]["id"] and c["address"] != w["address"]
              and not c.get("hidden") and not c["pinned"] and not c["grouped"] and self._usable(c)]
    if above := [c for c in others if c["floating"] and not outside(c)]:
      self._marked = self._identity(min(above, key=lambda c: c.get("focusHistoryID", 0)))
      self.chosen = self._marked["address"]
    elif tiles := [c for c in others if not c["floating"]]:
      # The nearest, since the edge of the screen and the gaps belong to none.
      tile = min(tiles, key=outside)
      if outside(w) - outside(tile) >= self.NEXT * (x2 - x1):
        self._marked = self._identity(tile)
        self.chosen = tile["address"]

  def forget(self):
    self.chosen = self.pointer = self._marked = None

  def _take(self, w):
    """From here on it is the active window."""
    chosen, marked = self.chosen, self._marked
    self.forget()
    identity = self._identity(w)
    if self.locked() or (chosen and chosen != w["address"]) or (marked and marked != identity):
      return False  # the target changed while the hand was closing
    if chosen and not self._dispatch(f'focus({{ window = "address:{chosen}" }})'):
      return False
    return bool(self._current(identity))

  def _next(self):
    """The window a grab would take, or None."""
    w = self._pointed()
    if not w or w["fullscreen"] or w["pinned"] or w["grouped"]:
      return None
    return w

  def _monitor(self, w):
    for monitor in self._get("monitors"):
      if monitor["id"] == w["monitor"]:
        return monitor
    raise OSError("The window's monitor is no longer connected.")

  def target(self):
    """Where on its screen the window is that a grab would take: left, top, width, height."""
    if w := self._next():
      m = self._monitor(w)
      return [w["at"][0] - m["x"], w["at"][1] - m["y"], *w["size"]]

  def _area(self, m):
    """What a monitor has for windows: left, top, right, bottom."""
    width, height = self._screen(m)
    left, top, right, bottom = m["reserved"]
    return [m["x"] + left, m["y"] + top, m["x"] + width - right, m["y"] + height - bottom]

  def _screen(self, m):
    """The size of a monitor as windows count it."""
    width, height = m["width"] / m["scale"], m["height"] / m["scale"]
    return (height, width) if m["transform"] % 2 else (width, height)

  def around(self):
    """Where the window for both hands is on its screen: left, top, width, height. A whole screen is drawn just inside
    its edge."""
    if self.preview and self.sides:
      h = self.sides
      if h["full"]:
        width, height = self._screen(h["monitor"])
        return [self.EDGE, self.EDGE, round(width) - 2 * self.EDGE, round(height) - 2 * self.EDGE]
      return self._preview_rect(h["monitor"], h["center"], h["result"])
    if w := self._pointed():
      m = self._monitor(w)
      if w["fullscreen"]:
        width, height = self._screen(m)
        return [self.EDGE, self.EDGE, round(width) - 2 * self.EDGE, round(height) - 2 * self.EDGE]
      return [w["at"][0] - m["x"], w["at"][1] - m["y"], *w["size"]]

  def hold(self) -> bool:
    """Take the window by its two sides."""
    w = self._pointed()
    if not w or w["pinned"] or w["grouped"] or (w["fullscreen"] and not self.fullscreen) or not self._take(w):
      return False
    monitor = self._monitor(w)
    area = self._area(monitor)
    x1, y1, x2, y2 = area
    room = [x2 - x1, y2 - y1]
    self.sides = dict(address=w["address"], pid=w.get("pid"), monitor=monitor, area=area, result=w["size"], workspace=w["workspace"].get("id"), floating=w["floating"], began=bool(w["fullscreen"]), full=bool(w["fullscreen"]),
                      mode="maximized" if w["fullscreen"] == 1 else "fullscreen", size=w["size"], signs=[0, 0],
                      center=[w["at"][i] + w["size"][i] / 2 for i in (0, 1)], room=room, least=[self.LEAST * x for x in room], most=[*room])
    return True

  def pull(self, part) -> bool:
    """Its size, from how far the hands went apart: 1 is full screen, and less than 0 makes it smaller. A window that
    was full screen only goes back to its place. False when the window is gone."""
    h = self.sides
    # The way back is a little further, or a hand that trembles would switch it on and off.
    full = part > (-0.4 if h["full"] else -0.2) if h["began"] else part >= (0.75 if h["full"] else 1)
    full = self.fullscreen and full
    if full != h["full"]:
      if full and not h["began"] and not self._grow(h["size"]):
        return False
      action = "set" if full else "unset"
      if not self._current(h) or not self._dispatch(f'window.fullscreen({{ window = "address:{h["address"]}", mode = "{h["mode"]}", action = "{action}" }})'):
        return False
      h["full"] = full
    if not full and not h["began"]:
      part = max(-1, min(1, part))
      return self._grow([a + (max(a, b * self.WIDEST) - a) * part if part > 0 else a * (1 + part * (1 - self.SMALLEST)) for a, b in zip(h["size"], h["room"])])
    return bool(self._current(h))

  def _neighbours(self):
    h = self.sides
    return [w for w in self._get("clients") if w["workspace"].get("id") == h["workspace"] and w["address"] != h["address"] and not w["floating"] and not w.get("hidden")]

  def _grow(self, size):
    h = self.sides
    current = self._current(h)
    if not current:
      return False
    target = f'window = "address:{h["address"]}"'
    if self.preview:
      h["result"] = [round(x) for x in size]
      return True
    if h["floating"]:
      size = [round(x) for x in size]
      if current["size"] != size:
        if not self._dispatch(f'window.resize({{ {target}, x = {size[0]}, y = {size[1]} }})'):
          return False
        current = self._current(h)
      return self._position(h, size, current)
    for axis in (0, 1):
      # A step moves the line between two tiles, so on its far side the window gets smaller. Which side it is on
      # shows in what the first step does.
      def move(by):
        if not self._current(h) or not self._dispatch(f'window.resize({{ {target}, x = {by if axis == 0 else 0}, y = {by if axis else 0}, relative = true }})'):
          return None
        after = self._get("activewindow")
        return after["size"][axis] if self._matches(after, h) else None

      for sign in (h["signs"][axis],) if h["signs"][axis] else (1, -1):
        current = self._get("activewindow")
        if not self._matches(current, h):
          return False
        now = current["size"][axis]
        step = round(min(size[axis], h["most"][axis]) - now)
        if abs(step) < 3:
          break
        if (after := move(step * sign)) is None:
          return False
        moved = after - now
        if moved:
          h["signs"][axis] = sign if moved * step > 0 else -sign
          if moved * step < 0:
            # The divider may have clamped the first step. Correct only the
            # distance actually moved, then go the requested distance.
            if (after := move((step - moved) * h["signs"][axis])) is None:
              return False
            moved = after - now
          # Its neighbours stay usable: what one of them lacks is given back.
          if moved <= 0:
            break
          lacks = h["least"][axis] - min([w["size"][axis] for w in self._neighbours()], default=h["least"][axis])
          if lacks > 0:
            if (after := move(-round(min(moved, lacks)) * h["signs"][axis])) is None:
              return False
            h["most"][axis] = after
          break
        # Nothing moved: this way the line is at its end already, so it is tried the other way.

    return True

  def leave(self) -> str:
    """Let go of both sides. The window stays as it is; says what became of it."""
    h, self.sides = self.sides, None
    if h["full"] != h["began"]:
      return "full screen" if h["full"] else "back from full screen"
    now = dict(address=h["address"], size=h["result"]) if self.preview else self._get("activewindow")
    if h["full"] or now.get("address") != h["address"]:
      return "the same"
    change = now["size"][0] * now["size"][1] - h["size"][0] * h["size"][1]
    return "bigger" if change > 0 else "smaller" if change < 0 else "the same"

  def lift(self) -> bool:
    """A closed hand has the window. It leaves its place when the hand moves."""
    w = self._next()
    if not w or self.held or (self.path and self.path.exists()) or not self._take(w):
      return False
    m = self._monitor(w)
    area = self._area(m)
    size = w["size"]
    if not w["floating"]:
      size = [int(min(size[0], (area[2] - area[0]) * self.LARGEST)), int(min(size[1], (area[3] - area[1]) * self.LARGEST))]
    center = [w["at"][i] + w["size"][i] / 2 for i in (0, 1)]
    self.held = dict(address=w["address"], pid=w.get("pid"), instance=os.getenv("HYPRLAND_INSTANCE_SIGNATURE"),
                     floating=w["floating"], workspace=w["workspace"]["id"], area=area, size=size,
                     start=center, center=center, screen=[m["x"], m["y"]], place=[*w["at"], *w["size"]])
    self.loose, self.across = False, 0.5
    return True

  def _loosen(self):
    h = self.held
    if not self._current(h):
      return False
    if self.path:
      write_json(self.path, h)
    self.loose = True
    return h["floating"] or (self._window("float", 'action = "on"') and
                             self._window("resize", f'x = {h["size"][0]}, y = {h["size"][1]}'))

  @staticmethod
  def _on_screen(area, center, size):
    """Keep the whole floating window in view, or its top left if it exceeds the monitor."""
    return [round(max(area[i], min(center[i] - size[i] / 2, area[i + 2] - size[i]))) for i in (0, 1)]

  def _position(self, h, size, current):
    if not current:
      return False
    x, y = self._on_screen(h["area"], h["center"], size)
    return current["at"] == [x, y] or self._dispatch(f'window.move({{ window = "address:{h["address"]}", x = {x}, y = {y} }})')

  def move(self, right, down) -> bool:
    """Where the window is now, from how far the hand went since the grab. False when the window is gone."""
    h = self.held
    if not self.loose:
      if max(abs(right), abs(down)) < self.LOOSE:
        return bool(self._current(h))
      if not self._loosen():
        self.cancel()
        return False
    x1, y1, x2, y2 = h["area"]
    scale = (x2 - x1) / self.SPAN
    self.across = (h["start"][0] + right * scale - x1) / (x2 - x1)  # of the screen, also past its edges
    h["center"] = [min(max(h["start"][0] + right * scale, x1), x2), min(max(h["start"][1] + down * scale, y1), y2)]
    if self._position(h, h["size"], self._current(h)):
      return True
    self.cancel()
    return False

  def over(self) -> str:
    """The edge that the window was pushed over, left or right."""
    return self.leads("right" if self.across > 1 + self.OVER else "left" if self.across < -self.OVER else "")

  def leads(self, side) -> str:
    """The same side, or "" when no workspace is there."""
    if side not in ("left", "right") or not self.held:
      return ""
    here = self.held["workspace"]
    if self.destination:
      return side if self.destination(here, side) else ""
    return "" if side == "left" and here == 1 else side

  def edge(self, side):
    """The bar that shows where the window would go: left, top, width, height."""
    x1, y1, x2, y2 = self.held["area"]
    wide = round((x2 - x1) * 0.06)
    return [round((x1 if side == "left" else x2 - wide) - self.held["screen"][0]), round(y1 - self.held["screen"][1]), wide, round(y2 - y1)]

  def _landing(self):
    """The tile nearest to the window, which may be across a gap, and the nearest side of it: that is where the
    window goes. None on another workspace, and in a layout that decides for itself."""
    h = self.held
    here = self._get("activeworkspace")
    if here.get("id") != h["workspace"] or here.get("tiledLayout", "dwindle") != "dwindle":
      return None
    tiles = [w for w in self._get("clients") if w["workspace"].get("id") == h["workspace"]
             and not w["floating"] and w["address"] != h["address"] and self._usable(w)]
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
    if not self.loose:
      x, y, *size = h["place"]
      return [x - h["screen"][0], y - h["screen"][1], *size]
    if h["floating"] or not (landing := self._landing()):
      if self.preview:
        x, y = self._on_screen(h["area"], h["center"], h["size"])
        return [x - h["screen"][0], y - h["screen"][1], *h["size"]]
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

  def _clear(self):
    if self.path and self.loose:
      self.path.unlink(missing_ok=True)
    self.held = None
    self.loose = self.recovering = False

  def cancel(self):
    """Restore only the captured client, never the cursor, workspace or focus."""
    self.forget()
    self.sides = None
    return self._finish(restore=True)

  def drop(self):
    return self._finish(restore=self.recovering)

  def _finish(self, restore):
    h = self.held
    if not h or not self.loose or self.preview:
      self._clear()
      return True
    # Never recover by address alone when a recorded process or compositor no longer matches.
    w = next((w for w in self._get("clients") if self._matches(w, h)), None)
    if not w or (self.allowed and not self.allowed(w, w["workspace"].get("id"))):
      self._clear()
      return False
    restore = restore or not self._current(h)
    self.recovering = True
    if h["floating"]:
      if restore:
        # After a throw the client might be on another, smaller monitor.
        area = self._area(self._monitor(w))
        x, y = self._on_screen(area, h["start"], h["size"])
        if not self._window("move", f'x = {x}, y = {y}', restore=True):
          raise OSError("Could not restore the floating window. Its original position is saved for retry.")
    else:
      if not restore:
        try:
          self._aim()
        except (KeyError, ValueError, TypeError, OSError) as error:
          print(f"could not choose where the window goes: {error!r}", flush=True)
      if not self._window("float", 'action = "off"', restore=True):
        raise OSError("Could not return the window to tiling. Its recovery record is saved for retry.")
    self._clear()
    return True

  def _aim(self):
    """Choose the nearest side of the tile under the held window."""
    h = self.held
    if not self._current(h):
      return
    x, y = (min(round(at), end - 1) for at, end in zip(h["center"], h["area"][2:]))
    if not self._dispatch(f"cursor.move({{ x = {int(x)}, y = {int(y)} }})"):
      return
    landing = self._landing()
    if landing and landing[1] and self._current(h):
      self._dispatch(f'layout("preselect {landing[1]}")')

  def throw(self, side):
    """Use the compositor's native transition. The window never has to move off-screen."""
    h = self.held
    if not self.leads(side):
      self.drop()
      return False
    if not self._current(h):
      self.cancel()
      return False
    if self.preview:
      self._clear()
      return True
    if not self.loose and not self._loosen():
      self.cancel()
      return False
    target = self.destination(h["workspace"], side) if self.destination else None
    if self.destination and (type(target) is not int or target < 1 or target == h["workspace"]):
      self.cancel()
      return False
    where = target or ("r+1" if side == "right" else "r-1")
    self.recovering = True
    if not self._window("move", f'workspace = "{where}"'):
      self.cancel()
      return False
    w = self._get("activewindow")
    here = self._get("activeworkspace").get("id")
    if (not self._matches(w, h) or not here or here == h["workspace"] or w["workspace"].get("id") != here
        or (target and target != here) or not self._usable(w)):
      self.cancel()
      return False
    h["workspace"] = here
    area = h["area"] = self._area(self._monitor(w))
    if h["floating"]:
      x, y = self._on_screen(area, h["start"], h["size"])
      if not self._window("move", f'x = {x}, y = {y}'):
        self.cancel()
        return False
    else:
      h["center"] = [area[0 if side == "right" else 2], max(area[1], min(area[3], h["center"][1]))]
    self.recovering = False
    return self.drop()


class PreviewCarry(Carry):
  """Read layout for previews without loading recovery state or dispatching commands."""
  preview = True
  persistent = False

  def _preview_rect(self, monitor, center, size):
    x, y = self._on_screen(self._area(monitor), center, size)
    return [x - monitor["x"], y - monitor["y"], *size]


class PracticeCarry(Carry):
  """Disposable lesson windows have no recovery file and start with no permissions."""
  persistent = False

  def allowed(self, window, workspace):
    return False

  def destination(self, workspace, side):
    return None
