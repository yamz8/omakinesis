"""Draws the Omakinesis mark, a window lifted off two waves, and builds the icon font the bar shows it with.

Run with a Python that has fontTools:  .venv/bin/python tools/mark.py
"""
import math
from pathlib import Path

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

ROOT = Path(__file__).resolve().parents[1]
# All shapes are closed point lists in a 1000 box, y down. A glyph is a list of (points, hole) pairs.
def rrect(cx, cy, w, h, r, rot=0, n=8):
  pts = []
  for (sx, sy, a0) in ((1,-1,-90),(1,1,0),(-1,1,90),(-1,-1,180)):
    ox, oy = cx + sx*(w/2-r), cy + sy*(h/2-r)
    for i in range(n+1):
      a = math.radians(a0 + 90*i/n); pts.append((ox + r*math.cos(a), oy + r*math.sin(a)))
  c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
  return [(cx + (x-cx)*c - (y-cy)*s, cy + (x-cx)*s + (y-cy)*c) for x, y in pts]
def arc(cx, cy, r, a0, a1, t, n=28):
  "a stroke of width t along a circle arc, round ends"
  out, inn = [], []
  for i in range(n+1):
    a = math.radians(a0 + (a1-a0)*i/n)
    out.append((cx + (r+t/2)*math.cos(a), cy + (r+t/2)*math.sin(a))); inn.append((cx + (r-t/2)*math.cos(a), cy + (r-t/2)*math.sin(a)))
  def cap(a, start):
    px, py = cx + r*math.cos(math.radians(a)), cy + r*math.sin(math.radians(a))
    base = a + (180 if start else 0)
    return [(px + t/2*math.cos(math.radians(base + 180*i/8)), py + t/2*math.sin(math.radians(base + 180*i/8))) for i in range(1, 8)]
  return out + cap(a1, False) + inn[::-1] + cap(a0, True)
def line(x0, y0, x1, y1, t):
  a = math.atan2(y1-y0, x1-x0); pts = []
  for (px, py, base) in ((x1, y1, a - math.pi/2), (x0, y0, a + math.pi/2)):
    pts += [(px + t/2*math.cos(base + math.pi*i/8), py + t/2*math.sin(base + math.pi*i/8)) for i in range(9)]
  return pts
T = 100
def window(cx, cy, size, rot, filled, bar=True):
  g = [(rrect(cx, cy, size, size*.86, size*.17, rot), False)]
  if not filled:
    g.append((rrect(cx, cy, size-2*T, size*.86-2*T, size*.17-T*.8, rot), True))
  return g
def mark(filled=True, waves=True):
  g = window(500, 345, 650, -9, filled)
  if waves:
    g += [(arc(500, 250, 520, 53, 127, T), False), (arc(500, 250, 690, 65, 115, T), False)]
  return g

# One glyph per state: watching, off (and starting), and on without anyone to follow.
GLYPHS = {"on": (0xE000, mark()), "off": (0xE001, mark(filled=False)), "idle": (0xE002, mark(filled=False, waves=False))}

def fitted(shapes):
  """Every state in the same place and size as the full mark, filling the em like the bar's other icons."""
  xs = [x for pts, _ in GLYPHS["on"][1] for x, _ in pts]; ys = [y for pts, _ in GLYPHS["on"][1] for _, y in pts]
  scale = 900 / max(max(xs) - min(xs), max(ys) - min(ys))
  cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
  return [([(500 + (x - cx) * scale, 300 - (y - cy) * scale) for x, y in pts], hole) for pts, hole in shapes]

def area(pts):
  return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1])) / 2

def glyph(shapes):
  pen = TTGlyphPen(None)
  for pts, hole in fitted(shapes):
    if (area(pts) > 0) != hole:      # TrueType fills clockwise outlines and cuts counter-clockwise ones
      pts = pts[::-1]
    pen.moveTo(tuple(map(round, pts[0])))
    for p in pts[1:]:
      pen.lineTo(tuple(map(round, p)))
    pen.closePath()
  return pen.glyph()

def svg(shapes):
  d = " ".join("M" + " L".join(f"{x:.1f} {1000 - (y + 200):.1f}" for x, y in pts) + "Z" for pts, _ in fitted(shapes))
  return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000"><path fill-rule="evenodd" fill="currentColor" d="{d}"/></svg>\n'

if __name__ == "__main__":
  names = [".notdef"] + list(GLYPHS)
  fb = FontBuilder(1000, isTTF=True)
  fb.setupGlyphOrder(names)
  fb.setupCharacterMap({code: name for name, (code, _) in GLYPHS.items()})
  fb.setupGlyf({".notdef": TTGlyphPen(None).glyph(), **{name: glyph(shapes) for name, (_, shapes) in GLYPHS.items()}})
  fb.setupHorizontalMetrics({name: (1000, 0) for name in names})
  fb.setupHorizontalHeader(ascent=800, descent=-200)
  fb.setupNameTable({"familyName": "Omakinesis", "styleName": "Regular"})
  fb.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200)
  fb.setupPost()
  (ROOT / "fonts").mkdir(exist_ok=True)
  fb.save(ROOT / "fonts/omakinesis.ttf")
  (ROOT / "mark.svg").write_text(svg(GLYPHS["on"][1]))
