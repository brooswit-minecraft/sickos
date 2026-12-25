set -euo pipefail
T="--bootstrap build/tools/bootstrap.jar --installer build/tools/installer.jar"
git worktree add --detach build/base18 efef7cb9d4229b331462d07e25a2ac98d6f71e40
python3 build/base18/scripts/prove_sickos_world.py --work build/old $T
python3 scripts/check_beta17.py grid build/old/server build/extra-logs
python3 scripts/prove_sickos_upgrade.py --stable build/old/server --work build/upgraded $T
python3 scripts/check_beta17.py keep build/old/server build/upgraded/server
python3 scripts/check_beta19.py buckets build/upgraded/server build/extra-logs
python3 scripts/check_beta17.py keep build/old/server build/upgraded/server
