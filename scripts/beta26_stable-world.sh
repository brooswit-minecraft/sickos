set -euo pipefail
T="--bootstrap build/tools/bootstrap.jar --installer build/tools/installer.jar"
test "$(git rev-parse 'refs/tags/v0.74.2^{commit}')" = 2dc3fb99a427c18a3aafbfa9fbc453cf9d57b0d7
git worktree add --detach build/stable 2dc3fb99a427c18a3aafbfa9fbc453cf9d57b0d7
python3 build/stable/scripts/prove_sickos_world.py --work build/stable-world $T
python3 scripts/prove_sickos_upgrade.py --stable build/stable-world/server --work build/upgraded-world $T
