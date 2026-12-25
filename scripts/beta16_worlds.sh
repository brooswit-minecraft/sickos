set -uo pipefail
T="--bootstrap build/tools/bootstrap.jar --installer build/tools/installer.jar"
here=.
if [ "$PACK" = beta15 ]; then git worktree add --detach build/base15 8a20e834287f3acc78eaad9908310ccf8d693411; here=build/base15; fi
git -C $here rev-parse HEAD
show() {
  echo "RESULT $PACK world $1 FAILED"
  for f in build/$PACK-$1/logs/*-debug.log build/$PACK-$1/server/logs/debug.log; do [ -f "$f" ] && last=$f; done
  mkdir -p build/logs; cp "$last" build/logs/failed-$PACK-$1-debug.log; cp build/$PACK-$1/server/crash-reports/* build/logs/ 2>/dev/null
  echo "LOG from $last"; grep -v MTSERROR "$last" | grep -n -m1 -B15 -A150 -E "FATAL|ERROR\]|Exception" | cut -c1-500 | sed 's/^/LOG /'
  for i in $(ls -t build/init-*.log 2>/dev/null | head -1); do python3 scripts/beta16_threads.py $i | sed 's/^/THREADS /'; cp $i build/logs/; done
}
ok=0; bad=0; n=0; end=$((SECONDS + 2400)); status=0
while [ $SECONDS -lt $end ] && [ $bad -lt 5 ]; do
  n=$((n+1)); rm -f build/init-*.log
  # The first world runs with nothing added; later ones also note class starts.
  [ $n -gt 1 ] && export JDK_JAVA_OPTIONS="-Xlog:class+init=info:file=$PWD/build/init-%p.log:uptime,tid"
  if python3 $here/scripts/prove_sickos_world.py --work build/$PACK-$n $T > build/out.txt 2>&1; then
    ok=$((ok+1)); [ $n = 1 ] && grep "OK" build/out.txt | cut -c1-300
    unset JDK_JAVA_OPTIONS
    [ $n = 1 ] && { python3 scripts/check_beta16.py grow build/$PACK-1/server build/hills-$PACK.json || status=1; }
    echo "RESULT $PACK: $ok new worlds fine, $bad failed"
  else
    bad=$((bad+1)); unset JDK_JAVA_OPTIONS; tail -5 build/out.txt | cut -c1-300; show $n
  fi
  rm -rf build/$PACK-$n
done
echo "RESULT $PACK end: $ok new worlds fine (3 server starts each), $bad failed"; exit $status
