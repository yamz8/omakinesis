# omarchy-vision

Tilt your head to switch workspaces: ear toward the right shoulder for the next one, left for the previous one. A ring fills while you hold the tilt; straighten up before it is full and nothing happens.

```
omarchy-vision on | off | toggle | status
```

The head in the bar does the same on a click: outlined is off, filled means the camera is watching. It never starts by itself, and the camera turns off while the screen is locked. Pictures are measured in memory and never saved or sent. While it is on, no other app can use the camera, so turn it off before a video call.

Settings are in `~/.config/omarchy/vision.json` and are read when it starts:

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
