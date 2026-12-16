# omarchy-vision

Work on the computer with movement, seen by the laptop camera. Each movement is an option of its own:

- **tilt** (on): tilt your head to switch workspaces, ear toward the right shoulder for the next one, left for the previous one. A ring fills while you hold the tilt; straighten up before it is full and nothing happens.
- **grab** (off): hold up an open palm until the ring is full, close your hand to pick up the active window, move it, and open your hand to put it down. It tiles on the side of the window it is dropped nearest to. Taking the hand away also puts it down.

```
omarchy-vision on | off | toggle | status
omarchy-vision grab on | off
omarchy-vision tilt on | off
```

Click the head in the bar to turn the camera on or off: outlined is off, filled means it is watching. Right-click it to switch grab on or off. It never starts by itself, and the camera turns off while the screen is locked. Pictures are measured in memory and never saved or sent. While it is on, no other app can use the camera, so turn it off before a video call.

Settings are in `~/.config/omarchy/vision.json` and are read when it starts:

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
