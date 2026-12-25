set -euo pipefail
T="--bootstrap build/tools/bootstrap.jar --installer build/tools/installer.jar"
git worktree add --detach build/base16 40d42e8d5a83e76c3be8ad9129aad902a1994e2d
python3 build/base16/scripts/prove_sickos_world.py --work build/old $T
python3 scripts/check_beta17.py grow build/old/server build/hills-beta16.json
python3 scripts/check_beta17.py grid build/old/server build/extra-logs
python3 scripts/prove_sickos_upgrade.py --stable build/old/server --work build/upgraded $T
python3 scripts/check_beta17.py keep build/old/server build/upgraded/server
python3 scripts/check_beta17.py walls build/upgraded/server build/extra-logs
python3 scripts/check_beta17.py keep build/old/server build/upgraded/server
