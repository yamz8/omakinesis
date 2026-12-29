"""The practice window: the person sees themselves as in a mirror, with the movement to make drawn on top."""

import math
from pathlib import Path
import tomllib

WIDTH, HEIGHT, BAR, FOOTER = 960, 640, 128, 40
TITLE = "Omakinesis"
WHITE, GRAY, GREEN, RED = (245, 245, 245), (170, 170, 170), (120, 210, 120), (110, 110, 235)


class Closed(Exception):
  pass


def accent():
  try:
    colors = tomllib.loads((Path.home() / ".config/omarchy/current/theme/colors.toml").read_text())
    value = colors["accent"].lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (4, 2, 0))
  except (OSError, KeyError, ValueError):
    return (230, 170, 90)


class Window:
  def __init__(self, measure, show=True):
    import cv2
    self.cv2, self.measure, self.show, self.accent = cv2, measure, show, accent()
    self.view = (0, BAR, WIDTH, HEIGHT - BAR)
    if show:
      cv2.namedWindow(TITLE, cv2.WINDOW_NORMAL | cv2.WINDOW_KEEPRATIO | getattr(cv2, "WINDOW_GUI_NORMAL", 0))
      cv2.resizeWindow(TITLE, WIDTH, HEIGHT)

  def text(self, image, text, y, size, color, weight=1):
    cv2, font = self.cv2, self.cv2.FONT_HERSHEY_SIMPLEX
    width = cv2.getTextSize(text, font, size, weight)[0][0]
    if width > WIDTH - 40:
      size *= (WIDTH - 40) / width
      width = WIDTH - 40
    cv2.putText(image, text, ((WIDTH - width) // 2, y), font, size, color, weight, cv2.LINE_AA)

  def place(self, point):
    """A point in the camera picture, 0 to 1, to window pixels."""
    x, y, width, height = self.view
    return x + round(point[0] * (width - 1)), y + round(point[1] * (height - 1))

  def ring(self, image, center, radius, progress, color):
    self.cv2.circle(image, center, radius, GRAY, 3, self.cv2.LINE_AA)
    if progress > 0:
      self.cv2.ellipse(image, center, (radius, radius), -90, 0, 360 * progress, color, 8, self.cv2.LINE_AA)

  def arrow(self, image, start, sign, length, color):
    end = (max(20, min(WIDTH - 20, start[0] + sign * length)), start[1])
    self.cv2.arrowedLine(image, start, end, color, 14, self.cv2.LINE_AA, tipLength=0.3)

  def paint(self, session, title="", line="", footer="", kind="", side="", mark=""):
    cv2, m = self.cv2, self.measure
    import numpy as np
    image = np.zeros((HEIGHT, WIDTH, 3), np.uint8)
    if m.picture is not None:
      # Preserve the camera's field of view and the measured eye-line angle.
      rows, columns = m.picture.shape[:2]
      available = HEIGHT - BAR - (FOOTER if footer else 0)
      scale = min(WIDTH / columns, available / rows)
      w, h = max(1, round(columns * scale)), max(1, round(rows * scale))
      x, y = (WIDTH - w) // 2, BAR + (available - h) // 2
      self.view = x, y, w, h
      cv2.flip(cv2.resize(m.picture, (w, h)), 1, dst=image[y:y+h, x:x+w])
    sign = {"left": -1, "right": 1}.get(side, 0)
    color = {"good": GREEN, "bad": RED}.get(mark, self.accent)
    if m.eyes and kind in ("tilt", "turn"):
      a, b = (self.place(p) for p in m.eyes)
      center, reach = ((a[0] + b[0]) // 2, (a[1] + b[1]) // 2), max(110, int(math.dist(a, b) * 1.5))
      detector = session.detectors[kind]
      self.ring(image, center, reach, detector.progress, color)
      if kind == "tilt":
        def across(degrees, shade, weight):
          x, y = math.cos(math.radians(degrees)) * reach, math.sin(math.radians(degrees)) * reach
          cv2.line(image, (int(center[0] - x), int(center[1] - y)), (int(center[0] + x), int(center[1] + y)), shade, weight, cv2.LINE_AA)
        if sign:
          across(detector.neutral + sign * (detector.angle + 6), color, 10)
        across(session.last.roll or 0, WHITE, 4)
      elif sign:
        self.arrow(image, (center[0] + sign * (reach + 16), center[1]), sign, 150, color)
    if kind == "swipe":
      palm = session.detectors["swipe"]
      if m.palm_at:
        center = self.place(m.palm_at)
        self.ring(image, center, 90, 1.0 if palm.armed else palm.progress, GREEN if palm.armed else color)
        if sign and palm.armed:
          self.arrow(image, center, sign, 230, color)
    image[:BAR] = (24, 24, 24)
    self.text(image, title, 40, 0.8, GRAY)
    self.text(image, line, 96, 1.3, {"good": GREEN, "bad": RED}.get(mark, WHITE), 2)
    if footer:
      image[-FOOTER:] = (24, 24, 24)
      self.text(image, footer, HEIGHT - 13, 0.6, GRAY)
    if self.show:
      cv2.imshow(TITLE, image)
      key = cv2.waitKey(1) & 0xFF
      if key in (27, ord("q")) or cv2.getWindowProperty(TITLE, cv2.WND_PROP_VISIBLE) < 1:
        raise Closed
    return image

  def close(self):
    if self.show:
      self.cv2.destroyAllWindows()
