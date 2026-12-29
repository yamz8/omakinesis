# First camera and desktop trial

Use disposable windows and empty, numbered workspaces. Keep a terminal ready with `omakinesis off`. Leave saving disabled unless you want local measurement logs. Stop immediately if an unrelated window moves, the indicator disappears while the camera stays on, or a release goes in the wrong direction.

## 1. Camera and preview

- Start with head tilt alone, 16° and 0.8 seconds. Check the bar menu, especially when upgrading an existing configuration.
- Note the camera name and baseline settings. Run `omakinesis check` and record the light, measured frame rate, face, hand and open-palm percentages. Confirm the bar reports Check. Stop once from another terminal and once from the bar. Check that the camera releases.
- Run `omakinesis preview`. Verify the indicator and status agree. After six seconds idle, try both directions. Check a bright room and a dim room.
- For each lighting condition, try ten deliberate tilts each way, ten cancelled tilts and ten minutes of ordinary work. Suggested minimum for advancing is 9/10 correct each way, zero wrong directions, zero cancelled tilts firing and zero unintended actions. Confirm window geometry, pointer, focus and workspace remain unchanged throughout Preview.
- Look away from the screen for several seconds and tilt while still looking away. Check that returning to the screen requires a fresh neutral hold.
- Lock and unlock. Confirm camera release on lock, the visible indicator before resuming, and a fresh neutral posture. Test unplug and reconnect. Repeat in full screen and check that the overlay appears before capture resumes. Stop Preview and confirm it stays off.

## 2. Practice

- Run `omakinesis learn` on a numbered workspace. Check all eight steps. Leave the practice area and confirm it pauses. Return during the typing exercise and check that the timer restarts. Check Escape, repeat practice and close the results. Confirm the camera is off each time.
- If you choose calibration, inspect the suggested settings, apply explicitly and repeat the preview trials. Record the values used.
- Enable one new hand feature at a time. In Preview, verify the selected window, either fist, reversals, left edge on workspace 1, two-hand size changes and full screen. Never enable a feature in live mode if its preview is unreliable.

## 3. Live controls on disposable windows

- Only after the earlier checks pass, start live control. Repeat the tilt trials. Then try grab and release with tiled and floating windows. Change focus while closing your hand and verify that the newly focused window stays in place. Test throws both ways, reversing just before release, stretching and returning from full screen. Repeat on a second display if available.
- Stop the service mid-carry, disconnect the camera and test lock during a gesture. Confirm all windows are visible, the right client is restored, no unexpected workspace change occurred, and the camera settings match baseline.
- Finish with `omakinesis off`. Check the bar, CLI, camera availability and journal. Check that temporary hand coordinates are gone. Investigate any remaining recovery records before a longer trial.

| Light and camera | FPS | Right / 10 | Left / 10 | Wrong way | Cancel fired / 10 | Unprompted / 10 min | Stop and recovery |
|---|---:|---:|---:|---:|---:|---:|---|
| Bright | | | | | | | |
| Dim | | | | | | | |
