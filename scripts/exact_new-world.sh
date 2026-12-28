# The full pack: a new world, a restart, and a real client that joins it. Then who still needs what left the pack.
set -euo pipefail
T="--bootstrap build/tools/bootstrap.jar --installer build/tools/installer.jar"
python3 scripts/prove_sickos_world.py --work build/new $T
sudo apt-get update -qq
sudo apt-get install -y -qq xvfb xauth xdotool libgl1-mesa-dri libopenal1
status=0
VIEW="65.5 68.5 24 180 25" xvfb-run -a -s "-screen 0 854x480x24" python3 scripts/prove_sickos_client.py --server build/new/server --work build/client $T || status=$?
grep -h "SICKOS \|FAILURE\|error:" build/client/logs/client-gradle.log | head -40 || true
f=build/client/logs/sickos-client.png
if [ -f "$f" ]; then base64 -w 4000 "$f" | sed 's/^/PNG /'; fi
python3 scripts/audit_needs.py --work build/refs $T > build/audit.txt || status=$?
grep ">>>\|metadata\|RESULT" build/audit.txt
exit $status
