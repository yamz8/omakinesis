"""Which cameras are connected, which one to use, and what each can do. Nothing here turns a camera on."""

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import subprocess

NODES = Path("/sys/class/video4linux")
COLOR = {"MJPG", "YUYV"}  # a laptop's infrared camera for face unlock only offers grey


class NoCamera(RuntimeError):
  """The camera that is asked for is not connected."""


@dataclass
class Found:
  device: str
  name: str
  key: str  # which camera in which socket: it stays the same whatever /dev/video number it gets
  external: bool | None  # None when the computer doesn't say
  formats: frozenset = frozenset()

  @property
  def usable(self) -> bool:
    return bool(self.formats & COLOR)

  @property
  def place(self) -> str:
    return {True: "plugged in", False: "built in"}.get(self.external, "")


def ask(device, *what) -> str:
  return subprocess.run(["v4l2-ctl", "-d", device, *what], capture_output=True, text=True, timeout=2).stdout


def formats(device) -> frozenset:
  try:
    return frozenset(re.findall(r"'(\w+)'", ask(device, "--list-formats")))
  except subprocess.TimeoutExpired:
    # One unresponsive node must not prevent using or restoring another lens.
    return frozenset()


def plugged(root=NODES) -> list[str]:
  """What is connected right now, without asking any camera. It changes when one is plugged in or taken away."""
  return sorted(p.name for p in root.glob("video*"))


def connected(root=NODES, formats=formats) -> list[Found]:
  found = []
  for node in sorted(root.glob("video*"), key=lambda p: int(p.name[5:])):
    def read(path):
      try:
        return (path).read_text().strip()
      except OSError:
        return ""
    # The USB device is one or two folders above the video node, and knows whether it can be unplugged.
    usb = next((p for p in (node / "device").resolve().parents if (p / "idVendor").exists()), None)
    name = read(node / "name")
    if usb:
      ids = f"{read(usb / 'idVendor')}-{read(usb / 'idProduct')}"
      # The socket too, since two cameras of one model can have the same serial number.
      serial = hashlib.sha1(f"{read(usb / 'serial')} {name} {usb.name}".encode()).hexdigest()[:8]
      external = {"removable": True, "fixed": False}.get(read(usb / "removable"))
    else:
      ids, serial, external = "camera", hashlib.sha1(name.encode()).hexdigest()[:8], None
    device = f"/dev/{node.name}"
    found.append(Found(device, name, f"{ids}-{serial}", external, formats(device)))
  return found


def choose(found, wanted="auto") -> Found:
  """wanted: auto, a /dev path, or part of a camera's name."""
  usable = [c for c in found if c.usable]
  if not usable:
    raise NoCamera("No camera found.")
  if wanted == "auto":
    # A camera someone plugged in is there to be used, and sits where they look.
    return min(usable, key=lambda c: {True: 0, None: 1, False: 2}[c.external])
  if wanted.startswith("/"):
    match = [c for c in usable if Path(c.device).resolve() == Path(wanted).resolve()]
  else:
    match = [c for c in usable if wanted.lower() in c.name.lower()]
  if not match:
    names = ", ".join(dict.fromkeys(c.name for c in usable))
    raise NoCamera(f"The camera \"{wanted}\" is not connected. Connected: {names}.")
  return match[0]


def modes(device) -> list[tuple[str, int, int, float]]:
  """Every picture format, size and rate the camera offers."""
  found, fourcc, size = [], "", None
  for line in ask(device, "--list-formats-ext").splitlines():
    if match := re.search(r"\[\d+\]: '(\w+)'", line):
      fourcc, size = match[1], None
    elif "Size:" in line:
      match = re.search(r"Size: Discrete (\d+)x(\d+)", line)
      size = (int(match[1]), int(match[2])) if match else None
    elif size and (match := re.search(r"\((\d+(?:\.\d+)?) fps\)", line)):
      found.append((fourcc, *size, float(match[1])))
  return found


def best_mode(offered) -> tuple[str, int, int, float] | None:
  """The fastest, then the one nearest to 800x600. The tracking needs no more than 640x480, but a camera can cut the
  sides off for that: a Logitech C505 shows 15% less than in 800x600, and near hands leave the picture sooner."""
  usable = [m for m in offered if m[0] in COLOR and m[1] > 0 and m[2] > 0 and m[3] > 0]
  enough = [m for m in usable if m[1] >= 640 and m[2] >= 480 and m[1] * m[2] <= 1280 * 720] or usable
  if not enough:
    return None
  return max(enough, key=lambda m: (m[3], -abs(m[1] * m[2] - 800 * 600), m[0] == "MJPG"))


def controls(device) -> dict[str, dict]:
  """The camera's own controls with their ranges. Every camera counts gain and exposure in its own way."""
  found = {}
  for line in ask(device, "-l").splitlines():
    if match := re.match(r"\s*(\w+) 0x\w+ \((\w+)\)\s*:(.*)", line):
      numbers = {k: int(v) for k, v in re.findall(r"(min|max|value|default)=(-?\d+)", match[3])}
      if "value" in numbers:
        found[match[1]] = numbers | {"active": "inactive" not in match[3]}
  return found


def set_controls(device, values) -> None:
  # One at a time: the exposure time and gain are refused while the exposure is automatic.
  errors = []
  for name, value in values.items():
    try:
      reply = subprocess.run(["v4l2-ctl", "-d", device, "--set-ctrl", f"{name}={value}"], capture_output=True, text=True, timeout=1)
      if reply.returncode:
        errors.append(f"{name}: {reply.stderr or reply.stdout or 'rejected'}")
    except (OSError, subprocess.TimeoutExpired) as error:
      errors.append(f"{name}: {error}")
  if errors:
    raise RuntimeError(f"Camera settings failed for {device}: " + ", ".join(errors))
