#!/usr/bin/env python3
"""THROWAWAY: load one exact pack's server many times; keep the full log of every failed load.

With the EULA not agreed to, the server loads and registers every mod and then
leaves by itself, so one run covers mod loading only and makes no world.
"""
import os, shutil, signal, subprocess, sys, time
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
good = bad = 0
end = time.monotonic() + minutes * 60
while time.monotonic() < end and bad < 6:
    shutil.rmtree(root / "logs", ignore_errors=True); shutil.rmtree(root / "crash-reports", ignore_errors=True)
    start = time.monotonic()
    process = subprocess.Popen(["bash", "run.sh", "nogui"], cwd=root, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True)
    try:
        out = process.communicate(timeout=300)[0]
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL); out = "HUNG\n" + process.communicate()[0]
    n = good + bad + 1
    if "You need to agree to the EULA" in out and process.returncode == 0:
        good += 1
        if good in (1, 2) or good % 25 == 0: print(f"RESULT load {n} fine, {time.monotonic() - start:.0f}s", flush=True)
        if good == 1: shutil.copy(root / "logs/debug.log", kept / "first-good-debug.log")
        continue
    bad += 1
    print(f"RESULT load {n} FAILED, exit code {process.returncode}, {time.monotonic() - start:.0f}s", flush=True)
    (kept / f"failed-{n}.log").write_text(out)
    for path in [*(root / "logs").glob("*.log"), *(root / "crash-reports").glob("*"), *root.glob("hs_err*")]:
        shutil.copy(path, kept / f"failed-{n}-{path.name}.log")
    for line in [l for l in out.splitlines() if "MTSERROR" not in l][-700:]: print("LOG", line[:500])
    sys.stdout.flush()
print(f"RESULT {work.name}: {good} loads fine, {bad} failed", flush=True)
