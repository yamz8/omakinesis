"""Switch workspaces with a head tilt and carry windows by hand. Runs in the background from `omakinesis on` until `off`."""

from dataclasses import replace
from functools import partial
import json
import os
from pathlib import Path
import signal
import socket
import statistics
import subprocess
import time
import traceback

from . import cameras
from .carry import Carry
from .decide import Grab, Point, Sample, Stretch, Tilt
from .guard import Paused, Unseen, protected_camera
from .track import Movement, SLOW, read_json, restore_controls, runtime_folder, write_json

DEFAULTS = {"tilt": True, "grab": False, "throw": False, "stretch": False, "fullscreen": False, "hand_scale": 1.0, "angle": 16, "hold": 0.8, "reverse": False, "camera": "auto"}
PLUGIN = "yamz8.omakinesis"
LIMITS = {"hand_scale": (0.5, 2.0), "angle": (8, 40), "hold": (0.3, 3)}


def settings_path() -> Path:
  return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "omarchy" / "omakinesis.json"


def settings() -> dict:
  path = settings_path()
  if not path.exists():
    return dict(DEFAULTS)
  try:
    values = DEFAULTS | json.loads(path.read_text())
  except (ValueError, TypeError) as error:
    raise RuntimeError(f"{path} is not valid: {error}")
  for name, (low, high) in LIMITS.items():
    if type(values[name]) not in (int, float) or not low <= values[name] <= high:
      raise RuntimeError(f"{name} in {path} must be a number from {low} to {high}.")
  for name in ("tilt", "grab", "throw", "stretch", "fullscreen", "reverse"):
    if type(values[name]) is not bool:
      raise RuntimeError(f"{name} in {path} must be true or false.")
  if type(values["camera"]) is not str or not values["camera"]:
    raise RuntimeError(f"camera in {path} must be auto, a name or a /dev path.")
  if not values["tilt"] and not values["grab"]:
    raise RuntimeError("Head tilt and grab are both switched off.")
  return values


class State:
  """What the bar and the ring show: a small file, written only when something changed."""

  def __init__(self):
    self.path, self.now = runtime_folder() / "state.json", {}

  def show(self, **changes):
    after = self.now | changes
    if after != self.now:
      self.now = after
      write_json(self.path, after)


class Hyprland:
  def ask(self, command) -> str:
    base = Path(os.environ["XDG_RUNTIME_DIR"]) / "hypr" / os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
    with socket.socket(socket.AF_UNIX) as s:
      s.settimeout(2)
      s.connect(str(base / ".socket.sock"))
      s.sendall(command.encode())
      answer = bytearray()
      while part := s.recv(4096):
        answer.extend(part)
    return answer.decode()

  def locked(self) -> bool:
    return bool(json.loads(self.ask("j/locked"))["locked"])

  def shown(self) -> bool:
    """Ask the actual widget. An enabled plugin need not have a visible bar."""
    try:
      reply = subprocess.run(["omarchy-shell", PLUGIN, "visible"], capture_output=True, text=True, timeout=1)
      return reply.returncode == 0 and reply.stdout.strip() == "yes"
    except (OSError, subprocess.TimeoutExpired):
      return False

  def tell(self, title, text):
    try:
      subprocess.run(["omarchy-notification-send", title, "--body-text", text], timeout=2)
    except (OSError, subprocess.TimeoutExpired) as error:
      print(f"Could not show notification: {error}", flush=True)

  def switch(self, step):
    return self.ask(f'dispatch hl.dsp.focus({{ workspace = "r{step}" }})') == "ok"


class Live:
  FRESH = 0.5     # maximum gap between active hand samples or age of a model result
  IDLE_GAP = Movement.LONGEST + FRESH  # allow deliberate idle sampling, but not a stalled camera
  CHECK = 1.0     # seconds between looks at the lock screen
  ALONE = 5.0     # seconds without a face before looking less often
  CALM = 1.5      # seconds of a still head that set the center
  RETRY = 300.0   # seconds between attempts to speed up a camera that became slow
  STEADY = 30.0   # seconds a camera has to work before losing it counts as new
  TRIES = 5       # times that a camera which is there may fail, one after the other
  SECOND = 0.2    # seconds between looks for a second hand while a palm is up

  def __init__(self, options, desktop, state, camera=None, clock=time.monotonic, sleep=time.sleep, carry=Carry, plugged=cameras.plugged, preview=False):
    self.options, self.desktop, self.state = options, desktop, state
    self.camera = camera or partial(protected_camera, desktop, two_hands=options["stretch"])
    self.clock, self.sleep = clock, sleep
    self.supervised = camera is None
    self.preview = preview
    if preview:
      from .carry import PreviewCarry
      carry = PreviewCarry
    self.scale = options["hand_scale"]
    self.last_face = self.last_hand = self.last_frame = -10.
    self.second_grab = False
    self.plugged, self.lens_key, self.worked, self.gone, self.tries = plugged, "", False, False, 0
    self.faced = -1.0
    self.tilt = None
    self.grab, self.carry = (Grab(), carry(desktop)) if options["grab"] else (None, None)
    if self.carry:
      self.carry.fullscreen = options["fullscreen"]
    self.stretch, self.pointing, self.pointed = Stretch(), Point(), -1.0
    self.looked = self.paired = self.opened = -1.0
    self.still = []
    self.rate = 30.0
    self.seen = self.measured = 0.0
    self.switches = self.cancelled = self.grabs = self.throws = self.stretched = 0

  def did(self, what):
    """Said once for everything that a movement did."""
    self.state.show(action=what, actionId=self.state.now.get("actionId", 0) + 1)
    print(("Preview: " if self.preview else "") + what, flush=True)

  def switch(self, step):
    return self.preview or self.desktop.switch(step) is not False

  def cancel(self):
    """Abandon a gesture without choosing a tile or changing workspace."""
    if self.grab:
      self.grab.reset()
      self.stretch.reset()
      self.carry.cancel()
      self.carry.forget()
      self.second_grab = False
      self.state.show(hand="", palm=0, box=None, way="")

  def skip(self) -> bool:
    """A still head needs 10 pictures a second, a moving one or a hand all of them, and an empty chair 3."""
    now = self.clock()
    if self.grab and (self.grab.interested or self.stretch.interested):
      return False
    if now - self.seen > self.ALONE:
      wanted = 3
    elif self.tilt and self.tilt.value is not None and abs(self.tilt.value) >= self.tilt.release:
      return False
    else:
      # Without the head only the hand is looked for, and then in every one of them.
      wanted = 10 if self.options["tilt"] else 6
    # Counted in time, so that a camera with twice the pictures does not cost twice the work.
    if now - self.measured < 1 / wanted - 0.5 / self.rate:
      return True
    self.measured = now
    return False

  def missing(self, s) -> str:
    """Why nobody has been seen for a while."""
    if s.t - self.seen <= self.ALONE:
      return ""
    return "dark" if s.light is not None and s.light < 4 else "away"

  def find_center(self, s):
    """Nothing can switch until a still head, facing the screen, has shown what upright looks like."""
    if s.roll is None or s.yaw is None:
      self.still = []
      return
    if self.still and s.t - self.still[-1].t > self.FRESH:
      self.still = []
    self.still = [x for x in self.still if s.t - x.t < self.CALM + 0.2] + [s]
    rolls, yaws = [x.roll for x in self.still], [x.yaw for x in self.still]
    if s.t - self.still[0].t >= self.CALM and max(rolls) - min(rolls) < 6 and max(yaws) - min(yaws) < 10:
      self.tilt = Tilt(angle=self.options["angle"], hold=self.options["hold"])
      self.tilt.center(statistics.median(rolls), statistics.median(yaws))

  def hands(self, s) -> int:
    """How many hands to look for in the next picture. A second one matters only next to an open one, and looking
    for it when it isn't there would make a grab slow."""
    if not self.options["stretch"]:
      return 1
    if self.second_grab:
      return 2
    if s.reach and s.reach > Stretch.OPENED:
      self.opened = s.t
    if self.grab.holding or not (self.grab.interested or self.stretch.interested or s.t - self.opened < 0.5):
      return 1
    if s.t - self.paired >= 0.3:
      if s.t - self.looked < self.SECOND:
        return 1
      self.looked = s.t
    return 2

  def both(self, s) -> bool:
    """Two open palms, two closed hands that stretch the active window, and open hands again. True while they are in
    charge."""
    if self.grab.holding:
      self.stretch.reset()
      return False
    event = self.stretch.feed(s)
    if event in ("one", "other"):
      # Only one of them closed: that is a grab, next to a hand that is just there.
      self.second_grab = event == "other"
      self.grab.ready(self.selected_hand(s))
      return False
    if event == "hold":
      if self.desktop.locked() or not self.carry.hold():
        self.stretch.reset()
      else:
        self.did("hold")
    if self.carry.sides:
      if not self.carry.pull(self.stretch.pull * self.scale):
        self.cancel()
        return True
      if event == "release":
        self.let_go_of_sides()
    busy = self.stretch.interested
    if self.stretch.armed and s.other and min(s.reach or 0, s.other[4]) > Stretch.OPENED:
      # What both do together: pulling apart doesn't move the middle between them.
      self.point(s.t, "both", (s.hand_x + s.other[0]) / 2, ((s.hand_y or 0) + (s.other[1] or 0)) / 2, s.hand_size)
    if busy or event:
      self.grab.reset()
      hand = "spread" if self.stretch.holding else "ready" if self.stretch.armed else "palm" if busy else ""
      box = self.carry.around() if hand else None
      self.state.show(hand=hand if box else "", palm=round(self.stretch.progress, 1) if hand == "palm" else 0, box=box, way="")
    return busy or bool(event)

  def point(self, t, who, x, y, size):
    self.pointed = t
    dx, dy = self.pointing.feed(t, who, x, y, size)
    self.carry.point(dx * self.scale, dy * self.scale)

  def let_go_of_sides(self):
    self.stretch.reset()
    if self.carry and self.carry.sides:
      became = self.carry.leave()
      self.stretched += became != "the same"
      self.did(became)

  def selected_hand(self, s):
    """The second fist may be the one carrying, even as tracker order changes."""
    if not self.second_grab or not s.other:
      return s
    x, y, size, palm, reach = s.other
    if self.grab.interested and not self.grab.nearer(x, y, s):
      return s
    return replace(s, hand_x=x, hand_y=y, hand_size=size, palm=palm, reach=reach, pose="")

  def hand(self, s):
    """An open palm, a closed hand that carries the active window, and an open hand that lets go or throws it."""
    if s.other:
      self.paired = s.t
    if self.options["stretch"] and not self.second_grab and self.both(s):
      return
    s = self.selected_hand(s)
    if self.carry.held and self.options["throw"]:
      self.grab.over = self.carry.over()
    event = self.grab.feed(s)
    if not self.grab.interested:
      self.second_grab = False
    if event and event.startswith("throw"):
      # Release commits the last preview only. A flick without an arrow drops.
      if not self.options["throw"] or self.state.now.get("way") != event.partition("-")[2]:
        event = "drop"
    # A hand that is closing shifts a little, and that must not change the window.
    if self.grab.armed and not self.grab.holding and s.hand_x is not None and (s.reach or 0) > self.grab.opened:
      self.point(s.t, "one", s.hand_x, s.hand_y or 0, s.hand_size)
    elif not self.carry.held and s.t - self.pointed > 0.8:
      self.carry.forget()
    if event == "grab":
      if self.desktop.locked() or not self.carry.lift():
        self.cancel()
        return
      self.grabs += 1
      self.did("grab")
    elif event and event.startswith("throw") and self.carry.held:
      self.state.show(hand="", box=None, way="")
      if self.desktop.locked():
        self.cancel()
        return
      if self.carry.throw(event.partition("-")[2]) is not False:
        self.throws += 1
        self.did(event.replace("-", " "))
    elif event == "drop":
      self.let_go()
    elif self.carry.held and not self.carry.move(*(dx * self.scale for dx in self.grab.move)):
      self.cancel()
      return
    hand = "holding" if self.carry.held else "ready" if self.grab.armed and not self.grab.holding else "palm" if self.grab.progress > 0.3 else ""
    # Around the window that would be taken, and then around the place where it would land.
    way = (self.carry.over() or self.carry.leads(self.grab.flying)) if self.carry.held and self.options["throw"] else ""
    box = self.carry.edge(way) if way else self.carry.place() if self.carry.held else None if not hand else self.carry.around() if s.t - self.paired < 1 else self.carry.target()
    self.state.show(hand=hand, palm=round(self.grab.progress, 1) if hand == "palm" else 0, box=box, way=way, grabs=self.grabs)

  def let_go(self):
    if self.carry and self.carry.held and self.carry.drop() is not False:
      self.did("drop")

  def feed(self, s):
    if self.tilt and s.t - self.last_frame > self.IDLE_GAP:
      # A much later frame could already show a tilted head. Require a new
      # neutral hold without redefining upright from the returned posture.
      self.tilt.reset()
    if self.grab and (self.grab.interested or self.stretch.interested):
      if self.desktop.locked() or s.t - self.last_frame > self.FRESH:
        self.cancel()
        return
    self.last_frame = s.t
    if s.roll is not None:
      self.last_face = self.seen = s.t
    if s.hand_x is not None:
      self.last_hand = self.seen = s.t
    if self.grab:
      self.hand(s)
      if self.grab.engaged or self.stretch.armed or self.stretch.holding:
        # Reaching out moves the head too, and a hand can hide the face.
        s = Sample(t=s.t, light=s.light)
    if not self.options["tilt"]:
      self.state.show(phase=self.missing(s) or "watching")
      return
    if self.tilt is None:
      self.find_center(s)
      self.state.show(phase="watching" if self.tilt else self.missing(s) or "starting", side="", progress=0)
      return
    unfinished = self.state.now.get("side") and self.state.now["progress"] < 1
    event = self.tilt.feed(s)
    if event:
      side = event.partition("-")[2]
      # The lock screen may have come up since the last look.
      step = "+1" if (side == "right") != self.options["reverse"] else "-1"
      if not self.desktop.locked() and self.switch(step):
        self.switches += 1
        if self.preview:
          side = "right" if step == "+1" else "left"
        self.did(f"tilt {side}")
        self.state.show(side=side, progress=1, switches=self.switches)
      return
    if self.tilt.side:
      side = self.tilt.side
      if self.preview and self.options["reverse"]:
        side = "left" if side == "right" else "right"
      self.state.show(phase="watching", side=side, progress=min(0.99, round(self.tilt.progress, 2)))
      return
    if unfinished:
      self.cancelled += 1
    self.state.show(phase=self.missing(s) or "watching", side="", progress=0, cancelled=self.cancelled)

  def watch(self):
    """One stretch with the camera on. Returns when the screen locks or the camera has to be opened again."""
    self.tilt, self.still, self.seen = None, [], self.clock()
    self.last_face = self.last_hand = self.last_frame = -10.
    resuming = self.state.now.get("phase") in ("paused", "lost")
    self.state.show(phase="starting", side="", progress=0, face=None, handSeen=None, fps=0, action=None)
    try:
      # On unlock or reconnect a fullscreen overlay may still be appearing.
      # Give it the same grace as startup, before opening the device.
      for attempt in range(10):
        try:
          self.look_around()
          break
        except Unseen:
          if not resuming or attempt == 9:
            raise
          self.sleep(.1)
      self.look()
    except Paused:
      pass
    finally:
      self.cancel()

  def aim(self, camera, s):
    """What to look for in the next picture."""
    if self.grab:
      if camera.face:
        self.faced = s.t
      # Both in every picture would make a carried window follow only 15 times a second. Without the tilt, a face only
      # says that somebody is there.
      camera.face = not (self.grab.engaged or self.stretch.armed or self.stretch.holding) and (self.options["tilt"] or s.t - self.faced > 0.9)
      camera.hand = self.grab.interested or self.stretch.interested or not self.options["tilt"] or not camera.hand
      camera.hands = self.hands(s)
    # Centering and rearming both need consecutive readings. A picture per
    # second at rest would keep resetting the neutral hold after a lost face.
    if not self.options["tilt"]:
      still = True
    elif self.tilt is None:
      still = s.roll is None and s.t - self.seen > self.CALM
    else:
      still = self.tilt.value is None or self.tilt.centered
    camera.resting = still and not (self.grab and (self.grab.interested or self.stretch.interested))

  def look(self):
    with self.camera(self.options["camera"], hand=bool(self.grab)) as camera:
      checked = opened = self.clock()
      self.rate = getattr(camera, "rate", 30.0)
      slowest = SLOW * getattr(camera, "promised", 30.0)
      name, key = getattr(camera, "name", ""), getattr(camera, "key", "")
      if self.gone or self.lens_key not in ("", key):
        self.desktop.tell("Camera control", f"Now watching with {name}.")
      self.lens_key, self.gone = key, False
      self.state.show(camera=name)
      there, checks = self.plugged(), 0
      pictures = camera.pictures
      slow = 0
      for s in camera.samples(self.skip):
        self.worked = True
        if self.clock() - checked >= self.CHECK and self.desktop.locked():
          return
        # Capture timestamps may still be close together when inference stalls.
        # A delayed result cannot commit the last frame of a tilt or release.
        if self.clock() - s.t > self.FRESH:
          self.cancel()
          self.tilt, self.still = None, []
          self.state.show(phase="starting", side="", progress=0, face=False, handSeen=False)
          continue
        # The first frame after deliberate idle sampling can blur. Give the
        # tracker one prompt retry before treating it as a lost face. Never
        # extend an active hold or credit the idle interval toward one.
        if (self.tilt and self.tilt.centered and getattr(camera, "resting", False)
            and s.roll is None and s.hand_x is None and self.tilt.gap < s.t - self.last_face <= 1.4):
          camera.resting = False
          continue
        self.feed(s)
        self.aim(camera, s)
        now = self.clock()
        if now - checked < self.CHECK:
          continue
        # The room got dark and the webcam slowed down: opening it again picks the fast settings.
        slow = slow + 1 if (camera.pictures - pictures) / (now - checked) < slowest and not getattr(camera, "by_hand", camera.dim) else 0
        self.state.show(fps=round((camera.pictures - pictures) / (now - checked), 1),
                        face=now - self.last_face < 1.5 if self.options["tilt"] else None,
                        handSeen=now - self.last_hand < 1.5 if self.grab else None)
        checked, pictures = now, camera.pictures
        if now - opened > self.STEADY:
          self.tries = 0
        # A camera that was just plugged in needs a moment until it can be asked anything.
        if (now_there := self.plugged()) != there:
          there, checks = now_there, 4
        elif checks and not (self.carry and (self.carry.held or self.carry.sides)):
          checks -= 1
          if self.better(key):
            return
        if not self.supervised:
          self.look_around()
        if slow >= 5 and now - opened > self.RETRY:
          return

  def leaving(self) -> bool:
    return False

  def look_around(self):
    if not self.desktop.shown():
      raise Unseen("Omakinesis is no longer in the bar, so the camera is off.")

  def better(self, key) -> bool:
    """Whether another camera than this one should be used, now that something was plugged in."""
    try:
      return cameras.choose(cameras.connected(), self.options["camera"]).key != key
    except RuntimeError:
      return False

  def lost(self, error):
    """The camera is gone, or the computer slept. Another one takes over, or this waits for one."""
    waiting = isinstance(error, cameras.NoCamera)
    if not waiting:
      self.tries += 1
      if self.tries > self.TRIES:
        raise error
    elif not self.gone:
      self.gone = True
      self.desktop.tell("Camera control", "The camera is gone. It goes on when it is plugged in again.")
    self.state.show(phase="lost", side="", progress=0, fps=0, face=False, handSeen=False)
    there = self.plugged()
    # It looks again now and then in any case: a camera can be listed a moment before it can be used.
    for _ in range(10 if waiting else 1):
      self.sleep(self.CHECK)
      self.look_around()
      if self.plugged() != there or self.leaving():
        break

  def run(self):
    began = self.clock()
    if self.carry and self.carry.held:
      self.cancel()  # left behind when an earlier run was killed
    self.state.show(phase="starting", side="", progress=0, switches=0, cancelled=0, grabs=0, hand="", palm=0, box=None, way="")
    try:
      while True:
        if self.desktop.locked():
          self.state.show(phase="paused", side="", progress=0, fps=0, face=False, handSeen=False)
          self.look_around()
          self.sleep(self.CHECK)
        else:
          try:
            self.watch()
          except RuntimeError as error:
            # When it can't even start, the person should hear why.
            if not self.worked:
              raise
            self.lost(error)
    finally:
      minutes = (self.clock() - began) / 60
      print(f"ran {minutes:.0f} min, {self.switches} switches, {self.cancelled} tilts not held to the end, {self.grabs} windows carried, {self.throws} thrown, {self.stretched} stretched", flush=True)


def run(practice=None, preview=False, state=None) -> int:
  """Run only the selected mode. Practice never hands control to live mode."""
  state = state or State()
  desktop = Hyprland()
  # Sent by the buttons of the practice, which can be a moment late.
  for name in (signal.SIGUSR1, signal.SIGUSR2):
    signal.signal(name, signal.SIG_IGN)
  try:
    options = settings()
    if practice:
      practice(dict(options), desktop, state).run()
    else:
      Live(options, desktop, state, preview=preview).run()
  except KeyboardInterrupt:
    return 0
  except Exception as error:
    # It runs without a terminal, so whatever ends it has to be said on the screen.
    why = str(error)
    if isinstance(error, (RuntimeError, OSError, Unseen)):
      print(why, flush=True)
    else:
      traceback.print_exc()
      why = f"Something went wrong ({type(error).__name__}). For details: journalctl --user -u omakinesis"
    desktop.tell("Camera control stopped", why)
    return 1
  finally:
    state.show(phase="off", stopping=True, side="", progress=0, hand="", palm=0, box=None, way="")


def end_practice():
  """Its windows close, and the person is back where they were."""
  path = runtime_folder() / "learn.json"
  page = read_json(path) or {}
  (runtime_folder() / "hands.json").unlink(missing_ok=True)
  if page.get("on"):
    write_json(path, dict(on=False))
    home, base = page.get("home"), page.get("base")
    desktop = Hyprland()
    if type(home) is int and home > 0 and type(base) is int and not desktop.locked():
      if json.loads(desktop.ask("j/activeworkspace")).get("id") in range(base - 1, base + 2):
        desktop.ask(f'dispatch hl.dsp.focus({{ workspace = "{home}" }})')


def clean(mode="live") -> int:
  """After the background program ended in any way, even killed: the camera as it was, and the bar says off."""
  steps = [restore_controls]
  if mode == "live":
    steps.append(lambda: Carry(Hyprland()).cancel())
  if mode in ("learn", "live"):
    steps.append(end_practice)
  failed = False
  for step in steps:
    try:
      step()
    except Exception as error:
      failed = True
      print(f"Cleanup failed: {error}", flush=True)
  State().show(phase="off", mode="off", side="", progress=0, hand="", palm=0, box=None, way="")
  return int(failed)

