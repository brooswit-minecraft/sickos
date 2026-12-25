#!/usr/bin/env python3
"""THROWAWAY: load one exact pack's server many times; keep the full log of every failed load.

With the EULA not agreed to, the server loads and registers every mod and then
leaves by itself, so one run covers mod loading only and makes no world.
"""
import os, shutil, signal, subprocess, sys, threading, time
from pathlib import Path
repo, work, minutes = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), float(sys.argv[3])
sys.path.insert(0, str(repo / "scripts"))
import prove_sickos_world as p
import sickos_pack
tools = Path("build/tools").resolve()
roster = sickos_pack.load_roster()
root = work / "server"
p.install(root, tools / "bootstrap.jar", tools / "installer.jar", "server")
p.check_install(roster, root, "server")
# The world check reads the NeoForge version from the roster in the same way.
p.install_neoforge(root, os.environ["NEOFORGE"])
(root / "eula.txt").write_text("eula=false\n")
kept = work / "logs"; kept.mkdir()
shutil.copytree(root, work / "server2")
counts = {"fine": 0, "failed": 0}
lock = threading.Lock()
end = time.monotonic() + minutes * 60

def loop(root, name):
    n = 0
    while time.monotonic() < end and counts["failed"] < 6:
        n += 1
        shutil.rmtree(root / "logs", ignore_errors=True); shutil.rmtree(root / "crash-reports", ignore_errors=True)
        start = time.monotonic()
        process = subprocess.Popen(["bash", "run.sh", "nogui"], cwd=root, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True)
        try:
            out = process.communicate(timeout=300)[0]
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL); out = "HUNG\n" + process.communicate()[0]
        took = f"{time.monotonic() - start:.0f}s"
        with lock:
            if "You need to agree to the EULA" in out and process.returncode == 0:
                counts["fine"] += 1
                if counts["fine"] % 20 == 1: print(f"RESULT {counts} last took {took}", flush=True)
                if n == 1: shutil.copy(root / "logs/debug.log", kept / f"good-{name}-debug.log")
                continue
            counts["failed"] += 1
            print(f"RESULT load {name}{n} FAILED, exit code {process.returncode}, {took}", flush=True)
            (kept / f"failed-{name}{n}.log").write_text(out)
            for path in [*(root / "logs").glob("*.log"), *(root / "crash-reports").glob("*"), *root.glob("hs_err*")]:
                shutil.copy(path, kept / f"failed-{name}{n}-{path.name}.log")
            for line in [l for l in out.splitlines() if "MTSERROR" not in l][-700:]: print("LOG", line[:500])
            sys.stdout.flush()

threads = [threading.Thread(target=loop, args=(work / d, "b" if d[6:] else "a")) for d in ("server", "server2")]
for t in threads: t.start()
for t in threads: t.join()
print(f"RESULT {work.name}: {counts}", flush=True)
