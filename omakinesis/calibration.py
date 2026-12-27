"""Estimate comfortable thresholds from completed practice gestures. Keep raw samples in memory."""

import json
import statistics
import sys

from .track import RUNS, read_json, write_json


class Calibration:
  def __init__(self):
    self.peaks, self.holds, self.travel = [], [], []
    self.reset_tilt()

  def reset_tilt(self):
    self.began, self.last, self.peak = None, None, 0

  def observe(self, t, roll, goal):
    """Follow one uninterrupted tilt in the direction requested by the lesson."""
    toward = (roll or 0) * (1 if goal == "tilt right" else -1)
    if self.last is not None and t - self.last > 0.3:
      self.reset_tilt()
    if toward < 8:
      self.reset_tilt()
    else:
      self.began = t if self.began is None else self.began
      self.last, self.peak = t, max(self.peak, toward)

  def tilted(self):
    if self.began is not None and self.last - self.began >= 0.25:
      self.peaks.append(self.peak)
      self.holds.append(self.last - self.began)
    self.reset_tilt()

  def carried(self, movement):
    # A comfortable move to a neighbouring tile, measured by Grab in hand lengths.
    if 0.5 <= movement <= 4:
      self.travel.append(movement)

  def proposal(self):
    if len(self.peaks) < 4:
      return None
    # Leave headroom below the observed peaks. Slow approaches need more time
    # than brisk ones. Keep deliberate holds even for very quick tilts.
    angle = max(10, min(30, round(statistics.median(self.peaks) * 0.8)))
    hold = max(0.5, min(1.2, round(statistics.median(self.holds) * 0.9, 2)))
    result = dict(angle=angle, hold=hold)
    if len(self.travel) >= 3:
      # Map a comfortable movement to a third of a screen (three practice tiles).
      from .carry import Carry
      result["hand_scale"] = round(max(0.75, min(1.35, Carry.SPAN / 3 / statistics.median(self.travel))), 2)
    return result


def private_write(path, values):
  """Replace the target in one step, with private permissions from creation."""
  path.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
  write_json(path, values, indent=2)


def save(proposal):
  RUNS.mkdir(mode=0o700, parents=True, exist_ok=True)
  RUNS.chmod(0o700)
  private_write(RUNS / "calibration.json", proposal)


def apply() -> int:
  """Only an explicit request updates the selected thresholds, keeping all other preferences."""
  from .live import LIMITS, settings, settings_path
  path = RUNS / "calibration.json"
  try:
    values = read_json(path)
    if (not isinstance(values, dict) or not {"angle", "hold"} <= values.keys() <= {"angle", "hold", "hand_scale"}
        or any(type(v) not in (int, float) or not LIMITS[k][0] <= v <= LIMITS[k][1] for k, v in values.items())):
      raise RuntimeError("No valid calibration. Complete the tilt lesson in omakinesis learn --calibrate first.")
    config = settings_path()
    settings()  # refuse to overwrite an invalid configuration
    current = json.loads(config.read_text()) if config.exists() else {}
    private_write(config.resolve(), current | values)  # preserve dotfile links
    path.unlink(missing_ok=True)
    print("Applied " + ", ".join(f"{k} = {v}" for k, v in values.items()))
    return 0
  except (RuntimeError, OSError, ValueError) as error:
    print(error, file=sys.stderr)
    return 1
