#!/usr/bin/env python3
"""Open a world made by the last stable Sickos with the pack in this checkout.

The world is not a saved file: the stable release's own prove_sickos_world.py
makes it in the same job, so it holds real terrain and that script's test
blocks. This script copies it, so the stable server's folder stays as it was.
Like that script, it only uses a throwaway server on 127.0.0.1.

 1. The new pack is installed in a new folder, without a world of its own.
 2. It starts on the copied world, with exactly the expected mods.
 3. The test blocks from the stable pack are still there.
 4. A block of every mod that stable didn't have can be placed, and new land
    next to the old land generates.
 5. In the old land itself, no kind of modded block that was common is gone.
 6. A restart keeps the old and the new blocks.

Usage: prove_sickos_upgrade.py --stable DIR --work DIR --bootstrap JAR --installer JAR
DIR for --stable is the server folder the stable release's script left behind.
"""

from __future__ import annotations

import argparse
import collections
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sickos_pack  # noqa: E402
from active_suite import SuiteError, require  # noqa: E402
from prove_sickos_world import (CHANGED, OVERLAY, OVERLAY_LINE, PRESET, blockstates, boot, chunks,  # noqa: E402
                                check_install, expected_mods, install, install_neoforge, loaded_mods,
                                summarize_problems)

# What the stable release's check_world() leaves in its world.
STABLE_BLOCKS = (
    ("8 350 8", "minecraft:stone"),
    ("10 300 10", "dynamicterrain:layered_dirt[layers=3,anchor=floor]"),
    ("10 303 10", "dynamicterrain:layered_dirt[layers=1,anchor=ceiling]"),
    ("12 300 12", "create:creative_motor[facing=east]"),
    ("13 300 12", "create:shaft[axis=x]"),
)


def new_block_position(index):
    """A free place of its own for each new mod's block, so a restart can check them all."""
    return f"{20 + 2 * index} 300 24"


# A kind of block in fewer 16-block sections than this may simply have changed.
COMMON = 10


def modded(world):
    """For every finished chunk, in how many sections each kind of modded block is."""
    found = {}
    for chunk in chunks(world):
        if chunk.get("Status") == "minecraft:full":
            found[chunk["xPos"], chunk["zPos"]] = collections.Counter(
                item["Name"] for section in chunk.get("sections", [])
                for item in {entry["Name"]: entry for entry in
                             section.get("block_states", {}).get("palette", [])}.values()
                if not item["Name"].startswith("minecraft:"))
    return found


def total(found, places):
    """The sum over these chunks only, so new land can't hide a loss in the old."""
    result = collections.Counter()
    for place in places:
        result.update(found.get(place, {}))
    return result


def lost_blocks(before, after):
    return sorted(name for name, count in before.items() if count >= COMMON and not after.get(name))


def require_blocks(server, blocks, when):
    for position, block in blocks:
        require(server.block(position, block), f"{when}, {block} is not at {position}")


def generate(server, corners, area):
    server.run(f"forceload add {area}", r"chunks? in minecraft:overworld|Marked", 300)
    for corner in corners:
        deadline = time.monotonic() + 300
        while not server.run(f"execute if loaded {corner}", r"Test (passed|failed)").group(1) == "passed":
            require(time.monotonic() < deadline, f"new land at {corner} never generated")
            time.sleep(2)


def prove(roster, stable, work, bootstrap, installer):
    root, logs = work / "server", work / "logs"
    require(not work.exists(), f"{work} already exists; this only runs in a new folder")
    require((stable / "world" / "level.dat").is_file(), f"{stable} holds no finished world")
    require((stable / "world" / "datapacks" / PRESET).is_file(), "the stable world has no terrain preset")
    logs.mkdir(parents=True)
    old = modded(stable / "world")
    before = total(old, old)
    require(len(old) >= 100 and before, "the stable world holds too little to compare")

    install(root, bootstrap, installer, "server")
    check_install(roster, root, "server")
    install_neoforge(root, roster["pack"]["versions"]["neoforge"])
    shutil.copytree(stable / "world", root / "world")
    added = {space: names for space, names in blockstates(root).items() if space not in blockstates(stable)}
    placed = []  # one (position, block) for every new mod

    def upgraded(server):
        require_blocks(server, STABLE_BLOCKS, "after the upgrade")
        print("OK    the stable world's test blocks are still there", flush=True)
        for index, (space, names) in enumerate(sorted(added.items())):
            position = new_block_position(index)
            for name in sorted(names)[:12]:
                server.run(f"setblock {position} minecraft:air", r"Changed the block|Could not set")
                answer = server.run(f"setblock {position} {space}:{name}",
                                    CHANGED + r"|Could not set|Unknown block|<--\[HERE\]").group(0)
                if answer == CHANGED:
                    placed.append((position, f"{space}:{name}"))
                    print(f"OK    new since stable: {space}:{name} can be placed", flush=True)
                    break
            else:
                raise SuiteError(f"no block of {space} could be placed in the stable world")
        require_blocks(server, placed, "after placing the new mods' blocks")
        # Right beside the stable world's 10 by 10 chunks.
        generate(server, ("160 100 0", "239 100 159"), "160 0 239 159")
        server.run("save-all flush", r"Saved the game", 180)

    log = boot(root, "upgrade", logs, upgraded)
    summarize_problems(log)
    loaded, expected = loaded_mods(logs, "upgrade"), expected_mods(roster)
    require(loaded == expected, f"loaded mods differ from the roster: {sorted(loaded ^ expected)}")
    print(f"OK    the stable world opened with exactly the {len(expected)} expected mod ids", flush=True)

    now = modded(root / "world")
    require(old.keys() <= now.keys(), f"{len(old.keys() - now.keys())} finished chunks of the old land are gone")
    after = total(now, old)
    print(f"      finished chunks: {len(old)} before, {len(now)} after; modded blocks in the old land (sections) "
          f"before: {json.dumps(before, sort_keys=True)}", flush=True)
    print(f"      after: {json.dumps(after, sort_keys=True)}", flush=True)
    lost = lost_blocks(before, after)
    require(not lost, f"the upgrade lost every one of: {lost}")
    require(len(now) >= len(old) + 50, "the upgraded world generated no new land")
    print("OK    no common modded block is gone from the old land, and new land generated next to the old", flush=True)

    boot(root, "upgrade-restart", logs,
         lambda server: require_blocks(server, [*STABLE_BLOCKS, *placed], "after the restart"))
    require(OVERLAY_LINE in (root / "config" / OVERLAY).read_text(encoding="utf-8"),
            "the Nether floor setting did not survive")
    print("OK    a restart kept the upgraded world", flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("stable", "work", "bootstrap", "installer"):
        parser.add_argument(f"--{name}", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        prove(sickos_pack.load_roster(), args.stable.resolve(), args.work.resolve(),
              args.bootstrap.resolve(), args.installer.resolve())
    except (SuiteError, OSError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("OK: a world from the stable pack works with this one")
    return 0


if __name__ == "__main__":
    sys.exit(main())
