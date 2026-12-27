"""What this computer's camera gives the tracking: numbers to read, or to send along with a report. No pictures."""

import statistics
import time

from . import cameras
from .track import BLACK, SLOW, Camera


def timed(camera, seconds, face, hand):
  camera.face, camera.hand = face, hand
  began = clock = time.monotonic()
  took, samples = [], []
  for s in camera.samples():
    now = time.monotonic()
    took.append(now - clock)
    samples.append(s)
    if now - began > seconds:
      break
    clock = time.monotonic()
  rate = len(samples) / (time.monotonic() - began)  # the measured ones: the camera may send more than get looked at
  # The wait for the next picture is part of each round, so only the fastest rounds show the work alone.
  return samples, rate, statistics.median(took) * 1000


def share(samples, seen) -> str:
  return f"{sum(map(seen, samples)) / max(1, len(samples)):.0%}"


def run(wanted, open_camera=None, state=None) -> int:
  found = [c for c in cameras.connected() if c.usable]
  print("\nCameras")
  for c in found:
    print(f"  {c.name}{f' ({c.place})' if c.place else ''}")
  if not found:
    print("  none found")
    return 1
  print("\nLook at the screen and hold up an open hand for ten seconds.\n", flush=True)
  with (open_camera or Camera)(wanted) as camera:
    print(f"Using       {camera.name}")
    print(f"Picture     {camera.size[0]}x{camera.size[1]}, {camera.promised:.0f} a second promised, {camera.rate:.0f} measured")
    print(f"Exposure    {camera.exposure}{', brightened' if camera.dim else ''}")
    faces, _, face_ms = timed(camera, 3, True, False)
    if state:
      state.show(face=any(s.roll is not None for s in faces))
    hands, rate, hand_ms = timed(camera, 4, False, True)
    if state:
      state.show(handSeen=any(s.hand_x is not None for s in hands))
    both, _, both_ms = timed(camera, 3, True, True)
    light = statistics.median(s.light for s in faces)
    print(f"Light       {light:.0f} of 255")
    print(f"Face        seen in {share(faces + both, lambda s: s.roll is not None)} of the pictures")
    print(f"Hand        seen in {share(hands + both, lambda s: s.hand_x is not None)}, open palm in {share(hands + both, lambda s: s.palm)}")
    if state:
      state.show(face=any(s.roll is not None for s in faces + both), handSeen=any(s.hand_x is not None for s in hands + both))
    sizes = [s.hand_size for s in hands + both if getattr(s, "hand_size", None)]
    if sizes:
      print(f"Hand size   {statistics.median(sizes):.0%} of the picture's width")
    print(f"While carrying a window it is followed {rate:.0f} times a second")
    notes = []
    if light < BLACK:
      notes.append("The picture is black. Open the lid, uncover the lens or turn on a light.")
    elif camera.rate < SLOW * camera.promised:
      notes.append("The camera sends fewer pictures than it promised, most likely because the room is dim.")
    if rate < 20 and light >= BLACK:
      notes.append("Window movement may lag. Hand tracking is running below 20 frames per second.")
    if light >= BLACK and not any(s.roll is not None for s in faces + both):
      notes.append("No face was seen. Sit in front of the camera.")
    if not any(s.hand_x is not None for s in hands + both):
      notes.append("No hand was seen. Raise one hand in the frame and run check again.")
    elif not any(s.palm for s in hands + both):
      notes.append("Hand detected, but no open palm. Face your palm toward the camera.")
    print("\n" + "\n".join(notes or ["Looks good."]) + "\n")
  return 0
