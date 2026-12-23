#!/usr/bin/env python3
"""Install the Active Mod Suite with the real tools and prove saves survive.

    packwiz   run the official packwiz installer in a Prism-style instance:
              fresh install, repeat install, repair, then an update that
              renames one mod and adds another
    prism     import both .mrpack files into the real Prism Launcher on a
              virtual screen, then import stable again over the same instance

Both put a made-up world, options, a config file, a screenshot and a mod of the
player's own in the instance first, and require every byte of them back after
each step. Nothing here signs in, starts Minecraft or accepts its EULA.

`prism` needs DISPLAY (for example under xvfb-run) and xdotool.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import active_suite  # noqa: E402
from active_suite import SuiteError, require  # noqa: E402

PLAYER_FILES = {
    "saves/My World/level.dat": b"\x0a\x00\x00 not a real world \x00",
    "saves/My World/region/r.0.0.mca": bytes(range(256)) * 64,
    "saves/My World/playerdata/player.dat": b"player",
    "options.txt": b"renderDistance:12\n",
    "config/my-settings.toml": b"mine = true\n",
    "screenshots/2026-12-23.png": b"\x89PNG not a real picture",
    "mods/my-own-mod.jar": b"a mod the player added",
}


def hashes(directory):
    return {path.relative_to(directory).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(directory.rglob("*")) if path.is_file()}


def add_player_files(game):
    for name, data in PLAYER_FILES.items():
        path = game / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def check_player_files(game, step):
    for name, data in PLAYER_FILES.items():
        path = game / name
        require(path.is_file() and path.read_bytes() == data, f"{step}: {name} was changed or lost")
    worlds = {name for name in hashes(game) if name.startswith("saves/")}
    require(worlds == {name for name in PLAYER_FILES if name.startswith("saves/")},
            f"{step}: something was added to saves")


def check_mods(suite, channel, game, step, own_mod=True, renamed=None, left_out=()):
    expected = {}
    for entry in active_suite.entries_for(suite, channel):
        if entry["id"] in left_out:
            continue
        name = (renamed or {}).get(entry["id"], entry["filename"])
        expected[name] = active_suite.pinned_hash(entry)
    actual = {path.name for path in (game / "mods").iterdir() if path.is_file()}
    want = set(expected) | ({"my-own-mod.jar"} if own_mod else set())
    require(actual == want, f"{step}: mods folder differs: {sorted(actual ^ want)}")
    for name, (hash_format, digest) in expected.items():
        found = hashlib.new(hash_format, (game / "mods" / name).read_bytes()).hexdigest()
        require(found == digest, f"{step}: {name} is not the pinned file")


def loader_versions(instance):
    components = json.loads((instance / "mmc-pack.json").read_text(encoding="utf-8"))["components"]
    return {item["uid"]: item.get("version") for item in components}


def check_loader(suite, channel, instance, step):
    versions = loader_versions(instance)
    require(versions.get("net.minecraft") == suite["minecraft"]
            and versions.get("net.neoforged") == suite["channels"][channel]["neoforge"],
            f"{step}: instance uses {versions}")


# ------------------------------------------------------------------- packwiz

def run_installer(game, pack):
    result = subprocess.run(
        ["java", "-jar", "packwiz-installer-bootstrap.jar", "--bootstrap-no-update",
         "-g", "-s", "client", str(pack)],
        cwd=game, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, timeout=300)
    require(result.returncode == 0, f"packwiz installer failed for {pack}:\n{result.stdout}")
    return result.stdout


def older_pack(suite, channel, directory, packwiz):
    """This channel as it might have looked earlier: one mod missing, and one
    under an older file name."""
    active_suite.write_pack(suite, channel, directory, packwiz)
    (directory / "mods/nether-depths.pw.toml").unlink()
    pin = directory / "mods/layered-blocks.pw.toml"
    entry = next(item for item in suite["github"] if item["id"] == "layered-blocks")
    pin.write_text(pin.read_text(encoding="utf-8").replace(
        f'filename = "{entry["filename"]}"', 'filename = "layeredslopes-older.jar"'), encoding="utf-8")
    subprocess.run([str(packwiz), "refresh"], cwd=directory, check=True, stdout=subprocess.DEVNULL)


def prove_packwiz(suite, channel, pack, bootstrap, installer, packwiz):
    with tempfile.TemporaryDirectory(prefix="active-suite-packwiz-") as temporary:
        work = Path(temporary)
        for name, start in (("fresh", None), ("update", work / "older")):
            instance = work / name
            game = instance / "minecraft"
            game.mkdir(parents=True)
            # An instance made with an older NeoForge, as Prism writes it.
            (instance / "mmc-pack.json").write_text(json.dumps({"formatVersion": 1, "components": [
                {"uid": "net.minecraft", "version": suite["minecraft"], "important": True},
                {"uid": "net.neoforged", "version": "21.1.200"}]}), encoding="utf-8")
            shutil.copy(bootstrap, game / "packwiz-installer-bootstrap.jar")
            shutil.copy(installer, game / "packwiz-installer.jar")
            add_player_files(game)

            if start:
                older_pack(suite, channel, start, packwiz)
                run_installer(game, start / "pack.toml")
                check_mods(suite, channel, game, "older pack", left_out=("nether-depths",),
                           renamed={"layered-blocks": "layeredslopes-older.jar"})

            run_installer(game, pack)
            check_mods(suite, channel, game, name)
            check_player_files(game, name)
            check_loader(suite, channel, instance, name)
            print(f"OK    {channel}: {name} install")

            before = hashes(game)
            run_installer(game, pack)
            require(hashes(game) == before, f"{name}: repeating the install changed something")
            print(f"OK    {channel}: repeat after {name} changed nothing")

        # A damaged download is put back, and still nothing else moves.
        broken = active_suite.entries_for(suite, channel)[0]["filename"]
        (game / "mods" / broken).unlink()
        run_installer(game, pack)
        require(hashes(game) == before, "repair: did not restore exactly the missing mod")
        print(f"OK    {channel}: a missing mod came back, saves unchanged")


# --------------------------------------------------------------------- prism

PRISM_SETTINGS = """[General]
ConfigVersion=1.3
Language=en_US
ApplicationTheme=system
IconTheme=pe_colored
PastebinType=3
IgnoreJavaWizard=true
JavaPath={java}
AutomaticJavaDownload=false
AutomaticJavaSwitch=false
UserAskedAboutAutomaticJavaDownload=true
"""


class Screen:
    def __init__(self, pictures):
        self.pictures = pictures
        self.count = 0

    def visible(self, title):
        result = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", title],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        return bool(result.stdout.strip())

    def wait(self, title, seconds=60):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self.visible(title):
                time.sleep(1.5)
                return
            time.sleep(0.3)
        self.picture(f"missing-{title}")
        raise SuiteError(f"Prism never showed {title!r}")

    def press(self, *keys):
        for key in keys:
            subprocess.run(["xdotool", "key", key], check=True)
            time.sleep(0.4)

    def picture(self, name):
        if self.pictures:
            self.pictures.mkdir(parents=True, exist_ok=True)
            self.count += 1
            safe = "".join(char if char.isalnum() else "-" for char in name)
            subprocess.run(["import", "-window", "root", str(self.pictures / f"{self.count:02}-{safe}.png")],
                           check=False)


def prism_import(screen, prism, data, mrpack, instance, updating):
    """Drive the same dialogs a player sees. Returns once Prism is done."""
    process = subprocess.Popen([str(prism / "bin/prismlauncher"), "-d", str(data), "--import", str(mrpack)],
                               cwd=prism, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        # With no account Prism offers a Microsoft sign-in first; Finish skips it.
        screen.wait("Prism Launcher Quick Setup")
        screen.press("alt+f")
        screen.wait("New Instance")
        time.sleep(3)
        screen.picture(f"{mrpack.stem} import")
        screen.press("Return")
        if updating:
            screen.wait("Similar modpack was found")
            screen.picture(f"{mrpack.stem} already installed")
            screen.press("Return")  # the default, "Update existing instance"
        screen.wait("Easy There")
        time.sleep(7)  # the "I trust this modpack" box is greyed out at first
        screen.picture(f"{mrpack.stem} trust")
        screen.press("Tab", "space", "Tab", "Return")
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            busy = screen.visible("Please wait") or screen.visible("Easy There")
            if not busy and (instance / "instance.cfg").is_file():
                time.sleep(3)
                screen.picture(f"{mrpack.stem} done")
                return
            time.sleep(0.5)
        screen.picture(f"{mrpack.stem} stuck")
        raise SuiteError(f"Prism did not finish importing {mrpack.name}")
    finally:
        process.terminate()
        try:
            process.wait(20)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def prove_prism(suite, prism, mrpacks, pictures):
    screen = Screen(pictures)
    # Prism refuses to feel at home under /tmp and shows an extra warning.
    with tempfile.TemporaryDirectory(prefix="active-suite-prism-", dir=Path.home()) as temporary:
        data = Path(temporary)
        (data / "prismlauncher.cfg").write_text(
            PRISM_SETTINGS.format(java=shutil.which("java")), encoding="utf-8")
        # Prism has just looked for its own updates, so it doesn't ask now.
        (data / "prismlauncher_update.cfg").write_text(
            time.strftime("[General]\nlast_check=%Y-%m-%dT%H:%M:%S\n"), encoding="utf-8")
        instances = {channel: data / "instances" / mrpacks[channel].stem for channel in mrpacks}

        for channel, mrpack in mrpacks.items():
            prism_import(screen, prism, data, mrpack, instances[channel], updating=False)
            game = instances[channel] / "minecraft"
            check_mods(suite, channel, game, f"Prism {channel}", own_mod=False)
            check_loader(suite, channel, instances[channel], f"Prism {channel}")
            require("saves" not in {path.name for path in game.iterdir()}, "a fresh import made a saves folder")
            print(f"OK    Prism imported {channel} into its own instance")

        game = instances["stable"] / "minecraft"
        add_player_files(game)
        preview = hashes(instances["preview"] / "minecraft")
        prism_import(screen, prism, data, mrpacks["stable"], instances["stable"], updating=True)
        check_mods(suite, "stable", game, "Prism stable again")
        check_player_files(game, "Prism stable again")
        require(hashes(instances["preview"] / "minecraft") == preview, "updating stable changed preview")
        made = {path.name for path in (data / "instances").iterdir() if (path / "instance.cfg").is_file()}
        require(made == {path.name for path in instances.values()}, f"unexpected instances: {made}")
        print("OK    Prism updated stable in place; saves and the preview instance are unchanged")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    packwiz = commands.add_parser("packwiz")
    packwiz.add_argument("--channel", required=True, choices=active_suite.CHANNELS)
    packwiz.add_argument("--pack", required=True, help="address or path of the channel's pack.toml")
    packwiz.add_argument("--bootstrap", required=True, type=Path)
    packwiz.add_argument("--installer", required=True, type=Path)
    packwiz.add_argument("--packwiz", required=True, type=Path)
    prism = commands.add_parser("prism")
    prism.add_argument("--prism", required=True, type=Path, help="unpacked Prism Launcher folder")
    prism.add_argument("--stable", required=True, type=Path)
    prism.add_argument("--preview", required=True, type=Path)
    prism.add_argument("--pictures", type=Path)
    args = parser.parse_args(argv)
    try:
        suite = active_suite.load_manifest()
        if args.command == "packwiz":
            prove_packwiz(suite, args.channel, args.pack, args.bootstrap, args.installer, args.packwiz.resolve())
        else:
            require(os.environ.get("DISPLAY"), "prism needs a screen; run it under xvfb-run")
            prove_prism(suite, args.prism.resolve(),
                        {"stable": args.stable.resolve(), "preview": args.preview.resolve()}, args.pictures)
    except (SuiteError, OSError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(f"OK: {args.command}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
