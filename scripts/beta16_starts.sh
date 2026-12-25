set -uo pipefail
here=.
if [ "$PACK" = beta15 ]; then git worktree add --detach build/base15 8a20e834287f3acc78eaad9908310ccf8d693411; here=build/base15; fi
export NEOFORGE=21.1.268
grep -q 'neoforge = "21.1.268"' $here/pack.toml || exit 3
git -C $here rev-parse HEAD; grep -h '^version\|^filename' $here/pack.toml $here/mods/layered-block*.pw.toml $here/mods/create*.pw.toml
python3 scripts/beta16_starts.py $here build/$PACK 26
