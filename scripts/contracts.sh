set -euo pipefail
T="--bootstrap build/tools/bootstrap.jar --installer build/tools/installer.jar"
python3 scripts/prove_sickos_world.py --work build/new $T
sudo apt-get update -qq
sudo apt-get install -y -qq xvfb xauth xdotool libgl1-mesa-dri libopenal1
status=0
xvfb-run -a -s "-screen 0 1024x768x24" python3 scripts/check_contracts.py --server build/new/server --work build/contracts $T || status=$?
grep -hE "SICKOS |\[CHAT\]|FAILURE|error:" build/contracts/logs/client-*.log | cut -c1-600 | head -150 || true
for f in build/contracts/client/screenshots/*.png; do
  [ -f "$f" ] && base64 -w 4000 "$f" | sed "s/^/PNG $(basename "$f" .png) /"
done
exit $status
