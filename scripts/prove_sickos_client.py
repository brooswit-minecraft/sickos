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
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sickos_pack  # noqa: E402
from active_suite import SuiteError, require  # noqa: E402
from prove_sickos_world import PORT, boot, check_install, expected_mods, install  # noqa: E402

FIXTURE = sickos_pack.ROOT / "tests" / "fixtures" / "client-probe"
OPTIONS = ("onboardAccessibility:false\nrenderDistance:5\nsimulationDistance:5\nmaxFps:20\n"
           "pauseOnLostFocus:false\ntutorialStep:none\njoinedFirstServer:true\nskipMultiplayerWarning:true\n")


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
            deadline = time.monotonic() + 420
            while client.poll() is None:
                require(time.monotonic() < deadline, "the client never drew the world for long enough")
                time.sleep(2)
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
    extra = [Path(p) for p in os.environ.get("TRY_JARS", "").split()]  # TEMPORARY
    for jar in extra:
        shutil.copy(jar, game / "mods")
        shutil.copy(jar, server_root / "mods")
    (game / "options.txt").write_text(OPTIONS, encoding="utf-8")
    shutil.copytree(FIXTURE, project)
    neoforge = roster["pack"]["versions"]["neoforge"]
    try:
        boot(server_root, "server-with-client", logs,
             lambda server: play(server, game, project, neoforge, logs / "client-gradle.log"))
    finally:
        for name in ("logs/latest.log", "logs/debug.log", "screenshots/sickos-client.png", "sickos-client.json"):
            if (game / name).is_file():
                shutil.copy(game / name, logs / Path(name).name)
        for report in (game / "crash-reports").glob("*.txt"):
            shutil.copy(report, logs)

    require((game / "sickos-client.json").is_file(), "the client quit without a report")
    seen = json.loads((game / "sickos-client.json").read_text(encoding="utf-8"))
    print(f"      the client saw: {json.dumps(seen)}", flush=True)
    expected = expected_mods(roster, "client") | {"sickostestclient"}
    expected |= set(os.environ.get("TRY_IDS", "").split())  # TEMPORARY
    require(set(seen["mods"]) == expected, f"loaded mods differ: {sorted(set(seen['mods']) ^ expected)}")
    print(f"OK    the client loaded exactly the {len(expected) - 1} expected mod ids", flush=True)
    require(seen["dimension"] == "minecraft:overworld" and seen["maxY"] == 383,
            "the client is not in FreeTerraForged's Overworld")
    print(f"OK    the client drew FreeTerraForged's Overworld: {seen['sections']} terrain sections", flush=True)
    require(seen["screen"] == "none", f"a mod keeps a screen open over the game: {seen['screen']}")
    print("OK    no error or other screen covers the game", flush=True)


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
