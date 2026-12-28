# A world made and played by the beta.25 pack, opened by the pack under test, and restarted.
set -euo pipefail
T="--bootstrap build/tools/bootstrap.jar --installer build/tools/installer.jar"
git worktree add --detach build/base 29c4fe6e7801ec7ff6986a468c4752b9b0e10858
python3 build/base/scripts/prove_sickos_world.py --work build/old $T
python3 scripts/check_layers.py grid build/old/server build/extra-logs
python3 scripts/check_trees.py plant build/old/server build/extra-logs
python3 scripts/prove_sickos_upgrade.py --stable build/old/server --work build/upgraded $T
python3 scripts/check_layers.py keep build/old/server build/upgraded/server
python3 scripts/check_trees.py check build/upgraded/server build/extra-logs
python3 scripts/check_new_blocks.py build/old/server build/upgraded/server build/extra-logs
