#!/usr/bin/env python3
"""THROWAWAY: load one exact pack's server many times; keep the full log of every failed load.

Each run is killed at the first server line after mod loading, so it covers mod
loading and registration only. A run counts as fine only if the class log shows
that Create's AllAdvancements really started (after its items were registered).
"""
import os, re, shutil, signal, subprocess, sys, threading, time
from pathlib import Path
repo, work, minutes = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), float(sys.argv[3])
sys.path.insert(0, str(repo / "scripts"))
import prove_sickos_world as p
import sickos_pack
sys.path.insert(0, str(Path("scripts").resolve()))
from beta16_threads import report
tools = Path("build/tools").resolve()
roster = sickos_pack.load_roster()
root = work / "server"
p.install(root, tools / "bootstrap.jar", tools / "installer.jar", "server")
p.check_install(roster, root, "server")
# The world check reads the NeoForge version from the roster in the same way.
p.install_neoforge(root, os.environ["NEOFORGE"])
(root / "user_jvm_args.txt").write_text("-Xmx5G\n-Xlog:class+init=info:file=init.log:uptime,tid\n")
kept = work / "logs"; kept.mkdir()
shutil.copytree(root, work / "server2")
counts = {"fine": 0, "failed": 0, "split": 0}
lock = threading.Lock()
end = time.monotonic() + minutes * 60

# These come from starting the server itself, which needs every mod loaded.
AFTER = re.compile(r"Starting minecraft server version|Loaded \d+ recipes|Preparing level")

def loop(root, name):
    n = 0
    while time.monotonic() < end and counts["failed"] < 6:
        n += 1
        shutil.rmtree(root / "logs", ignore_errors=True); shutil.rmtree(root / "crash-reports", ignore_errors=True)
        start = time.monotonic()
        process = subprocess.Popen(["bash", "run.sh", "nogui"], cwd=root, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True)
        timer = threading.Timer(300, lambda: os.killpg(process.pid, signal.SIGKILL)); timer.start()
        lines, loaded = [], False
        for line in process.stdout:
            lines.append(line)
            if AFTER.search(line):
                loaded = True; os.killpg(process.pid, signal.SIGKILL); break
        process.wait(); timer.cancel(); out = "".join(lines)
        shutil.rmtree(root / "world", ignore_errors=True)
        took = f"{time.monotonic() - start:.0f}s"
        text, odd = report(root / "init.log", True) if (root / "init.log").is_file() else ("no init log", None)
        with lock:
            counts["split"] += bool(odd)
            if odd or n <= 2: print(f"THREADS {name}{n}: {text}", flush=True)
            started = "AllAdvancements " in text
            if loaded and not started:
                counts["not reached"] = counts.get("not reached", 0) + 1
                print(f"RESULT load {name}{n} stopped before Create's advancements: {lines[-1][:200]}", flush=True)
                continue
            if loaded:
                counts["fine"] += 1
                if counts["fine"] % 10 == 1: print(f"RESULT {counts} last took {took}", flush=True)
                if n == 1: shutil.copy(root / "logs/debug.log", kept / f"good-{name}-debug.log")
                continue
            counts["failed"] += 1
            print(f"THREADS failed {name}{n}: {text}")
            shutil.copy(root / "init.log", kept / f"failed-{name}{n}-init.log")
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
