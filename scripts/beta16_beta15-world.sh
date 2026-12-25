set -euo pipefail
T="--bootstrap build/tools/bootstrap.jar --installer build/tools/installer.jar"
test "$(git rev-parse 'refs/tags/v0.75.0-beta.15^{commit}')" = 8a20e834287f3acc78eaad9908310ccf8d693411
git worktree add --detach build/beta15 8a20e834287f3acc78eaad9908310ccf8d693411
python3 build/beta15/scripts/prove_sickos_world.py --work build/old $T
python3 scripts/check_beta16.py grow build/old/server build/hills-beta15.json
python3 scripts/prove_sickos_upgrade.py --stable build/old/server --work build/upgraded $T
python3 - <<'P'
import sys, json; sys.path.insert(0, 'scripts')
from pathlib import Path
import check_beta16 as c
cols, info = c.surface(Path('build/upgraded/server/world'))
Path('build/hills-after-upgrade.json').write_text(json.dumps(cols)); print('RESULT upgraded world:', json.dumps(info))
P
python3 scripts/check_beta16.py same build/hills-beta15.json build/hills-after-upgrade.json
python3 scripts/check_beta16.py place build/upgraded/server build/extra-logs
