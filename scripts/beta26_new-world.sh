set -euo pipefail
python3 scripts/drop_kiwi.py
make tools
make pack PACKWIZ="$PWD/bin/packwiz"
git diff --stat
if grep -ril "kiwi\|passable" mods pack/roster.toml pack/*manifest.json; then exit 1; fi
T="--bootstrap build/tools/bootstrap.jar --installer build/tools/installer.jar"
python3 scripts/prove_sickos_world.py --work build/new $T
sudo apt-get update -qq
sudo apt-get install -y -qq xvfb xauth xdotool libgl1-mesa-dri libopenal1
status=0
VIEW="65.5 68.5 24 180 25" xvfb-run -a -s "-screen 0 854x480x24" python3 scripts/prove_sickos_client.py --server build/new/server --work build/client $T || status=$?
grep -h "SICKOS \|FAILURE\|error:" build/client/logs/client-gradle.log | head -40 || true
f=build/client/logs/sickos-client.png
if [ -f "$f" ]; then base64 -w 4000 "$f" | sed 's/^/PNG /'; fi
exit $status
