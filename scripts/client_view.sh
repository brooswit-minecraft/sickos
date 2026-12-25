set -euo pipefail
# The same new world, channels and views for both packs. Beta.16 has no wall layers, so its channels are bare.
if [ "$1" = beta16 ]; then
  git checkout 40d42e8d5a83e76c3be8ad9129aad902a1994e2d -- mods pack pack.toml index.toml
  export NO_WALLS=1
fi
grep -E "^(version|name)" pack.toml
T="--bootstrap build/tools/bootstrap.jar --installer build/tools/installer.jar"
python3 scripts/prove_sickos_world.py --work build/new $T
python3 scripts/check_beta17.py walls build/new/server build/extra-logs
sudo apt-get update -qq
sudo apt-get install -y -qq xvfb xauth xdotool libgl1-mesa-dri libopenal1
status=0
VIEW="17 303 125 -90 32" xvfb-run -a -s "-screen 0 854x480x24" python3 scripts/prove_sickos_client.py --server build/new/server --work build/client $T || status=$?
grep -h "SICKOS \|FAILURE\|error:" build/client/logs/client-gradle.log | cut -c1-300 | head -150 || true
for name in sickos-sky sickos-client; do
  f=build/client/logs/$name.png
  [ -f "$f" ] && base64 -w 4000 "$f" | sed "s/^/PNG $name /"
done
exit $status
