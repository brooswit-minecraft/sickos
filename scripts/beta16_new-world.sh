set -euo pipefail
T="--bootstrap build/tools/bootstrap.jar --installer build/tools/installer.jar"
python3 scripts/prove_sickos_world.py --work build/new $T
python3 scripts/check_beta16.py grow build/new/server build/hills-beta16.json
sudo apt-get update -qq
sudo apt-get install -y -qq xvfb xauth xdotool libgl1-mesa-dri libopenal1
status=0
HILLS="$PWD/build/hills-beta16.json" xvfb-run -a -s "-screen 0 854x480x24" python3 scripts/prove_sickos_client.py --server build/new/server --work build/client $T || status=$?
grep -h "SICKOS \|FAILURE\|error:" build/client/logs/client-gradle.log | head -40 || true
f=build/client/logs/sickos-client.png
if [ -f "$f" ]; then base64 -w 4000 "$f" | sed 's/^/PNG /'; fi
exit $status
