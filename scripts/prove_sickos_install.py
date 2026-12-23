#!/usr/bin/env python3
"""Install the Sickos client the two ways a player does, with the real tools.

    packwiz   the official packwiz installer: a fresh install, then the same
              install over a player's own world, options and screenshots
    prism     import the .mrpack into the real Prism Launcher on a virtual
              screen (needs DISPLAY and xdotool)

Both must end with exactly the roster's client files, by hash, and no world.
Nothing here signs in or starts Minecraft.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sickos_pack  # noqa: E402
from active_suite import SuiteError, require  # noqa: E402
from prove_active_suite_install import (  # noqa: E402
    PLAYER_FILES, PRISM_SETTINGS, Screen, hashes, loader_versions, prism_import, run_installer)
from prove_sickos_world import check_install, install  # noqa: E402

# A mod or setting of the player's own is active-suite's test; the root pack is
# for a new, empty instance.
KEPT = {name: data for name, data in PLAYER_FILES.items() if not name.startswith(("mods/", "config/"))}


def prove_packwiz(roster, bootstrap, installer):
    with tempfile.TemporaryDirectory(prefix="sickos-packwiz-") as temporary:
        game = Path(temporary) / "minecraft"
        install(game, bootstrap, installer, "client")
        check_install(roster, game, "client")
        for name, data in KEPT.items():
            (game / name).parent.mkdir(parents=True, exist_ok=True)
            (game / name).write_bytes(data)
        before = hashes(game)
        run_installer(game, sickos_pack.ROOT / "pack.toml")
        require(hashes(game) == before, "installing again changed something")
        print("OK    client: installing again changed nothing, the player's world included")


def prove_prism(roster, prism, mrpack, pictures):
    # Prism refuses to feel at home under /tmp and shows an extra warning.
    with tempfile.TemporaryDirectory(prefix="sickos-prism-", dir=Path.home()) as temporary:
        data = Path(temporary)
        (data / "prismlauncher.cfg").write_text(
            PRISM_SETTINGS.format(java=shutil.which("java")), encoding="utf-8")
        (data / "prismlauncher_update.cfg").write_text(
            time.strftime("[General]\nlast_check=%Y-%m-%dT%H:%M:%S\n"), encoding="utf-8")
        instance = data / "instances" / mrpack.stem
        prism_import(Screen(pictures), prism, data, mrpack, instance, updating=False)
        check_install(roster, instance / "minecraft", "client")
        versions, pack = loader_versions(instance), roster["pack"]["versions"]
        require(versions.get("net.minecraft") == pack["minecraft"]
                and versions.get("net.neoforged") == pack["neoforge"], f"the Prism instance uses {versions}")
        print(f"OK    Prism made one new instance on Minecraft {pack['minecraft']}, NeoForge {pack['neoforge']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    packwiz = commands.add_parser("packwiz")
    packwiz.add_argument("--bootstrap", required=True, type=Path)
    packwiz.add_argument("--installer", required=True, type=Path)
    prism = commands.add_parser("prism")
    prism.add_argument("--prism", required=True, type=Path, help="unpacked Prism Launcher folder")
    prism.add_argument("--mrpack", required=True, type=Path)
    prism.add_argument("--pictures", type=Path)
    args = parser.parse_args(argv)
    try:
        roster = sickos_pack.load_roster()
        if args.command == "packwiz":
            prove_packwiz(roster, args.bootstrap.resolve(), args.installer.resolve())
        else:
            require(os.environ.get("DISPLAY"), "prism needs a screen; run it under xvfb-run")
            prove_prism(roster, args.prism.resolve(), args.mrpack.resolve(), args.pictures)
    except (SuiteError, OSError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(f"OK: {args.command}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
