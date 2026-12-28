set -euo pipefail
make pack-check
make tools
make check pack-verify PACKWIZ="$PWD/bin/packwiz"
for t in test_sickos_pack test_side_specific_pins test_sickos_upgrade; do python3 -m unittest discover -s tests -p "$t.py"; done
python3 scripts/audit_needs.py --work build/refs --bootstrap build/tools/bootstrap.jar --installer build/tools/installer.jar > build/audit.txt
grep ">>>\|metadata" build/audit.txt
