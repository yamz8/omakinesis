# Omakinesis

Control an Omarchy desktop with a camera. Head tilt switches workspaces. Optional hand gestures pick up, move, throw and resize windows. **Start with Preview** to see what a gesture would do while leaving windows, focus, the pointer and workspaces alone.

This development build needs Omarchy with its built-in bar, Hyprland, a working systemd user session and a camera. The offline tests use simulated input. Confirm how tracking, the indicator and recovery work on your machine before using live controls with important windows.

## Set up this version

For a new installation, open a terminal in Omarchy and run these commands. Keep the checkout in place because the command and bar widget link to it.

```sh
git clone https://github.com/yamz8/omakinesis.git
cd omakinesis
bin/omakinesis setup
```

Setup asks before downloading the pinned Python packages and two models. It checks the models, installs the software in `~/.local/share/omakinesis` and links the command and plugin to this checkout. Allow roughly 170 MB of downloads and 600 MB of disk space. The camera stays off. Rerun setup to check the installed models and replace missing or damaged files.

For an upgrade from a manually linked checkout, first run `omakinesis off`. Update **that same checkout** with Git and rerun setup. Existing links and settings are preserved. The new installer uses a separate environment and model directory, leaving the old `.venv`, `models` and `runs` alone. It refuses links to a different checkout. Update linked installations with Git. A default plugin download may still point to an earlier release.

Setup checks that the widget is attached, even when the camera is off. If an older widget is cached it asks Omarchy to reload plugins, which can close open shell panels. If the old widget persists, run `omarchy restart shell` when a brief refresh of the bar and wallpaper is convenient, then rerun `omakinesis setup`. If the widget reports that it is hidden, keep it outside the tray on the built-in bar.

## Try it safely

1. Run `omakinesis check`. Look at the screen and hold up an open hand for ten seconds. Read the camera name, light, frame rate, face and hand coverage and any warnings.
2. Run `omakinesis preview`. Sit upright briefly. Bring your right ear toward your shoulder and hold until the ring fills. Straighten to rearm. Repeat on the left. To cancel, straighten before the ring fills. With hand controls enabled, the overlay shows the proposed target or landing place. Preview still opens the camera.
3. Run `omakinesis off` or use **Stop camera**. Confirm the indicator goes off and the camera is available to other apps.
4. When ready, run `omakinesis learn`. Practice creates three disposable windows and uses real numbered workspaces. It checks the session, round, process and window identity. It pauses if another window enters the lesson or focus leaves the practice area. Enter skips a movement and Escape stops practice. The typing exercise uses text you can discard. The camera closes before results appear.
5. Start live control explicitly with `omakinesis on`. Practice always finishes with control off.

**Right-click the bar mark to try Preview.** The menu also shows camera status, tracking feedback, gesture switches, Check, Practice and Calibrate. Left-clicking the mark while the camera is off starts live control. Left-clicking during any session stops it. Keep the mark on the visible bar outside the tray. A covered bar uses an overlay while watching in full screen.

## Gestures

| Gesture | Default | How it works |
|---|---|---|
| Tilt | On | Hold a tilt for 0.8 seconds at 16° or more. Right goes to the next workspace and left to the previous one. |
| Grab | Off | Hold up an open palm, move the border to a window and close your hand. Move it and open your hand to drop. Losing the hand can also release it. |
| Throw | Off | Push or flick a held window toward an edge. Release when the arrow points to the intended workspace. You follow the window. A throw needs a matching preview. |
| Stretch | Off | Hold both palms up. Close both hands, pull apart or push together, then open them. |
| Full screen | Off | Stretch all the way apart to enter full screen. Push together to return. |

Use `omakinesis grab on`, for example. Each gesture accepts `on`, `off` and `toggle`. Throw and stretch turn on grab. Full screen turns on stretch. Disabling a parent disables the gestures that depend on it. Keep at least one of tilt or grab enabled, or use `off` to stop the camera. Changing a gesture restarts a running live or preview session in the same mode. End practice or diagnostics before changing gestures.

## Commands and calibration

```sh
omakinesis status
omakinesis on
omakinesis off
omakinesis toggle
omakinesis preview
omakinesis check
omakinesis learn
omakinesis learn --calibrate
omakinesis apply-calibration
omakinesis learn --save
omakinesis watch tilt
omakinesis test
```

Practice teaches all gestures without enabling them for live use. The final typing exercise uses your actual controls and counts accidental actions. If the camera stalls or you leave the practice area, the typing timer restarts. With tilt enabled, losing your face for more than five seconds makes that typing trial inconclusive.

Optional calibration proposes a tilt angle and hold time from four successful tilts. Three successful carries can also produce a hand sensitivity suggestion. Review the values on the results screen or in the bar menu. Only **Apply calibration** or `omakinesis apply-calibration` changes your settings. Treat these values as a starting point and check them in Preview.

`watch` accepts `tilt`, `turn` or `swipe` and shows a mirrored camera window. It runs only the selected tracker. Swipe works without a visible face, and the tilt result respects `reverse`. `test` compares all three movements with randomized prompts and a quiet interval. It records numeric measurements and uses your configured tilt angle and hold time. Turn and swipe are experimental comparisons. Use Practice and Preview for hand control.

Settings live in `~/.config/omarchy/omakinesis.json` and are read on start. The gesture keys are `tilt`, `grab`, `throw`, `stretch` and `fullscreen`. Additional keys are `angle` (8–40 degrees), `hold` (0.3–3 seconds), `hand_scale` (0.5–2, default 1), `reverse` (swap tilt directions) and `camera`. Choose `auto`, part of the camera name or a device path. Auto prefers an external camera and can switch devices after reconnection. A named camera restricts selection.

## Camera and data

All camera modes share one systemd user service and one stop command. Omakinesis requests confirmation from a visible bar widget before opening the camera. During capture it polls for screen lock and indicator loss separately from image processing. A lock pauses background tracking and ends a foreground diagnostic. After unlock a paused session can reopen the camera. Detection and device shutdown take time. Use `omakinesis off` to end the session completely.

The app runs OpenCV and MediaPipe in a separate network namespace. Startup fails if the launcher cannot establish network isolation. Camera pictures stay in memory. Gesture names, timing, summaries and errors can appear in the user journal. Inspect failures with `journalctl --user -u omakinesis`.

- The runtime directory `$XDG_RUNTIME_DIR/omakinesis` contains indicator state, temporary practice data and recovery records. Practice removes its hand coordinates on exit. In dim light the app may change camera controls. Failed restores retain a record for the matching device to retry during this login. If recovery fails, check the journal and verify the camera's settings.
- `test` and `learn --save` write private measurement files under `~/.local/state/omakinesis`. These contain movement, timing and results, which can be sensitive. Free practice and Preview do not save measurement histories. Calibration saves only proposed settings there unless you also request a log.
- The config, data and state directories follow XDG overrides. `omakinesis uninstall` asks before removing installed software, plugin registration, command and settings. Saved measurements and calibration proposals stay in the state directory.

## Verification

Run `test/verify.sh` from the checkout on Omarchy. It checks the distributable plugin files, shell scripts and QML, then runs Python tests, installer and service simulations, and offscreen Quickshell tests. It needs NumPy, ShellCheck, jq, Qt's qmllint, Quickshell and the Omarchy shell files. It uses the installed virtual environment or `.venv` for NumPy. Set `OMAKINESIS_PYTHON` to use a different Python. In a Git checkout the manifest check runs on a temporary copy that excludes ignored files such as the legacy Python environment. An extracted release is validated directly.

```sh
# Standard library tests only
python3 -B -m unittest discover -s test

# Replay the latest guided test or give a specific log as an argument
python3 -B test/evidence/replay.py

# Check display geometry and dim-light processing, then use installed models
# and a sample portrait with a simulated camera and desktop
bin/omakinesis python test/evidence/pipeline.py

# Optional offline tracker benchmark with test portraits in testdata/faces/
bin/omakinesis python test/evidence/measure.py tilts
python3 -B test/evidence/score.py

# Exercise the live loop on a local test video and a simulated desktop
bin/omakinesis python test/evidence/accidents.py --tilt path/to/test-video.avi
```

The synthetic tilt benchmark includes holds shorter than 0.8 seconds. A miss can be an intentional cancellation. It cannot establish accuracy for a particular user. See [the real-test checklist](test/REAL_TEST.md) before trying live control.
