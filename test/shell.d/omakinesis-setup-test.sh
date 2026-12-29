#!/bin/bash
# Exercise setup locally, with pre-provisioned stand-ins for all camera dependencies.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

checkout="$tmp/user's checkout"
software="$tmp/data/omakinesis"
tools="$tmp/tools"
mkdir -p "$checkout/bin" "$software"/{models,venv/bin} "$tools"
cp bin/omakinesis "$checkout/bin/"
cp requirements.txt "$checkout/"
version=$(/usr/bin/python3 -V)
{ echo "${version%.*}"; cat "$checkout/requirements.txt"; } | sha256sum | cut -d' ' -f1 >"$software/made-for"
for model in face_landmarker gesture_recognizer; do
  echo "placeholder" >"$software/models/$model.task"
done
# Pin the two tiny fixtures in the isolated launcher, keeping real hash checks.
fixture=$(sha256sum <"$software/models/face_landmarker.task" | cut -d' ' -f1)
sed -Ei "s/(\.task )[a-f0-9]{64} /\1$fixture /" "$checkout/bin/omakinesis"

# Give setup only the commands needed for its local work. No access to desktop
# programs, package managers, camera tools or download clients through PATH.
for tool in cat cut dirname id jq ln mkdir mktemp mv readlink rm sha256sum; do
  ln -s "$(command -v "$tool")" "$tools/$tool"
done
cat >"$tools/stub" <<'SH'
#!/bin/bash
set -eu
name=${0##*/}
case "$name $*" in
  "unshare "*" true") exit 0 ;;
  "curl "*"/face_landmarker.task")
    [[ -e $HOME/repair ]] || exit 1
    while [[ $1 != -o ]]; do shift; done
    cat "$HOME/repair" >"$2"
    ;;
  "omarchy-cmd-missing v4l2-ctl") exit 1 ;;
  "systemctl --user is-active omakinesis")
    if [[ -f $HOME/running ]]; then echo active; else echo inactive; exit 3; fi ;;
  "omarchy-notification-send "*) exit 0 ;;
  "sleep 0.1") exit 0 ;;
  "omarchy-shell shell reloadPlugins") echo yes >"$HOME/reloaded" ;;
  "omarchy-shell yamz8.omakinesis attached")
    if [[ -f $HOME/cached || ( -f $HOME/legacy && ! -f $HOME/reloaded ) ]]; then exit 1; fi
    if [[ ! -f $HOME/enabled || -f $HOME/hidden ]]; then echo no; else echo yes; fi
    ;;
  "omarchy-shell shell ping"|"omarchy-shell shell rescanPlugins"|"omarchy-shell -q yamz8.omakinesis refresh") ;;
  "omarchy-plugin-list --json")
    enabled=false
    if [[ -f $HOME/enabled ]]; then enabled=true; fi
    echo "[{\"id\":\"yamz8.omakinesis\",\"enabled\":$enabled}]"
    ;;
  "omarchy-plugin-enable yamz8.omakinesis") echo yes >"$HOME/enabled" ;;
  *) echo "$name $*" >>"$XDG_DATA_HOME/unexpected"; exit 1 ;;
esac
echo "$name $*" >>"$HOME/calls"
SH
chmod +x "$tools/stub"
for tool in unshare sleep omarchy-cmd-missing systemctl systemd-run omarchy-notification-send omarchy-shell \
            omarchy-plugin-list omarchy-plugin-enable omarchy-pkg-add curl v4l2-ctl; do
  ln -s stub "$tools/$tool"
done
ln -s "$tools/stub" "$software/venv/bin/python"

new_home() {
  home="$tmp/$1"
  command_path="$home/.local/bin/omakinesis"
  plugin="$home/.config/omarchy/plugins/yamz8.omakinesis"
  config="$home/config/omarchy/omakinesis.json"
  mkdir -p "$home/runtime"
}

setup() {
  env -i HOME="$home" PATH="$tools" XDG_CONFIG_HOME="$home/config" XDG_DATA_HOME="$tmp/data" \
    XDG_RUNTIME_DIR="$home/runtime" XDG_STATE_HOME="$home/state" XDG_CACHE_HOME="$home/cache" \
    PIP_NO_INDEX=1 PIP_CONFIG_FILE=/dev/null "$1" setup --yes </dev/null >"$home/out" 2>&1
}

new_home cold
setup "$checkout/bin/omakinesis"
[[ -L $command_path && $command_path -ef $checkout/bin/omakinesis ]]
[[ -L $plugin && $plugin -ef $checkout ]]
[[ $(stat -c '%a' "$config") == 600 ]]
jq -e '.tilt == true and .hold == 0.8 and .grab == false and .throw == false and .stretch == false and .fullscreen == false' "$config" >/dev/null
grep -Fxq 'omarchy-plugin-enable yamz8.omakinesis' "$home/calls"
grep -Fxq 'omarchy-shell -q yamz8.omakinesis refresh' "$home/calls"
grep -Fq 'Ready. The camera is off' "$home/out"
echo yes >"$home/running"
setup "$command_path"
grep -Fq 'Camera control is already running' "$home/out"

# A corrupt but nonempty cache needs repair. Never replace it with an
# unchecked download or leave a partial file on a failed retry.
new_home repair
echo damaged >"$software/models/face_landmarker.task"
echo partial >"$home/repair"
if setup "$checkout/bin/omakinesis"; then
  echo "Setup accepted a damaged model" >&2
  exit 1
fi
grep -Fq "not the file" "$home/out"
[[ $(<"$software/models/face_landmarker.task") == damaged ]]
if compgen -G "$software/models/face_landmarker.task.*" >/dev/null; then exit 1; fi
echo placeholder >"$home/repair"
setup "$checkout/bin/omakinesis"
cmp "$software/models/face_landmarker.task" "$home/repair"
[[ $(grep -c '^curl ' "$home/calls") == 2 ]]

# Main's manual installer already created these links. Preserve both links and
# any user settings when upgrading, including when invoked through the link.
new_home upgrade
mkdir -p "$(dirname "$command_path")" "$(dirname "$plugin")" "$(dirname "$config")"
ln -s "$checkout/bin/omakinesis" "$command_path"
ln -s "$checkout" "$plugin"
echo '{"tilt":true,"grab":true,"angle":21,"hold":1.2,"reverse":true}' >"$config"
echo yes >"$home/enabled"
echo yes >"$home/legacy"
before=$(stat -c '%d:%i' "$command_path" "$plugin")
cp "$config" "$home/original"
setup "$command_path"
[[ -f $home/reloaded ]]
cmp "$config" "$home/original"
[[ $before == "$(stat -c '%d:%i' "$command_path" "$plugin")" ]]
if grep -Eq 'enable|rescanPlugins' "$home/calls"; then
  echo "An already enabled checkout was enabled again." >&2
  exit 1
fi

# A hidden bar or tray placement has a layout entry but no visible mark.
echo yes >"$home/hidden"
if setup "$command_path"; then
  echo "Setup reported ready without a visible widget." >&2
  exit 1
fi
grep -q "outside the tray" "$home/out"
[[ $(grep -c 'shell reloadPlugins' "$home/calls") == 1 ]]

# Reloading plugins may still leave the old QML cached under a linked checkout.
new_home stale
echo yes >"$home/enabled"
echo yes >"$home/cached"
if setup "$checkout/bin/omakinesis"; then
  echo "Setup reported ready while the old widget was cached." >&2
  exit 1
fi
[[ -f $home/reloaded ]]
grep -Fq 'omarchy restart shell' "$home/out"

# Even a dangling link can belong to a checkout on a disconnected drive.
for target in command plugin; do
  for state in present dangling; do
    new_home "$target-$state"
    if [[ $target == command ]]; then
      link="$command_path"
      other="$plugin"
    else
      link="$plugin"
      other="$command_path"
    fi
    mkdir -p "$(dirname "$link")"
    if [[ $state == present ]]; then mkdir "$home/unrelated"; fi
    ln -s "$home/unrelated" "$link"
    if setup "$checkout/bin/omakinesis"; then
      echo "Unexpectedly accepted an unrelated $state $target link." >&2
      exit 1
    fi
    grep -Fq "$link" "$home/out"
    [[ $(readlink "$link") == "$home/unrelated" && ! -L $other && ! -e $other ]]
    [[ ! -e $config && ! -e $home/calls ]]
  done
done
[[ ! -e $tmp/data/unexpected && $software/venv/bin/python -ef $tools/stub ]]
echo "ok - setup creates private defaults, preserves upgrades, and declines conflicting links"
