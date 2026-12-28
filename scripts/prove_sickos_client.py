#!/usr/bin/env python3
"""Start a real Sickos client and join the fresh world with it.

Runs after prove_sickos_world.py, on the server and world it left behind, on a
virtual screen (needs DISPLAY and Gradle). The client gets the pack's client
files from packwiz, plus the test-only probe in tests/fixtures/client-probe. It
runs from NeoForge's development launcher, so nobody signs in, and only talks to
the throwaway server on this machine.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sickos_pack  # noqa: E402
from active_suite import SuiteError, require  # noqa: E402
from prove_sickos_world import PORT, boot, check_install, install  # noqa: E402

FIXTURE = sickos_pack.ROOT / "tests" / "fixtures" / "client-probe"
OPTIONS = ("onboardAccessibility:false\nrenderDistance:7\nsimulationDistance:5\nmaxFps:20\n"
           "pauseOnLostFocus:false\ntutorialStep:none\njoinedFirstServer:true\nskipMultiplayerWarning:true\n")


def client_mods(roster):
    ids = {"minecraft", "neoforge"}
    for entry in sickos_pack.entries(roster, "client"):
        ids |= set(entry["mods"]) | set(entry["bundled"])
    return ids


def where(server):
    answer = server.run("data get entity @a[limit=1] Pos", r"has the following entity data: \[([^\]]*)\]")
    return [float(value.strip().rstrip("d")) for value in answer.group(1).split(",")]


def throw_across_the_view(server, eye):
    """TEMPORARY: a fresh water and a fresh lava bucket fly past in front of the player."""
    for y, liquid in ((eye - 2, "water"), (eye + 1, "lava")):
        for command in (f"setblock 59 {y} 60 minecraft:air", f"setblock 60 {y} 60 minecraft:air",
                        f'setblock 60 {y} 60 minecraft:dispenser[facing=east]{{Items:[{{Slot:0b,id:"minecraft:{liquid}_bucket",count:1}}]}}',
                        f"setblock 59 {y} 60 minecraft:redstone_block"):
            server.process.stdin.write(command + "\n")
    server.process.stdin.flush()


def drive_step(server, words):
    """TEMPORARY: put the player at the route, then hold the real W key."""
    if words[0] == "SPOT":
        x, y, z, yaw = words[1:5]
        server.run(f"tp @a {x} {y} {z} {yaw} 30", r"Teleported")
        print("      driving: game mode before:", server.run("data get entity @a[limit=1] playerGameType", r"entity data: (\d)").group(1), flush=True)
        server.process.stdin.write("gamemode creative @a\n")
        server.process.stdin.flush()
        server.run(f"give @a {os.environ['TRY_VEHICLE']}", r"Gave 1")
        print(f"      driving: {os.environ['TRY_VEHICLE']} handed over at {x} {y} {z}", flush=True)
    elif words[0] == "READY":
        window = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "Minecraft"], check=True,
                                stdout=subprocess.PIPE, text=True).stdout.split()[-1]
        subprocess.run(["xdotool", "windowfocus", "--sync", window], check=True, timeout=20)
        before = where(server)
        subprocess.run(["xdotool", "keydown", "w"], check=True)
        time.sleep(6)
        subprocess.run(["xdotool", "keyup", "w"], check=True)
        time.sleep(4)
        after = where(server)
        moved = ((after[0] - before[0]) ** 2 + (after[2] - before[2]) ** 2) ** 0.5
        DROVE.append(moved)
        print(f"      driving: the server had the driver at {before} before W and at {after} after: {moved:.1f} blocks", flush=True)


DROVE = []


def count_problems(name, text, marker):
    """TEMPORARY: errors and warnings before and after a marker, grouped."""
    before, _, after = text.partition(marker)
    for part, lines in (("until then", before), ("after it", after)):
        found = {}
        for line in lines.splitlines():
            match = re.search(r"/(ERROR|FATAL|WARN)\] ?(.*)", line)
            kind = match.group(1) if match else "MTSERROR" if "MTSERROR" in line else None
            if kind:
                group = re.sub(r"[0-9a-f-]{36}|-?\d+(\.\d+)?", "#", (match.group(2) if match else line))[:170]
                found.setdefault(kind, {}).setdefault(group, 0)
                found[kind][group] += 1
        print(f"COUNT {name}, {part} ({marker}): " + (", ".join(
            f"{sum(groups.values())} {kind}" for kind, groups in sorted(found.items())) or "none"))
        for kind, groups in sorted(found.items()):
            for group, times in sorted(groups.items(), key=lambda item: -item[1])[:25]:
                print(f"COUNT   {name} {part} {kind} x{times} {group}")


def play(server, game, project, neoforge, log):
    """Run the client until it reports and quits by itself."""
    with log.open("w", encoding="utf-8") as output:
        client = subprocess.Popen(
            ["gradle", "-p", str(project), "runClient", "--no-daemon", f"-PneoVersion={neoforge}",
             f"-PgameDir={game}", f"-Pjoin=127.0.0.1:{PORT}"],
            stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            server.expect(r"\w+ joined the game", 900, "the client to join")
            print("OK    a real client with every client mod joined the server", flush=True)
            for command in ("gamemode spectator @a", "time set 4000", "gamerule doDaylightCycle false", "weather clear"):
                server.process.stdin.write(command + "\n")
            server.process.stdin.flush()
            x, z, up, yaw, pitch = os.environ["VIEW"].split()   # so far above the ground that is there
            server.run(f"execute positioned {x} 0 {z} positioned over motion_blocking_no_leaves run tp @a ~ ~{up} ~ {yaw} {pitch}", r"Teleported")
            spot = where(server); eye = int(spot[1])
            print(f"      looking from {spot}, {up} above the ground", flush=True)
            deadline = time.monotonic() + 420
            thrown = 0
            said = 0  # TEMPORARY: answers to the driving probe
            while client.poll() is None:
                require(time.monotonic() < deadline, "the client never drew the world for long enough")
                lines = [line for line in log.read_text(encoding="utf-8", errors="replace").splitlines(True)
                         if line.endswith("\n") and "SICKOS DRIVE " in line]
                for line in lines[said:]:
                    deadline = max(deadline, time.monotonic() + 120)
                    drive_step(server, line.split("SICKOS DRIVE ", 1)[1].split())
                said = len(lines)
                if os.environ.get("THROW") and time.monotonic() > thrown + 0.7:
                    thrown = time.monotonic()
                    throw_across_the_view(server, eye)
                time.sleep(0.25)
        finally:
            if client.poll() is None:
                os.killpg(client.pid, signal.SIGKILL)
                client.wait()
    require(client.returncode == 0, f"the client ended with code {client.returncode}")


def prove(roster, server_root, work, bootstrap, installer):
    logs = work / "logs"
    require(not work.exists(), f"{work} already exists; this only runs in a new folder")
    logs.mkdir(parents=True)
    game, project = work / "client", work / "probe"
    install(game, bootstrap, installer, "client")
    check_install(roster, game, "client")
    (game / "options.txt").write_text(OPTIONS, encoding="utf-8")
    shutil.copytree(FIXTURE, project)
    neoforge = roster["pack"]["versions"]["neoforge"]
    try:
        boot(server_root, "server-with-client", logs,
             lambda server: play(server, game, project, neoforge, logs / "client-gradle.log"))
    finally:
        for name in ("logs/latest.log", "logs/debug.log", "screenshots/sickos-client.png", "sickos-client.json",
                     "screenshots/sickos-drive.png", "sickos-drive.json"):
            if (game / name).is_file():
                shutil.copy(game / name, logs / Path(name).name)
        for report in (game / "crash-reports").glob("*.txt"):
            shutil.copy(report, logs)

    count_problems("client", (logs / "client-gradle.log").read_text(encoding="utf-8", errors="replace"), "SICKOS REPORT")
    count_problems("server", (logs / "server-with-client.log").read_text(encoding="utf-8", errors="replace"), "joined the game")
    require((game / "sickos-client.json").is_file(), "the client quit without a report")
    seen = json.loads((game / "sickos-client.json").read_text(encoding="utf-8"))
    print(f"      the client saw: {json.dumps(seen)}", flush=True)
    expected = client_mods(roster) | {"sickostestclient"}
    require(set(seen["mods"]) == expected, f"loaded mods differ: {sorted(set(seen['mods']) ^ expected)}")
    print(f"OK    the client loaded exactly the {len(expected) - 1} expected mod ids", flush=True)
    require(seen["dimension"] == "minecraft:overworld" and seen["maxY"] == 383,
            "the client is not in FreeTerraForged's Overworld")
    print(f"OK    the client drew FreeTerraForged's Overworld: {seen['sections']} terrain sections", flush=True)
    if os.environ.get("THROW"):
        require(seen["drops"] > 0, "the client never had a thrown drop in its world")
        print(f"OK    the client had up to {seen['drops']} thrown drops in view at once", flush=True)
    require(seen["screen"] == "none", f"a mod keeps a screen open over the game: {seen['screen']}")
    print("OK    no error or other screen covers the game", flush=True)
    if os.environ.get("SICKOS_DRIVE") == "true":
        drove = json.loads((game / "sickos-drive.json").read_text(encoding="utf-8"))
        print(f"      the drive: {json.dumps(drove)}", flush=True)
        require(drove["end"] == "drove" and drove["moved"] > 5 and DROVE and DROVE[0] > 5, "the vehicle did not drive")
        print(f"OK    a real W key drove {drove['vehicle']} {drove['moved']:.1f} blocks", flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--server", required=True, type=Path, help="the server prove_sickos_world.py left")
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--bootstrap", required=True, type=Path)
    parser.add_argument("--installer", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        require(os.environ.get("DISPLAY"), "a client needs a screen; run this under xvfb-run")
        prove(sickos_pack.load_roster(), args.server.resolve(), args.work.resolve(),
              args.bootstrap.resolve(), args.installer.resolve())
    except (SuiteError, OSError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("OK: a real client plays in the fresh Sickos world")
    return 0


if __name__ == "__main__":
    sys.exit(main())
