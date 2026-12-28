#!/usr/bin/env python3
"""Throwaway: what the game's rule for a village start costs in the exact pinned pack (tests/fixtures/village-probe)."""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prove_sickos_world as world  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("--work", required=True, type=Path)
parser.add_argument("--bootstrap", required=True, type=Path)
parser.add_argument("--installer", required=True, type=Path)
args = parser.parse_args()
roster = world.sickos_pack.load_roster()
root, logs = args.work.resolve() / "server", args.work.resolve() / "logs"
logs.mkdir(parents=True)
world.install(root, args.bootstrap.resolve(), args.installer.resolve(), "server")
world.check_install(roster, root, "server")
world.install_neoforge(root, roster["pack"]["versions"]["neoforge"])
world.write_preset(root, logs)
world.FIXTURE = world.sickos_pack.ROOT / "tests" / "fixtures" / "village-probe"
world.shutil.rmtree(root / "helper")


def steps(server):
    end = time.monotonic() + 45 * 60
    while True:
        match = server.expect(r"SICKOS PROBE (.*)", end - time.monotonic(), "the village probe")
        print(match.group(1).rstrip(), flush=True)
        if match.group(1).startswith("DONE"):
            return
        world.require(not match.group(1).startswith("FAILED"), "the probe failed")


world.build_preset_writer(root)
world.boot(root, "village-probe", logs, steps)
