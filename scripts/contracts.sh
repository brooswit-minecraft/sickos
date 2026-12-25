set -euo pipefail
T="--bootstrap build/tools/bootstrap.jar --installer build/tools/installer.jar"
python3 scripts/prove_sickos_world.py --work build/new $T
sudo apt-get update -qq
sudo apt-get install -y -qq xvfb xauth xdotool libgl1-mesa-dri libopenal1
sudo fallocate -l 8G /spare-swap; sudo chmod 600 /spare-swap; sudo mkswap /spare-swap >/dev/null; sudo swapon /spare-swap
for n in 91 92; do Xvfb ":$n" -screen 0 1024x768x24 -nolisten tcp >/dev/null 2>&1 & done
sleep 2
status=0
python3 scripts/check_contracts.py --server build/new/server --work build/contracts $T || status=$?
for f in build/contracts/logs/*.log; do case "$f" in *debug*) continue;; esac
  echo "FULLLOG $(basename "$f") $(wc -l < "$f") lines"; done
grep -hE "SICKOS (DRAWN|QUIT)|\[CHAT\]|FAILURE|error:" build/contracts/logs/client-*.log | cut -c1-300 | head -300 || true
echo "SERVERLOG begin"; cat build/contracts/logs/contracts-?.log | cut -c1-400 | tail -n 1500; echo "SERVERLOG end"
for f in build/contracts/client-*/screenshots/*.png; do
  [ -f "$f" ] && base64 -w 4000 "$f" | sed "s/^/PNG $(basename "$f" .png) /"
done
exit $status
