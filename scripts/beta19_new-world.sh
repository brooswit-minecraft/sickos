set -euo pipefail
T="--bootstrap build/tools/bootstrap.jar --installer build/tools/installer.jar"
python3 scripts/prove_sickos_world.py --work build/new $T
sudo apt-get update -qq
sudo apt-get install -y -qq xvfb xauth xdotool libgl1-mesa-dri libopenal1
status=0
THROW=true VIEW="65.5 68.5 24 180 25" xvfb-run -a -s "-screen 0 854x480x24" python3 scripts/prove_sickos_client.py --server build/new/server --work build/client $T || status=$?
grep -h "SICKOS \|FAILURE\|error:" build/client/logs/client-gradle.log | head -40 || true
f=build/client/logs/sickos-client.png
if [ -f "$f" ]; then base64 -w 4000 "$f" | sed 's/^/PNG /'; fi
# Dynamic Atmosphere 1.13.0 must refuse the Dynamic Despawn the pack had, or its pin could have stayed apart.
cp -r build/new/server build/older-despawn
rm build/older-despawn/mods/dynamicdespawn-*.jar
curl -fsSL --retry 3 -o build/older-despawn/mods/dynamicdespawn-0.3.3.jar https://github.com/brooswit-minecraft/dynamic-despawn/releases/download/v0.3.3/dynamicdespawn-0.3.3.jar
echo "7473968d9f4a512f590320b9aa00c98388e04feab93dd694a29f36fcf98baf33  build/older-despawn/mods/dynamicdespawn-0.3.3.jar" | sha256sum -c
(cd build/older-despawn && timeout 300 bash run.sh nogui < /dev/null > refused.log 2>&1) || true
grep -i -m5 "dynamicdespawn.*0\.4\.0\|0\.4\.0.*dynamicdespawn\|dynamicdespawn.*requires\|requires.*dynamicdespawn" build/older-despawn/refused.log | sed 's/^/RESULT older Dynamic Despawn: /' || { tail -40 build/older-despawn/refused.log; status=1; }
if grep -q 'For help, type "help"' build/older-despawn/refused.log; then echo "RESULT it started all the same"; status=1; fi
exit $status
