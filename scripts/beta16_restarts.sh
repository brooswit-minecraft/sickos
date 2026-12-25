set -uo pipefail
T="--bootstrap build/tools/bootstrap.jar --installer build/tools/installer.jar"
here=.
if [ "$PACK" = beta15 ]; then git worktree add --detach build/beta15 8a20e834287f3acc78eaad9908310ccf8d693411; here=build/beta15; fi
python3 $here/scripts/prove_sickos_world.py --work build/$PACK $T || { echo "RESULT the usual check failed"; grep -v MTSERROR build/$PACK/logs/restart.log | tail -n 70 | cut -c1-400 | sed 's/^/LOG /'; for f in build/$PACK/server/crash-reports/*; do head -90 "$f" | cut -c1-400 | sed 's/^/REPORT /'; done; }
python3 scripts/beta16_restarts.py $here build/$PACK/server 14
