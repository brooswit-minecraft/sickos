#!/usr/bin/env python3
"""THROWAWAY, branch claude/quad-rear-trace only: never merge.

Drives the same quad over the same ground in the same world on one machine, with
and without Dynamic Immersive Vehicles, and writes what the server saw each tick.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prove_sickos_client as client  # noqa: E402
import prove_sickos_world as world  # noqa: E402
import sickos_pack  # noqa: E402
from active_suite import SuiteError, require  # noqa: E402

FIXTURE = sickos_pack.ROOT / "tests" / "fixtures" / "quad-trace"
DIV_JAR = "dynamic-immersive-vehicles-*.jar"
ROUTES = {"natural": "171 105 955 0 1", "flat": "171 160 955 0 1"}
DEBUG = "-Ddiv.debugGroundContact=true -Ddiv.debugGroundContactTicks=3000"
# The mod's own first-start settings for the quad; a tuned run only adds to them.
QUAD = {"selfRightStrength": 200.0, "selfRightDamping": 80.0, "selfRightMaxTorque": 600.0,
        "selfRightFadeStartDegrees": 10.0, "selfRightFadeEndDegrees": 50.0}
# name: (with DIV, extra server flags, extra quad settings)
RUNS = {
    "div-1": (True, "", None),
    "iv-1": (False, "", None),
    "div-2": (True, DEBUG, None),
    "iv-2": (False, "", None),
    "div-low-both": (True, DEBUG, {"driveForce": 2500.0, "brakeForce": 2500.0}),
    "div-low-drive": (True, "", {"driveForce": 2500.0}),
}


def add_logger(root):
    build = root / "quad-helper"
    (build / "classes").mkdir(parents=True)
    libraries = sorted((root / "libraries").rglob("*.jar"),
                       key=lambda path: (not path.name.startswith("neoforge-"), "slim" in path.name, str(path)))
    classpath = os.pathsep.join(str(path) for path in [*libraries, *sorted((root / "mods").glob("Immersive*.jar"))])
    result = subprocess.run(["javac", "-proc:none", "-nowarn", "--release", "21", "-cp", classpath,
                             "-d", str(build / "classes"), str(FIXTURE / "src/sickostest/QuadTrace.java")],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120)
    require(result.returncode == 0, f"the logger did not compile:\n{result.stdout}")
    with world.zipfile.ZipFile(root / "mods" / "sickos-test-quad-trace.jar", "w") as archive:
        for folder in (build / "classes", FIXTURE / "resources"):
            for path in sorted(folder.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(folder).as_posix())


def make_ground(server):
    server.run("forceload add 150 930 190 1050", r"chunks? in minecraft:overworld|Marked", 300)
    for corner in ("150 100 930", "190 100 1050", "150 100 1050", "190 100 930"):
        deadline = world.time.monotonic() + 300
        while server.run(f"execute if loaded {corner}", r"Test (passed|failed)").group(1) != "passed":
            require(world.time.monotonic() < deadline, f"never generated {corner}")
            world.time.sleep(2)
    server.run("fill 161 159 940 181 159 1040 minecraft:stone", r"Successfully filled")
    server.run("forceload remove all", r"[Uu]nmarked|no longer|removed", 60)
    server.run("save-all flush", r"Saved the game", 300)


def summarize(name, rows, moved):
    data = [{key: (value if value in ("true", "false") else float(value)) for key, value in row.items()} for row in rows]
    first = next((index for index, row in enumerate(data) if row["throttle"] > 0.5), None)
    require(first is not None, f"{name}: the throttle never opened")
    window = data[first:first + 220]
    start = data[max(0, first - 1)]
    away = max(((row["x"] - start["x"]) ** 2 + (row["z"] - start["z"]) ** 2) ** 0.5 for row in window)
    ups = [row["noseUp"] for row in window]
    gaps = sorted(row["gapMs"] for row in window)
    works = sorted(row["workMs"] for row in window)
    pressed = sum(row["throttle"] > 0.5 for row in window)
    return {
        "run": name, "vehicles": sorted({int(row["vehicles"]) for row in data}), "throttleTicks": pressed,
        "restNoseUp": start["noseUp"], "maxNoseUp": max(ups), "atTick": ups.index(max(ups)), "maxNoseDown": -min(ups),
        "downAtTick": ups.index(min(ups)), "blocks": round(away, 2), "topSpeed": max(abs(row["speed"]) for row in window),
        "maxRise": round(max(row["y"] for row in window) - start["y"], 2),
        "workMeanMs": round(sum(works) / len(works), 1), "workMaxMs": works[-1],
        "gapMeanMs": round(sum(gaps) / len(gaps), 1), "gapP95Ms": gaps[int(len(gaps) * .95)], "gapMaxMs": gaps[-1],
        "rpm": [min(row["rpm"] for row in window), max(row["rpm"] for row in window)],
        "ivForceMax": max(row["force"] for row in window), "driver": [round(value, 1) for value in moved]}, first


def drive(name, base, work, ground, neoforge, project):
    with_div, flags, extra = RUNS[name]
    logs, root, game = work / "logs" / name, base / "server", work / name
    logs.mkdir(parents=True)
    # Same world, same settings folder and same mods every time, except the one jar.
    for folder in ("world", "config", "mods", "logs", "crash-reports"):
        shutil.rmtree(root / folder, ignore_errors=True)
    for folder in ("world", "config", "mods"):
        shutil.copytree(base / "kept" / folder, root / folder)
    shutil.copytree(base / "client", game)
    for place in (root, game):
        jars = list((place / "mods").glob(DIV_JAR))
        require(len(jars) == 1, f"{name}: expected one DIV jar, found {jars}")
        if not with_div:
            jars[0].unlink()
        if extra:
            settings = {"templates": {}, "vehicles": {"mtsofficialpack:quad": {**QUAD, **extra}}, "parts": {}}
            (place / "config" / "dynamic-immersive-vehicles.json").write_text(json.dumps(settings), encoding="utf-8")
    (root / "user_jvm_args.txt").write_text(f"-Xmx6G\n{flags}\n".replace(" -D", "\n-D"), encoding="utf-8")
    (root / "quad-trace.csv").unlink(missing_ok=True)
    os.environ["QUAD_ROUTE"] = ROUTES[ground]
    client.DROVE.clear()
    try:
        world.boot(root, "server", logs,
                   lambda server: client.play(server, game, project, neoforge, logs / "client.log"))
    finally:
        for path in (root / "quad-trace.csv", root / "config" / "dynamic-immersive-vehicles.json",
                     game / "sickos-drive.json", game / "screenshots" / "sickos-drive.png"):
            if path.is_file():
                shutil.copy(path, logs)
    loaded = world.loaded_mods(logs, "server")
    require(("dynamicimmersivevehicles" in loaded) == with_div, f"{name}: DIV loaded: {not with_div}")
    require("mts" in loaded and "sable" in loaded, f"{name}: IV or Sable is missing")
    seen = json.loads((game / "sickos-drive.json").read_text(encoding="utf-8"))
    require(seen["end"] == "drove", f"{name}: {seen}")
    rows = list(csv.DictReader((logs / "quad-trace.csv").open(encoding="utf-8")))
    result, first = summarize(name, rows, client.DROVE)
    result.update(ground=ground, clientMoved=round(seen["moved"], 2), mods=len(loaded),
                  behind=sum("Can't keep up" in line for line in (logs / "server.log").read_text(encoding="utf-8").splitlines()))
    require(result["vehicles"] == [1], f"{name}: vehicles in the world: {result['vehicles']}")
    print("RESULT " + json.dumps(result), flush=True)
    for row in rows[max(0, first - 5):first + 220]:
        print(f"ROW {name} " + ",".join(row.values()))
    for line in (logs / "server.log").read_text(encoding="utf-8").splitlines():
        if "QUAD " in line and name in ("div-1", "iv-1"):
            print(f"DUMP {name} " + line.split("QUAD ", 1)[1][:3000])
    shutil.rmtree(game)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--ground", required=True, choices=ROUTES)
    parser.add_argument("--runs", default=",".join(RUNS))
    parser.add_argument("--bootstrap", required=True, type=Path)
    parser.add_argument("--installer", required=True, type=Path)
    args = parser.parse_args()
    require(os.environ.get("DISPLAY"), "a client needs a screen; run this under xvfb-run")
    os.environ.update(SICKOS_DRIVE="true", TRY_VEHICLE="mts:mtsofficialpack.quad_olive")
    roster, work = sickos_pack.load_roster(), args.work.resolve()
    base, neoforge = work / "base", roster["pack"]["versions"]["neoforge"]
    (work / "logs").mkdir(parents=True)
    root = base / "server"
    world.install(root, args.bootstrap.resolve(), args.installer.resolve(), "server")
    world.check_install(roster, root, "server")
    world.install_neoforge(root, neoforge)
    world.write_preset(root, work / "logs")
    shutil.copytree(root / "config", base / "kept" / "config")
    add_logger(root)
    world.boot(root, "make-ground", work / "logs", make_ground)
    shutil.copytree(root / "world", base / "kept" / "world")
    shutil.copytree(root / "mods", base / "kept" / "mods")
    world.install(base / "client", args.bootstrap.resolve(), args.installer.resolve(), "client")
    world.check_install(roster, base / "client", "client")
    (base / "client" / "options.txt").write_text(client.OPTIONS, encoding="utf-8")
    project = work / "probe"
    shutil.copytree(client.FIXTURE, project)

    results, failed = [], []
    for name in args.runs.split(","):
        print(f"::group::{name} on {args.ground} ground", flush=True)
        try:
            results.append(drive(name, base, work, args.ground, neoforge, project))
        except (SuiteError, OSError, ValueError, KeyError, subprocess.SubprocessError):
            failed.append(name)
            traceback.print_exc()
            log = work / "logs" / name / "client.log"
            if log.is_file():
                print("".join(log.read_text(encoding="utf-8", errors="replace").splitlines(True)[-60:]))
        print("::endgroup::", flush=True)
    (work / "logs" / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(json.dumps(results, indent=1))
    print(f"failed runs: {failed or 'none'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
