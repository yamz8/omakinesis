# omarchy-vision

Work on the computer with movement, seen by the laptop camera. Each movement is an option of its own:

- **tilt** (on): tilt your head to switch workspaces, ear toward the right shoulder for the next one, left for the previous one. A ring fills while you hold the tilt; straighten up before it is full and nothing happens.
- **grab** (off): hold up an open palm until the ring is full, close your hand to pick up the active window, move it, and open your hand to put it down. It tiles on the side of the window it is dropped nearest to. Taking the hand away also puts it down.

```
omarchy-vision on | off | toggle | status
omarchy-vision grab on | off
omarchy-vision tilt on | off
omarchy-vision check
```

`check` shows which camera is used and how well it sees you, in numbers: its picture rate, the light, and how often your face and hand were found. Run it first on a new computer or with a new camera, and send its output along with a report.

Click the head in the bar to turn the camera on or off: outlined is off, filled means it is watching. Right-click it to switch grab on or off. It never starts by itself, and the camera turns off while the screen is locked. Pictures are measured in memory and never saved or sent. While it is on, no other app can use the camera it watches with, so turn it off before a video call with that camera.

Settings are in `~/.config/omarchy/vision.json` and are read when it starts:

- `camera`: `auto` (a plugged-in camera before the built-in one), part of a camera's name, or a `/dev/video` path
- `tilt`, `grab`: which movements are on
- `angle`: how far to tilt, in degrees (16)
- `hold`: how long to hold it, in seconds (0.8)
- `reverse`: swap left and right (false)

## What is outside this folder

- `~/.local/bin/omarchy-vision` and `~/.config/omarchy/plugins/yamz8.vision`, both links to here
- the `yamz8.vision` entry in `~/.config/omarchy/shell.json`
- `~/.config/omarchy/vision.json`

To remove it all:

```
omarchy-vision off
omarchy plugin disable yamz8.vision
rm ~/.local/bin/omarchy-vision ~/.config/omarchy/plugins/yamz8.vision ~/.config/omarchy/vision.json
```

## Cameras

Nothing is tuned for one camera. When it starts, it takes the camera's fastest mode near 640x480, measures how many pictures really arrive, and keeps the camera's automatic exposure as long as that keeps up. In a dim room it sets the exposure by hand instead: as long as fits in one picture and in the flicker of the lamps, with as much gain as this camera needs, read from the camera's own ranges. Whatever it changes is put back when it stops, also after a crash. Hand movement is counted in hand sizes, so it feels the same near a wide lens and far from a narrow one.

Tried on a Logitech C505 at 30 pictures a second in a lit room. A Dell built-in camera worked with the earlier fixed settings and has not been tried again since. Faster cameras are chosen by the same rule but have not been tried either.
