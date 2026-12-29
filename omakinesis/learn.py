"""A guided practice of every movement, on windows that are only there for it. The desktop does what it always does;
this adds what to do next, and why something did not work."""

import json
import math
import os
import secrets
import signal
import time

from . import calibration
from .carry import PracticeCarry
from .live import Live
from .track import RUNS, runtime_folder, write_json

# kind: the hands or the head it is done with. Each goal is what the movement is called when it has worked.
LESSONS = (
  dict(id="hello", kind="one", title="Check your hand", does="Camera and lighting",
       how="Face your palm toward the camera and hold it still for two seconds.", goals=["seen"]),
  dict(id="pick", kind="one", title="Choose a window", does="Point with your palm",
       how="Move your open hand to highlight a window. Close your hand to grab it.",
       goals=["pick 1", "pick 3", "pick 2"]),
  dict(id="carry", kind="one", title="Move a window", does="Grab and release",
       how="Wait for the border to close. Make a fist to move the window, then open your hand to drop it.", goals=["drop"] * 3),
  dict(id="throw", kind="one", title="Throw a window", does="Move between workspaces",
       how="Push a held window past the edge. Open your hand when the arrow points the right way.", goals=["throw right", "throw left"] * 2),
  dict(id="stretch", kind="two", title="Stretch a window", does="Bigger or smaller",
       how="Show both palms until the border closes. Make two fists, resize the window and release.", goals=["bigger", "smaller", "bigger"]),
  dict(id="full", kind="two", title="Full screen", does="Enter and exit",
       how="Grab with both hands. Pull all the way apart to fill the screen or push together to return.", goals=["full screen", "back from full screen"] * 2),
  dict(id="tilt", kind="head", title="Switch workspaces", does="Tilt left or right",
       how="Hold the tilt until the ring fills. Return upright before the next tilt.", goals=["tilt right", "tilt left"] * 2),
  dict(id="type", kind="none", title="Typing check", does="Watch for accidental gestures",
       how="Type in the practice window until time runs out. Your windows should stay in place.", goals=["quiet"]),
)
NAMES = {"seen": "Seen", "pick 1": "Window 1", "pick 2": "Window 2", "pick 3": "Window 3", "drop": "Move it", "throw right": "Right", "throw left": "Left", "bigger": "Bigger", "smaller": "Smaller",
         "full screen": "Full screen", "back from full screen": "Back", "tilt right": "Right", "tilt left": "Left", "quiet": "Undisturbed"}
# What to say when something else happened than what was asked for.
WHY = {
  ("throw", "drop"): "Push until you see the arrow, then release",
  ("drop", "throw right"): "That sent it to the next workspace. Let go before the arrow shows up",
  ("drop", "throw left"): "That sent it to the previous workspace. Let go before the arrow shows up",
  ("throw right", "throw left"): "That went left. This one goes to the right",
  ("throw left", "throw right"): "That went right. This one goes to the left",
  ("bigger", "smaller"): "That made it smaller. Pull your hands apart",
  ("smaller", "bigger"): "That made it bigger. Push your hands together",
  ("smaller", "full screen"): "That filled the screen. Push your hands together",
  ("full screen", "bigger"): "Almost. Pull further apart",
  ("full screen", "smaller"): "That made it smaller. Pull your hands apart",
  ("full screen", "the same"): "Pull further apart before you let go",
  ("bigger", "the same"): "Pull further apart before you let go",
  ("smaller", "the same"): "Push further together before you let go",
  ("back from full screen", "the same"): "Push further together before you let go",
  ("tilt right", "tilt left"): "That was to the left. Now to the right",
  ("tilt left", "tilt right"): "That was to the right. Now to the left",
}
PULL = {"bigger": "Pull apart", "smaller": "Push together", "full screen": "Pull all the way apart", "back from full screen": "Push together"}


class Finished(Exception):
  pass


class Practice(Live):
  TYPING = 20.0  # seconds
  END = 60.0     # seconds to read the results after releasing the camera
  NOTE = 2.2     # seconds that the reason for a miss stays on the screen
  GOOD = 1.2     # and that something worked
  PAUSE = 1.6    # seconds between two lessons
  BUSY = 15      # pictures a second below which following a hand feels slow
  NEAR = 0.26    # of the picture; a larger hand leaves it with the next movement

  def __init__(self, options, desktop, state, save=False, calibrate=False, **more):
    more.setdefault("carry", PracticeCarry)
    self.normal = dict(options)
    self.training = options | dict(grab=True, tilt=True, throw=True, stretch=True, fullscreen=True)
    super().__init__(dict(self.training), desktop, state, **more)
    self.with_hands, self.folder = self.grab, runtime_folder()
    self.session = secrets.token_hex(8)
    self.registered, self.waiting, self.paused = {}, None, False
    self.carry.allowed, self.carry.destination = self.allowed, self.destination
    self.calibration = calibration.Calibration() if calibrate else None
    self.recommendation = ""
    self.movement = 0.0
    # Ready for hands in every lesson, also when the camera is opened again during the one for the head.
    self.camera = lambda which, hand, opened=self.camera: opened(which, hand=True)
    self.page, self.points = {}, None
    self.index, self.at, self.round = -1, 0, 0
    self.results, self.log = {}, None
    self.note = self.prompt = self.coming = ("", "")
    self.note_until = self.coming_from = self.next_at = 0.0
    self.began = self.seen_from = self.last = None
    self.tracking_lost = False
    self.pictures, self.before, self.lens = [], None, None
    self.asked = ""  # next or stop, from the buttons
    if save:
      RUNS.mkdir(mode=0o700, parents=True, exist_ok=True)
      RUNS.chmod(0o700)
      path = RUNS / f"learn-{time.strftime('%Y%m%d-%H%M%S')}-{self.session}.jsonl"
      self.log = open(path, "x", buffering=1, opener=lambda p, flags: os.open(p, flags, 0o600))

  # What the buttons do, at the next picture.
  def next(self, *_): self.asked = self.asked or "next"
  def stop(self, *_): self.asked = "stop"

  @property
  def lesson(self): return LESSONS[self.index] if 0 <= self.index < len(LESSONS) else None

  @property
  def goal(self): return self.lesson["goals"][self.at] if self.lesson and self.at < len(self.lesson["goals"]) else ""

  def run(self):
    try:
      self.look_around()
      self.home = self.here()
      if self.desktop.locked() or type(self.home) is not int or self.home <= 0:
        raise RuntimeError("Start practice from an unlocked, numbered workspace.")
      # Reserve one workspace on each side. Recheck their contents before every action.
      self.base = max([w.get("id", 0) for w in self.query("workspaces")] + [self.home]) + 2
      write_json(self.folder / "hands.json", dict(hands=[]))
      try:
        self.turn_to(0)
        if self.paused:
          raise RuntimeError("Could not open a separate practice workspace.")
        super().run()
      except Finished:
        if self.index == len(LESSONS):
          self.results_screen()
      finally:
        self.write(on=False)
        if not self.desktop.locked() and self.inside(self.here()):
          self.go(self.home)
    finally:
      (self.folder / "hands.json").unlink(missing_ok=True)
      if self.log:
        with self.log:
          self.log.write(json.dumps(dict(results=self.results)) + "\n")
      print(self.summary(), flush=True)

  def results_screen(self):
    """The camera context has closed. Wait for Done, Escape, a lock or the timeout."""
    self.state.show(phase="results", camera="", fps=0, face=False, handSeen=False,
                    hand="", box=None, palm=0, way="", side="", progress=0)
    self.show()
    until = self.clock() + self.END
    while not self.asked and self.clock() < until and not self.desktop.locked():
      self.sleep(0.2)

  def query(self, what):
    return json.loads(self.desktop.ask(f"j/{what}"))

  def here(self):
    return self.query("activeworkspace").get("id")

  def inside(self, workspace):
    return type(workspace) is int and abs(workspace - self.base) <= 1

  def go(self, workspace):
    if self.desktop.locked() or type(workspace) is not int or workspace <= 0:
      return False
    reply = self.desktop.ask(f'dispatch hl.dsp.focus({{ workspace = "{workspace}" }})')
    return reply == "ok" and self.here() == workspace

  @property
  def prefix(self):
    return f"Omakinesis practice {self.session} {self.round} "

  def allowed(self, window, here):
    identity = self.registered.get(window.get("address"))
    return bool(identity and self.inside(here) and window.get("workspace", {}).get("id") == here
                and (window.get("pid"), window.get("title")) == identity)

  def ready(self):
    """Bind this round to exactly three new windows from one shell process.
    Refuse stale titles, reused addresses and any personal window entering the lesson."""
    here = self.here()
    if not self.inside(here):
      return False
    clients = [w for w in self.query("clients") if self.inside(w.get("workspace", {}).get("id"))]
    if len(clients) != 3:
      return False
    if not self.registered:
      pid = clients[0].get("pid")
      if here != self.base or type(pid) is not int or pid <= 0:
        return False
      if any(w.get("pid") != pid or w["workspace"]["id"] != self.base or not w.get("address") for w in clients):
        return False
      if {w.get("title") for w in clients} != {f"{self.prefix}{pid} {n}" for n in range(1, 4)}:
        return False
      self.registered = {w["address"]: (pid, w["title"]) for w in clients}
    if len(self.registered) != 3 or not all(self.allowed(w, w["workspace"]["id"]) for w in clients):
      return False
    active = self.query("activewindow")
    # A tilt can enter an empty neighbour. Only the head lesson can work there.
    return self.allowed(active, here) if active else self.lesson["kind"] == "head" and here != self.base

  def destination(self, here, side):
    if not self.inside(here):
      return None
    target = here + (1 if side == "right" else -1)
    if self.inside(target) and here == self.here() and self.ready() and not self.desktop.locked():
      return target
    return None

  def switch(self, step):
    if self.lesson["kind"] == "none":
      return True  # count an accidental tilt without leaving the typing workspace
    target = self.destination(self.here(), "right" if step == "+1" else "left")
    if target is None or not self.go(target):
      self.miss("Stay on the practice workspaces. Tilt the other way first")
      return False
    return True

  def write(self, **page):
    page |= dict(home=self.home, base=self.base, prefix=self.prefix)
    if page != self.page:
      self.page = page
      write_json(self.folder / "learn.json", page)

  def turn_to(self, index):
    """The next lesson starts with all practice windows in their place again."""
    self.cancel()
    self.index, self.at, self.next_at, self.began = index, 0, 0.0, None
    self.note, self.prompt, self.seen_from = ("", ""), ("" if index else "One moment, the camera is starting", ""), None
    if self.lesson:
      self.results[self.lesson["id"]] = dict(title=self.lesson["title"], done=0, of=len(self.lesson["goals"]), misses={})
      kind = self.lesson["kind"]
      self.options = dict(self.normal) if kind == "none" else self.training | dict(tilt=kind == "head", grab=kind != "head")
      self.grab = self.with_hands if self.options["grab"] else None
      self.with_hands.reset()
      self.second_grab = False
      self.stretch.reset()
      self.carry.forget()
      self.carry.fullscreen = self.options["fullscreen"]
      self.tilt, self.still = None, []
      if kind == "none":
        # There is no tracking canvas in the typing exercise.
        (self.folder / "hands.json").unlink(missing_ok=True)
        self.points = None
      self.fresh_windows()
    elif self.calibration:
      proposal = self.calibration.proposal()
      if proposal:
        calibration.save(proposal)
        hand = f", hand sensitivity ×{proposal['hand_scale']}" if "hand_scale" in proposal else ""
        self.recommendation = f"Suggested tilt {proposal['angle']}°, hold {proposal['hold']} s{hand}. To use these settings, close this panel and choose Apply calibration in the bar menu."
      else:
        self.recommendation = "No new settings suggested. Complete four tilts to calibrate."
    # The results panel says the camera is off. Let results_screen publish
    # that page only after the camera context has finished closing.
    if self.lesson:
      self.show()

  def fresh_windows(self):
    here = self.here()
    if ((not self.round and here != self.home) or (self.round and not self.inside(here))
        or any(self.inside(w.get("workspace", {}).get("id")) and not self.allowed(w, w["workspace"]["id"]) for w in self.query("clients"))
        or not self.go(self.base)):
      self.paused = True
      return
    self.registered, self.waiting, self.paused = {}, self.clock(), False
    self.round += 1

  def aim(self, camera, s):
    super().aim(camera, s)
    self.lens = camera
    if self.lesson and self.lesson["kind"] == "none":
      if self.grab is None:
        camera.face, camera.hand = True, False
      return  # the typing check uses exactly the active controls and sampling policy
    camera.face, camera.hand = self.options["tilt"], self.grab is not None
    camera.resting = False

  def leaving(self) -> bool:
    return self.asked == "stop" or not self.lesson and (bool(self.asked) or self.clock() - (self.began or self.clock()) > self.END)

  def lost(self, error):
    if self.leaving():
      raise Finished
    self.note, self.note_until = ("No camera. Plug it in again", "bad"), self.clock() + 2 * self.CHECK
    self.show()
    super().lost(error)
    self.note_until = 0.0  # clear the disconnection prompt on the first frame back
    if self.leaving():
      raise Finished

  def skip(self):
    return bool(self.lesson and self.lesson["kind"] == "none" and not self.asked and super().skip())

  def look_around(self):
    # Live calls this even while locked, when no picture can deliver the Stop request.
    if self.lesson and self.asked == "stop":
      raise Finished
    super().look_around()

  def watch(self):
    # Time spent locked, looking for a camera or switching lenses never counts as a quiet typing interval.
    self.began = self.seen_from = None
    if self.calibration:
      self.calibration.reset_tilt()
    try:
      super().watch()
    finally:
      self.lens = self.last = self.points = None
      (self.folder / "hands.json").unlink(missing_ok=True)

  def did(self, what):
    super().did(what)
    if self.log:
      self.log.write(json.dumps(dict(t=round(self.clock(), 3), lesson=self.lesson and self.lesson["id"], goal=self.goal, did=what)) + "\n")
    if not self.goal or self.next_at:
      return
    goal, kind = self.goal, self.lesson["kind"]
    if kind == "none":
      self.miss("That was not meant to happen")
    elif what == "grab" and goal.startswith("pick"):
      taken = self.title(self.carry.held["address"])[-1:]
      if taken == goal[-1]:
        self.reach()
      else:
        self.miss(f"That was window {taken}. Move your open hand until the border is around window {goal[-1]}")
    elif what == "grab":
      self.movement = 0.0
      h = self.carry.held
      self.before = h and (h["address"], list(h["start"]))
      if kind == "two":
        self.miss("That was one hand. Close both at the same time")
    elif what == "hold":
      if kind == "one":
        self.miss("That was both hands. Use one for this")
    elif goal == "seen" or goal.startswith("pick") or (what == "drop" and kind == "two"):
      pass
    elif what == "drop" and self.last and self.last.hand_x is None:
      self.miss("I lost your hand, so I put the window down")
    elif what == "drop" and goal == "drop" and not self.moved():
      self.miss("It is back where it was. Move it over another window")
    elif what == goal or (goal, what) == ("bigger", "full screen"):
      if self.calibration:
        if what == "drop":
          self.calibration.carried(self.movement)
        elif what.startswith("tilt "):
          self.calibration.tilted()
      self.reach()
      if what != goal:
        self.fresh_windows()
    else:
      self.miss(WHY.get((goal, what)) or WHY.get((goal.split()[0], what)) or "Not this one. Try again")
      if goal == "drop":
        self.fresh_windows()  # the others are on the workspace it came from

  def title(self, address) -> str:
    return self.registered.get(address, (None, ""))[1]

  def moved(self) -> bool:
    if not self.before:
      return False
    for w in self.query("clients"):
      if w["address"] == self.before[0] and self.allowed(w, self.here()):
        return any(abs(w["at"][i] + w["size"][i] / 2 - self.before[1][i]) > 5 for i in (0, 1))
    return False

  def reach(self):
    self.at += 1
    self.results[self.lesson["id"]]["done"] += 1
    self.say("Got it", "good")
    if self.at == len(self.lesson["goals"]):
      self.next_at = self.clock() + self.PAUSE

  def miss(self, why):
    misses = self.results[self.lesson["id"]]["misses"]
    misses[why] = misses.get(why, 0) + 1
    self.say(why, "bad")

  def say(self, text, tone):
    self.note, self.note_until = (text, tone), self.clock() + (self.GOOD if tone == "good" else self.NOTE)
    self.show()

  def feed(self, s):
    if self.last is not None:
      gap = s.t - self.last.t
      if gap > self.FRESH:
        self.seen_from = None
      if gap > self.IDLE_GAP:
        self.began = None
    self.last = s
    if self.asked == "stop" or (self.asked and not self.lesson):
      raise Finished
    if self.lesson and (self.paused or self.desktop.locked() or not self.ready()):
      if self.waiting is None:
        self.waiting = s.t
        self.cancel()
        if self.calibration:
          self.calibration.reset_tilt()
        self.tilt, self.still, self.seen_from = None, [], None
        self.began = None
        if self.points is not None:
          self.points = None
          write_json(self.folder / "hands.json", dict(hands=[]))
        self.state.show(side="", progress=0, hand="", palm=0, box=None, way="")
      if s.t - self.waiting > 20:
        raise Finished
      if s.t - self.waiting > 1:
        self.show()
      return
    self.waiting = None
    if self.asked or (self.next_at and s.t >= self.next_at):
      self.asked = ""
      self.turn_to(self.index + 1)
      if not self.lesson:
        raise Finished
      return
    if self.next_at and self.lesson and self.lesson["kind"] == "none":
      return
    if not self.lesson:
      self.began = self.began or s.t
      if s.t - self.began > self.END:
        raise Finished
      return
    self.pictures = [t for t in self.pictures if s.t - t < 2] + [s.t]
    if self.calibration and self.goal.startswith("tilt ") and self.tilt:
      roll = None if s.roll is None else s.roll - self.tilt.neutral
      self.calibration.observe(s.t, roll, self.goal)
    super().feed(s)
    if self.calibration and self.carry.held and self.grab:
      self.movement = max(self.movement, math.hypot(*self.grab.move))
    if self.began is None:
      self.began = s.t
      self.tracking_lost = False
    if self.goal == "quiet" and self.options["tilt"] and s.t - max(self.began, self.last_face) > self.ALONE:
      self.tracking_lost = True
    if self.goal == "seen":
      seen = s.hand_x is not None and s.reach is not None and s.reach > 1.5
      if self.seen_from is None or not seen:
        self.seen_from = s.t if seen else None
      if seen and s.t - self.seen_from > 2:
        self.results["hello"]["check"] = dict(pictures=self.speed(), light=round(s.light or 0), hand=round(s.hand_size or 0, 2), warning=self.warning(s))
        self.reach()
    elif self.goal == "quiet" and not self.next_at and s.t - self.began > self.TYPING:
      if self.results["type"]["misses"]:
        self.cancel()
        self.say("An unintended movement interrupted typing", "bad")
        self.next_at = self.clock() + self.NOTE
      elif self.options["tilt"] and (self.tilt is None or self.tracking_lost):
        self.miss("I couldn't track your head well enough to verify quiet typing")
        self.next_at = self.clock() + self.NOTE
      else:
        self.reach()
    # What went wrong has been read once the next try is on its way.
    shown = s.t - (self.note_until - self.NOTE)
    if self.note[1] == "bad" and shown > 0.8 and (self.with_hands.armed or self.stretch.armed or self.carry.held or self.carry.sides):
      self.note_until = s.t
    text = self.advice(s)
    # A picture that misreads the hand must not make the words flicker.
    if text != self.coming[0]:
      self.coming, self.coming_from = (text, ""), s.t
    if s.t - self.coming_from > 0.2 or not self.prompt[0]:
      self.prompt = self.coming
    self.show()
    self.draw(s)

  def speed(self) -> int:
    return round((len(self.pictures) - 1) / max(0.1, self.pictures[-1] - self.pictures[0])) if len(self.pictures) > 1 else 0

  def advice(self, s) -> str:
    """The one thing to do now."""
    goal, kind, grab, both = self.goal, self.lesson["kind"], self.with_hands, self.stretch
    if not goal:
      return ""
    if kind == "none":
      return "Type away"
    if kind == "head":
      side = goal.split()[1]
      if self.tilt is None:
        return "Sit upright and look at the screen"
      return "Hold it there" if self.tilt.side == side else f"Tilt your head to the {side}"
    if self.missing_hand(s):
      return "Hold up both hands, open" if kind == "two" else "Hold up one open hand"
    if goal == "seen":
      return "I see your hand. Keep it there"
    closed = s.reach is not None and s.reach < both.closed
    if kind == "two":
      if self.carry.sides:
        there = self.carry.sides["full"] == (goal == "full screen") if "full" in goal else (both.pull > 0.2 if goal == "bigger" else both.pull < -0.2)
        return "Good. Now open your hands" if there else PULL[goal]
      if both.armed:
        return "Now close both hands"
      if s.t - self.paired > 0.6:
        return "I see only one hand. Hold up both"
      return "Open both hands first" if closed else "Keep them still until the border closes"
    if self.carry.held:
      if goal.startswith("pick"):
        return "Open your hand"
      if goal == "drop":
        return "Move it over another window, then open your hand"
      way = goal.split()[1]
      return "Now open your hand" if self.state.now.get("way") == way else f"Push it past the {way} edge"
    if grab.armed:
      if goal.startswith("pick"):
        there = self.carry.chosen or json.loads(self.desktop.ask("j/activewindow")).get("address")
        return "Now close your hand" if self.title(there)[-1:] == goal[-1] else f"Move your hand toward window {goal[-1]}"
      return "Now close your hand"
    return "Open your hand first" if closed else "Keep it still until the border closes"

  def missing_hand(self, s) -> bool:
    if s.hand_x is not None:
      self.hand_at = s.t
    return s.t - getattr(self, "hand_at", -9) > 0.6

  def warning(self, s) -> str:
    """What makes it harder than it has to be."""
    if self.lesson["kind"] in ("one", "two") and s.hand_x is not None:
      if s.hand_size and s.hand_size > self.NEAR:
        return "You are very close. Sit back a little"
      if self.speed() < self.BUSY and len(self.pictures) > 8:
        return f"Only {self.speed()} pictures a second: this computer is busy, or the room is dark"
      edge = (s.hand_size or 0) / 2
      if s.hand_x < edge or s.hand_x > 1 - edge:
        return "Your hand is at the edge of the picture"
    return "It is dark here. More light helps" if s.light is not None and s.light < 25 else ""

  def show(self):
    if not self.lesson:
      self.write(on=True, end=[dict(title=r["title"], done=r["done"], of=r["of"], missed=sum(r["misses"].values()),
                                    why=max(r["misses"], key=r["misses"].get, default="")) for r in self.results.values()],
                 round=self.round, windows=0, recommendation=self.recommendation, timeout=int(self.END))
      return
    l, now = self.lesson, self.clock()
    text, tone = self.note if now < self.note_until else self.prompt
    if self.waiting is not None and now - self.waiting > 1:
      text, tone = "Practice paused. Return to the practice windows or press Stop", "bad"
    left = max(0, round(self.TYPING - (now - (self.began or now)))) if l["kind"] == "none" else 0
    self.write(on=True, id=l["id"], kind=l["kind"], index=self.index, count=len(LESSONS), title=l["title"], does=l["does"], how=l["how"], goal=self.goal,
               goals=[NAMES[g] for g in l["goals"]], at=self.at, text=text, tone=tone, warn=self.warning(self.last) if self.last else "",
               left=left, round=self.round, windows=0 if self.paused else 3)

  def draw(self, s):
    """What the camera sees, as lines: the points of the hands, or how the head leans."""
    if self.lesson["kind"] != "none":
      lines = getattr(getattr(self.lens, "measure", None), "lines", [])
      held = bool(self.carry.held or self.carry.sides)
      points = dict(hands=[[round(v * 1000) for p in hand for v in p] for hand in lines], held=held,
                    roll=None if self.tilt is None or self.tilt.value is None else round(self.tilt.value, 1),
                    progress=round(self.tilt.progress, 2) if self.tilt else 0)
      if points != self.points:
        self.points = points
        write_json(self.folder / "hands.json", points)
    if self.log:
      r = lambda v: None if v is None else round(v, 3)
      self.log.write(json.dumps(dict(t=r(s.t), lesson=self.lesson and self.lesson["id"], goal=self.goal, x=r(s.hand_x), y=r(s.hand_y), size=r(s.hand_size), reach=r(s.reach), pose=s.pose,
        other=s.other and [r(float(v)) for v in s.other], roll=r(s.roll), light=r(s.light), pull=r(self.stretch.pull), text=self.prompt[0])) + "\n")

  def summary(self) -> str:
    lines = []
    for r in self.results.values():
      lines.append(f"{r['title']:<18} {r['done']} of {r['of']}" + "".join(f"\n    {n}x {why}" for why, n in r["misses"].items()))
    return "\n".join(lines)


def listen(practice):
  signal.signal(signal.SIGUSR1, practice.next)
  signal.signal(signal.SIGUSR2, practice.stop)
