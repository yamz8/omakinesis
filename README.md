# omakinesis

Work on the computer with movement, seen by the laptop camera. Each movement is an option of its own:

- **tilt** (on): tilt your head to switch workspaces, ear toward the right shoulder for the next one, left for the previous one. A ring fills while you hold the tilt; straighten up before it is full and nothing happens.
- **grab** (off): hold up an open palm and a border closes around the active window. Move your open hand and the border goes along to the window you point at. Close your hand to pick that window up and move it; the place where it would land is marked. Open your hand to put it down there. Taking the hand away also puts it down.
  Push the window past the left or right edge of the screen, or flick it there, and a bar with an arrow shows up: open your hand and the window goes to the workspace on that side, and you go with it, like a four-finger swipe on the touchpad. Let go without an arrow and it stays on this one.
  Use both hands to change its size: hold them up open until the border closes, then close them to take the window by its two sides. Pull apart and it grows while its neighbours make room; all the way is full screen. Push together and it shrinks, or comes back from full screen. Open your hands and it stays like that.

Learn them with `omakinesis learn`, about three minutes: it takes one movement at a time, on windows that are only there for it, shows what to do next and your hands as the camera sees them, and says why something did not work. Enter skips a step, Escape stops it.

```
omakinesis learn
omakinesis on | off | toggle | status
omakinesis grab on | off
omakinesis tilt on | off
omakinesis check
```

`check` shows which camera is used and how well it sees you, in numbers: its picture rate, the light, and how often your face and hand were found. Run it first on a new computer or with a new camera, and send its output along with a report.

Click the mark in the bar, a window lifted off two waves, to turn the camera on or off: outlined is off, filled means it is watching, and without its waves it is on but sees nobody. Right-click it to switch grab on or off. It never starts by itself, and the camera turns off while the screen is locked. While it is on, no other app can use the camera it watches with, so turn it off before a video call with that camera.

## Privacy

Pictures are measured in memory and never saved or sent.

The tracking is done by MediaPipe, a library from Google. It [reports to Google](https://developers.google.com/edge/mediapipe/solutions/privacy) how much and how fast it is used (not the pictures, by its own notice), and has no documented switch for that. So `omakinesis` runs it without a network: nothing it tries to report leaves the computer, and if the network can't be closed off, it does not start. The program itself refuses to load it on a network too. Versions before 22 December 2026 did not do this.

Only the guided `omakinesis test` and `omakinesis learn --save` write measurements down, as numbers in `~/.local/state/omakinesis`. What it did, such as "grab" or "tilt left", goes to the log of your system with the time: `journalctl --user -u omakinesis`.

The camera is never on without the mark in the bar: when the plugin is disabled or removed, it turns off.

## Settings

Settings are in `~/.config/omarchy/omakinesis.json` and are read when it starts:

- `camera`: `auto` (a plugged-in camera before the built-in one), part of a camera's name, or a `/dev/video` path
- `tilt`, `grab`: which movements are on
- `angle`: how far to tilt, in degrees (16)
- `hold`: how long to hold it, in seconds (0.8)
- `reverse`: swap left and right (false)

## Setup

Needs Omarchy with its shell.

```
omarchy plugin add https://github.com/yamz8/omakinesis --enable
```

Then click the new mark in the bar. The first click opens a window that asks before it downloads the camera software: about 170 MB, and 600 MB on the disk. When it is ready, run `omakinesis learn`.

Update with `omarchy plugin update yamz8.omakinesis`. When the camera software has to change too, or a system update brought a new Python, the next click in the bar opens the setup again.

To work on it, clone it anywhere and run `bin/omakinesis setup`, which links the command and the plugin to that folder. Update such a clone with `git pull` and not with `omarchy plugin update`, which refuses linked plugins and can take uncommitted changes with it.

`omakinesis uninstall` removes everything again. Outside its own folder that is:

- `~/.local/share/omakinesis`, the camera software
- `~/.local/bin/omakinesis`, a link
- the `yamz8.omakinesis` entry in `~/.config/omarchy/shell.json`
- `~/.config/omarchy/omakinesis.json`, the settings

Measurements that you asked for stay in `~/.local/state/omakinesis`. After `omarchy plugin remove` alone, the first two are left behind.

## Status

Early. It has been used by one person on one Omarchy laptop, so expect rough edges.

## Cameras

A camera that is unplugged hands over to another one that is connected, and gets its place back when it is plugged in again; a message says which one is watching. Without another one it waits. When a camera is named in the settings, no other one is used. To start, it needs one that is connected.

While nobody moves it looks at about one picture a second, and at every one as soon as something does.

Nothing is tuned for one camera. When it starts, it takes the camera's fastest mode near 800x600, measures how many pictures really arrive, and keeps the camera's automatic exposure as long as that keeps up. In a dim room it sets the exposure by hand instead: as long as fits in one picture and in the flicker of the lamps, with as much gain as this camera needs, read from the camera's own ranges. Whatever it changes is put back when it stops, also after a crash. Hand movement is counted in hand sizes, so it feels the same near a wide lens and far from a narrow one. Very near the camera a smaller movement is enough, because the hand would leave the picture.

Tried on a Logitech C505 at 30 pictures a second in a lit room. A Dell built-in camera worked with the earlier fixed settings and has not been tried again since. Faster cameras are chosen by the same rule but have not been tried either.
