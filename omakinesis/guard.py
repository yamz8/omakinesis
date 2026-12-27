"""Supervise capture, even while opening the device, decoding or waiting on a model."""

from contextlib import contextmanager
import os
import threading
import time

from .track import Camera


class Paused(Exception):
  """Do not open or keep the device while locked."""


class Unseen(Exception):
  """The camera must not be on when nothing in the bar shows it."""


def allowed(desktop):
  if desktop.locked():
    raise Paused("Screen locked. Camera stopped.")
  if not desktop.shown():
    raise Unseen("Omakinesis needs a visible mark in the bar. Camera stopped.")


@contextmanager
def protected_camera(desktop, wanted, **options):
  """One check before opening. Then poll independently of the frame loop.

  Normally the main thread closes the camera via its context manager. If a
  driver call hangs when access is revoked, the supervised unit must still
  release its file descriptors. ExecStopPost recovers the saved controls.
  """
  allowed(desktop)
  stopped = threading.Event()
  problem = []

  def monitor():
    next_mark = time.monotonic() + 1
    try:
      while not stopped.wait(0.25):
        if desktop.locked():
          raise Paused("Screen locked. Camera stopped.")
        if time.monotonic() >= next_mark:
          if not desktop.shown():
            raise Unseen("Lost the camera indicator. Camera stopped.")
          next_mark = time.monotonic() + 1
    except Exception as error:
      problem.append(error)
      if not stopped.wait(3) and os.getenv("INVOCATION_ID"):
        os._exit(1)

  def check():
    if problem:
      raise problem[0]

  worker = threading.Thread(target=monitor, daemon=True)
  worker.start()
  try:
    with Camera(wanted, guard=check, **options) as camera:
      check()
      yield camera
  finally:
    stopped.set()
    worker.join(timeout=0.1)
