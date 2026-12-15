"""Switch workspaces with a head tilt. Runs in the background from `omarchy-vision on` until `off`."""

import json
import os
from pathlib import Path
import socket
import statistics
import subprocess
import time

from .decide import Tilt
from .track import SLOW, Camera, restore_controls, runtime_folder

DEFAULTS = {"angle": 16, "hold": 0.8, "reverse": False, "camera": "/dev/video0"}
LIMITS = {"angle": (8, 40), "hold": (0.3, 3)}


def settings_path() -> Path:
  return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "omarchy" / "vision.json"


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
  if type(values["reverse"]) is not bool:
    raise RuntimeError(f"reverse in {path} must be true or false.")
  return values


class State:
  """What the bar and the ring show: a small file, written only when something changed."""

  def __init__(self):
    self.path, self.now = runtime_folder() / "state.json", {}

  def show(self, **changes):
    after = self.now | changes
    if after != self.now:
      self.now = after
      # Replaced in one step, so the shell never reads half a file.
      new = self.path.with_suffix(".new")
      new.write_text(json.dumps(after))
      new.replace(self.path)


class Hyprland:
  def ask(self, command) -> str:
    base = Path(os.environ["XDG_RUNTIME_DIR"]) / "hypr" / os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
    with socket.socket(socket.AF_UNIX) as s:
      s.settimeout(2)
      s.connect(str(base / ".socket.sock"))
      s.sendall(command.encode())
      answer = b""
      while part := s.recv(4096):
        answer += part
    return answer.decode()

  def locked(self) -> bool:
    return bool(json.loads(self.ask("j/locked"))["locked"])

  def switch(self, step):
    self.ask(f'dispatch hl.dsp.focus({{ workspace = "r{step}" }})')


class Live:
  CHECK = 1.0     # seconds between looks at the lock screen
  ALONE = 5.0     # seconds without a face before looking less often
  CALM = 1.5      # seconds of a still head that set the center
  RETRY = 300.0   # seconds between attempts to speed up a camera that became slow

  def __init__(self, options, desktop, state, camera=Camera, clock=time.monotonic, sleep=time.sleep):
    self.options, self.desktop, self.state = options, desktop, state
    self.camera, self.clock, self.sleep = camera, clock, sleep
    self.tilt = None
    self.still = []
    self.count = self.skipped = 0
    self.seen = 0.0
    self.switches = self.cancelled = 0

  def skip(self) -> bool:
    """A still head needs 10 pictures a second, a moving one all of them, and an empty chair 3."""
    self.count += 1
    if self.clock() - self.seen > self.ALONE:
      every = 10
    elif self.tilt and self.tilt.value is not None and abs(self.tilt.value) >= self.tilt.release:
      every = 1
    else:
      every = 3
    return self.count % every != 0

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
    self.still = [x for x in self.still if s.t - x.t < self.CALM + 0.2] + [s]
    rolls, yaws = [x.roll for x in self.still], [x.yaw for x in self.still]
    if s.t - self.still[0].t >= self.CALM and max(rolls) - min(rolls) < 6 and max(yaws) - min(yaws) < 10:
      self.tilt = Tilt(angle=self.options["angle"], hold=self.options["hold"])
      self.tilt.center(statistics.median(rolls), statistics.median(yaws))

  def feed(self, s):
    if s.roll is not None:
      self.seen = s.t
    if self.tilt is None:
      self.find_center(s)
      self.state.show(phase="watching" if self.tilt else self.missing(s) or "starting", side="", progress=0)
      return
    unfinished = self.state.now.get("side") and self.state.now["progress"] < 1
    event = self.tilt.feed(s)
    if event:
      side = event.partition("-")[2]
      # The lock screen may have come up since the last look.
      if not self.desktop.locked():
        self.desktop.switch("+1" if (side == "right") != self.options["reverse"] else "-1")
        self.switches += 1
        print(f"tilt {side}", flush=True)
        self.state.show(side=side, progress=1, switches=self.switches)
      return
    if self.tilt.side:
      self.state.show(phase="watching", side=self.tilt.side, progress=round(self.tilt.progress, 2))
      return
    if unfinished:
      self.cancelled += 1
    self.state.show(phase=self.missing(s) or "watching", side="", progress=0, cancelled=self.cancelled)

  def watch(self):
    """One stretch with the camera on. Returns when the screen locks or the camera has to be opened again."""
    self.tilt, self.still, self.seen = None, [], self.clock()
    self.state.show(phase="starting", side="", progress=0)
    with self.camera(self.options["camera"], hand=False) as camera:
      checked = opened = self.clock()
      pictures = camera.pictures
      slow = 0
      for s in camera.samples(self.skip):
        self.feed(s)
        now = self.clock()
        if now - checked < self.CHECK:
          continue
        # The room got dark and the webcam slowed down: opening it again picks the fast settings.
        slow = slow + 1 if (camera.pictures - pictures) / (now - checked) < SLOW and not camera.dim else 0
        checked, pictures = now, camera.pictures
        if self.desktop.locked() or (slow >= 5 and now - opened > self.RETRY):
          return

  def run(self):
    began = self.clock()
    self.state.show(phase="starting", side="", progress=0, switches=0, cancelled=0)
    try:
      while True:
        if self.desktop.locked():
          self.state.show(phase="paused", side="", progress=0)
          self.sleep(self.CHECK)
        else:
          self.watch()
    finally:
      minutes = (self.clock() - began) / 60
      print(f"ran {minutes:.0f} min, {self.switches} switches, {self.cancelled} tilts not held to the end", flush=True)


def run() -> int:
  state = State()
  try:
    options = settings()
    Live(options, Hyprland(), state).run()
  except KeyboardInterrupt:
    return 0
  except (RuntimeError, OSError) as error:
    print(error, flush=True)
    subprocess.run(["omarchy-notification-send", "Head tilt stopped", str(error)])
    return 1
  finally:
    state.show(phase="off", side="", progress=0)


def clean() -> int:
  """After the background program ended in any way, even killed: the camera as it was, and the bar says off."""
  restore_controls(settings_device())
  State().show(phase="off", side="", progress=0)
  return 0


def settings_device() -> str:
  try:
    return settings()["camera"]
  except RuntimeError:
    return DEFAULTS["camera"]
