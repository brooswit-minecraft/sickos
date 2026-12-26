set -euo pipefail
python3 scripts/prove_sickos_world.py --work build/new --bootstrap build/tools/bootstrap.jar --installer build/tools/installer.jar
status=0
python3 scripts/post_dispatchers.py --server build/new/server --work build/contracts || status=$?
for f in build/contracts/logs/posts-?.log; do echo "FULLLOG $(basename "$f") $(wc -l < "$f") lines"; done
echo "SERVERLOG begin"; cat build/contracts/logs/posts-?.log | cut -c1-400 | grep -v "Test \(passed\|failed\)\|cold slanted" | tail -n 1500; echo "SERVERLOG end"
exit $status
