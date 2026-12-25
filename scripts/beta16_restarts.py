#!/usr/bin/env python3
"""THROWAWAY: restart one fresh world many times and show why a start fails."""
import glob, os, re, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "scripts"))
from prove_sickos_world import READY, Server
root, times = Path(sys.argv[2]).resolve(), int(sys.argv[3])
bad = 0
for n in range(1, times + 1):
    before = set(glob.glob(str(root / "crash-reports/*")) + glob.glob(str(root / "hs_err*")))
    start = time.monotonic()
    with Server(root) as server:
        try:
            server.expect(READY.pattern, 420, "ready")
            took = time.monotonic() - start
            server.run("list", r"players online")
            server.shutdown()
            print(f"RESULT restart {n}: ready after {took:.0f}s, stopped cleanly", flush=True)
        except Exception as error:
            bad += 1
            time.sleep(3)
            print(f"RESULT restart {n}: FAILED, {error}, exit code {server.process.poll()}", flush=True)
            tail = [l.rstrip()[:400] for l in server.log if "MTSERROR" not in l]
            for l in tail[-70:]: print("LOG", l)
            for path in sorted(set(glob.glob(str(root / "crash-reports/*")) + glob.glob(str(root / "hs_err*"))) - before):
                print("REPORT", path)
                for l in Path(path).read_text(errors="replace").splitlines()[:90]: print("REPORT", l[:400])
            sys.stdout.flush()
print(f"RESULT {root.parent.name}: {bad} of {times} restarts failed", flush=True)
