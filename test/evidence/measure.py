"""Measure the test videos and simulated webcam clips with the real tracker. Writes numbers, not pictures.

The simulated clips show whether the tracker can follow a clean movement in bad light. They are made to fit the
detectors, so they say nothing about how real people move. The videos show accidents. Neither can choose a winner.

Usage: omakinesis python test/evidence/measure.py [angles|tilts|swipes|videos] [dark]
"""
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
import json
from multiprocessing import get_context
import math
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import cv2
import numpy as np
from omakinesis.track import Measure

DATA, RESULT = ROOT / "testdata", ROOT / "testdata/measured"



def save(name, rows, **info):
  RESULT.mkdir(parents=True, exist_ok=True, mode=0o700)
  with (RESULT / f"{name}.jsonl").open("w") as f:
    f.write(json.dumps({"info": info}) + "\n")
    f.writelines(json.dumps(asdict(r)) + "\n" for r in rows)


def video(path, limit=900, rate=15):
  cv2.setNumThreads(1)
  cap, rows = cv2.VideoCapture(str(path)), []
  try:
    fps, i, due = cap.get(cv2.CAP_PROP_FPS), 0, 0.0
    if not (0 < fps < math.inf):
      raise ValueError(f"Cannot read video timing: {path}")
    m = Measure()
    try:
      while i / fps < limit and cap.grab():
        t = i / fps
        i += 1
        if t >= due:
          due = t + 1 / rate - 1e-6
          ok, frame = cap.retrieve()
          if ok:
            rows.append(m.sample(frame, t))
    finally:
      m.close()
  finally:
    cap.release()
  if not rows:
    raise ValueError(f"No readable frames in {path}")
  save(f"video-{path.stem}", rows, kind="video", seconds=i / fps)
  print(f"video {path.stem[:44]:46}{i / fps:5.0f}s face {sum(r.roll is not None for r in rows) / len(rows):4.0%} hand {sum(r.hand_x is not None for r in rows) / len(rows):4.0%}", flush=True)


def glide(a, b, x):
  x = min(1, max(0, x))
  return a + (b - a) * (10 * x**3 - 15 * x**4 + 6 * x**5)


class Scene:
  """A portrait placed like a laptop webcam sees a person, turned about the neck by an exact angle."""

  def __init__(self, path, rng):
    im = cv2.imread(str(path))
    if im is None:
      raise ValueError(f"Cannot read portrait: {path}")
    m = Measure(hand=False)
    import mediapipe as mp
    r = m.face.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(im, cv2.COLOR_BGR2RGB)), 0)
    m.close()
    if not r.face_landmarks:
      raise ValueError(f"No face detected in {path}")
    p = np.array([(q.x * im.shape[1], q.y * im.shape[0]) for q in r.face_landmarks[0]])
    self.im, self.mid, self.size, self.rng = im, p.mean(0), np.ptp(p[:, 0]), rng

  def frame(self, roll, dx=0.0, dy=0.0, face=130, light=1.0, blur=None, hand=None):
    k = face / self.size
    neck = self.mid + (0, self.size * 1.1)
    M = cv2.getRotationMatrix2D(tuple(map(float, neck)), roll, k)
    M[:, 2] += np.array([320 + dx, 215 + face * 1.1 + dy]) - neck
    f = cv2.warpAffine(self.im, M, (640, 480), borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    if hand is not None:
      f = hand(f)
    if blur:
      f = cv2.blur(f, (max(1, int(blur)), 1))
    f = f * light + self.rng.normal(0, 2.2, f.shape)  # sensor noise stays the same when the light drops
    ok, j = cv2.imencode(".jpg", np.clip(f, 0, 255).astype(np.uint8), [1, 85])
    return cv2.imdecode(j, 1)


def simulated(path, light, fps, seed):
  """Ten held tilts of 18 to 28 degrees with natural sway between them."""
  rng, pick = np.random.default_rng(seed), random.Random(seed)
  scene, m, rows, truth, t = Scene(path, rng), Measure(hand=False), [], [], 0.0
  plan, at = [], 3.0
  for i in range(10):
    side = 1 if pick.random() < 0.5 else -1
    up, hold = pick.uniform(.2, .45), pick.uniform(.7, 1.1)
    plan.append((at, at + up, at + up + hold, at + 2 * up + hold, side * pick.uniform(18, 28)))
    at += 2 * up + hold + pick.uniform(.6, 1.5)
  phase = [pick.uniform(0, 6.28) for _ in range(4)]
  while t < at + 1:
    roll = 2.0 * np.sin(t * 1.1 + phase[0]) + 1.0 * np.sin(t * 2.7 + phase[1])
    for a, b, c, d, peak in plan:
      if a <= t < d:
        roll += glide(0, peak, (t - a) / (b - a)) if t < c else glide(peak, 0, (t - c) / (d - c))
    f = scene.frame(roll, 12 * np.sin(t * .7 + phase[2]), 6 * np.sin(t * .9 + phase[3]), light=light)
    rows.append(m.sample(f, t, dim=light < .2))
    truth.append(roll)
    t += 1 / fps
  m.close()
  return rows, plan, truth


def load_hand():
  """The photo has a solid white background: make everything white that touches the border transparent."""
  hand = cv2.imread(str(DATA / "hands/Right-Hand-Palm.png"), cv2.IMREAD_UNCHANGED)
  if hand is None or hand.ndim != 3 or hand.shape[2] != 4:
    raise ValueError("Supply testdata/hands/Right-Hand-Palm.png as RGBA.")
  white = cv2.copyMakeBorder((hand[..., :3].min(2) > 235).astype(np.uint8), 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=1)
  cv2.floodFill(white, None, (0, 0), 2)
  solid = ((white[1:-1, 1:-1] != 2) * 255).astype(np.uint8)
  hand[..., 3] = cv2.GaussianBlur(cv2.erode(solid, np.ones((5, 5))), (5, 5), 0)
  return hand


def hand_layer(scene, cutout, x, y, height):
  k = height / cutout.shape[0]
  h = cv2.resize(cutout, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
  def put(f):
    X, Y = int(x - h.shape[1] / 2), int(y)
    x0, y0, x1, y1 = max(0, X), max(0, Y), min(640, X + h.shape[1]), min(480, Y + h.shape[0])
    if x1 > x0 and y1 > y0:
      part = h[y0 - Y:y1 - Y, x0 - X:x1 - X].astype(np.float32)
      a = part[..., 3:] / 255
      f[y0:y1, x0:x1] = f[y0:y1, x0:x1] * (1 - a) + part[..., :3] * a
    return f
  return put


def swipes(path, cutout, light, fps, seed):
  """Eight times: palm up and still, then 180 to 260 pixels sideways in 0.2 to 0.35 s, then out of view."""
  rng, pick = np.random.default_rng(seed), random.Random(seed)
  scene, m, rows, plan, t, at = Scene(path, rng), Measure(), [], [], 0.0, 2.0
  for i in range(8):
    side = 1 if pick.random() < .5 else -1  # +1 is the person's right, which is image left
    plan.append((at, at + pick.uniform(.8, 1.2), pick.uniform(.2, .35), side, pick.uniform(180, 260), pick.uniform(.25, .4)))
    at += 3.2
  while t < at:
    put, blur = None, None
    for a, go, length, side, far, rest in plan:
      if a <= t < go + length + rest:
        x0 = 320 + side * far / 2
        x = glide(x0, x0 - side * far, (t - go) / length)
        if go <= t < go + length:
          blur = far / length / 60 * 1.2
        put = hand_layer(scene, cutout, x + 3 * np.sin(t * 5), 190, 230)
    rows.append(m.sample(scene.frame(1.5 * np.sin(t), light=light, blur=blur, hand=put), t, dim=light < .2))
    t += 1 / fps
  m.close()
  return rows, plan


def tilt_clip(path, light, fps, n, label):
  rows, plan, _ = simulated(path, light, fps, n + 1)
  save(f"tilts-{label}-{n}", rows, kind="tilts", plan=plan)
  print("tilts", label, n, "done", flush=True)


def swipe_clip(path, cutout, light, fps, n, label):
  rows, plan = swipes(path, cutout, light, fps, n + 1)
  save(f"swipes-{label}-{n}", rows, kind="swipes", plan=plan)
  print("swipes", label, n, "done", flush=True)


if __name__ == "__main__":
  faces = sorted(f for f in (DATA / "faces").glob("*") if f.is_file())
  # "room" is as dark as the fast exposure made a real evening room, "dim" is half of that.
  bright, dark = [("bright-30", 1.0, 30), ("bright-10", 1.0, 10)], [("room-30", .1, 30), ("dim-30", .05, 30)]
  LIGHTS = {"tilts": [*bright, ("bright-5", 1.0, 5), *dark], "swipes": [*bright, *dark]}
  if "dark" in sys.argv:
    sys.argv.remove("dark")
    LIGHTS = {"tilts": dark, "swipes": dark}
  which = sys.argv[1:] or ["angles", "tilts", "swipes", "videos"]
  if set(which) - {"angles", "tilts", "swipes", "videos"}:
    sys.exit("Expected angles, tilts, swipes or videos.")
  if not faces and set(which) & {"angles", "tilts", "swipes"}:
    sys.exit(f"No test portraits in {DATA / 'faces'}.")
  videos = sorted(f for f in (DATA / "video").glob("*") if f.is_file())
  if "videos" in which and not videos:
    sys.exit(f"No test videos in {DATA / 'video'}.")
  if "angles" in which:
    for label, light in (("bright", 1.0), ("very dim", .05)):
      errors, lost = [], 0
      for n, path in enumerate(faces):
        scene, m, t, base = Scene(path, np.random.default_rng(n)), Measure(hand=False), 0.0, None
        got = {}
        for angle in (0, 5, 10, 15, 20, 25, 30, 25, 20, 10, 0, -5, -10, -15, -20, -25, -30):
          for _ in range(6):
            s = m.sample(scene.frame(angle, light=light), t, dim=light < .2)
            t += 1 / 30
          got[angle] = s.roll
        m.close()
        lost += sum(v is None for v in got.values())
        errors += [abs(v - got[0] - a) for a, v in got.items() if v is not None and got[0] is not None]
      if not errors:
        sys.exit(f"No usable angle measurements in {label} light.")
      print(f"angles {label:9} faces={len(faces)} usual error {np.median(errors):.1f} worst {max(errors):.1f} degrees, lost {lost}", flush=True)
  # Limit concurrent model processes on laptops with fewer cores.
  with ProcessPoolExecutor(2, mp_context=get_context("spawn")) as pool:
    jobs = []
    if "tilts" in which:
      for label, light, fps in LIGHTS["tilts"]:
        for n, path in enumerate(faces):
          jobs.append(pool.submit(tilt_clip, path, light, fps, n, label))
    if "swipes" in which:
      cutout = load_hand()
      for label, light, fps in LIGHTS["swipes"]:
        for n, path in enumerate(faces[:4]):
          jobs.append(pool.submit(swipe_clip, path, cutout, light, fps, n, label))
    if "videos" in which:
      for path in videos:
        jobs.append(pool.submit(video, path))
    for job in jobs:
      job.result()
