set -euo pipefail
T="--bootstrap build/tools/bootstrap.jar --installer build/tools/installer.jar"
git worktree add --detach build/base 29c4fe6e7801ec7ff6986a468c4752b9b0e10858
python3 build/base/scripts/prove_sickos_world.py --work build/old $T
python3 scripts/check_beta17.py grid build/old/server build/extra-logs
python3 scripts/prove_sickos_upgrade.py --stable build/old/server --work build/upgraded $T
python3 scripts/check_beta17.py keep build/old/server build/upgraded/server
python3 scripts/check_beta26.py build/old/server build/upgraded/server build/extra-logs
