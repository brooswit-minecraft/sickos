#!/usr/bin/env python3
"""Install the Sickos pack on a throwaway server and prove a fresh world works.

Everything happens in a new, empty folder: the official packwiz installer puts
the pack's server side there, the official NeoForge installer adds the pinned
server, and it listens on 127.0.0.1 only. Nothing here knows, reads or reaches
a hosted server.

 1. The mods folder holds exactly the roster's server files, by hash; no
    client-only mod is among them.
 2. FreeTerraForged's own default preset is written to a datapack, with a
    test-only helper mod that is then removed (see tests/fixtures).
 3. A fresh world with that datapack starts, with exactly the expected mods.
 4. In that world: FreeTerraForged's terrain, generated layers, the Nether
    floor under the Overworld, and blocks, commands and machines of the mods.
 5. A restart keeps the world and the pack's settings.

Usage: prove_sickos_world.py --work DIR --bootstrap JAR --installer JAR
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import queue
import re
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
import zipfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sickos_pack  # noqa: E402
from active_suite import NEOFORGE_MAVEN, SuiteError, fetch, pinned_hash, require  # noqa: E402

FIXTURE = sickos_pack.ROOT / "tests" / "fixtures" / "preset-writer"
READY = re.compile(r'Done \(.*For help, type "help"')
FORMATTING = re.compile("\u00a7.")
PRESET = "freeterraforged-preset.zip"
OVERLAY = "netherdepths-overlay-server.toml"
OVERLAY_LINE = 'netherFloorOverlayDimensions = ["minecraft:overworld"]'
PORT = 25599
CHANGED = r"Changed the block at"


# ------------------------------------------------------------------- install

def install(root, bootstrap, installer, side):
    """Install the committed pack with the real packwiz installer."""
    root.mkdir(parents=True)
    shutil.copy(bootstrap, root / "packwiz-installer-bootstrap.jar")
    shutil.copy(installer, root / "packwiz-installer.jar")
    result = subprocess.run(
        ["java", "-jar", "packwiz-installer-bootstrap.jar", "--bootstrap-no-update",
         "-g", "-s", side, str(sickos_pack.ROOT / "pack.toml")],
        cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, timeout=300)
    require(result.returncode == 0, f"packwiz installer failed:\n{result.stdout}")


def check_install(roster, root, side):
    expected = {entry["filename"]: pinned_hash(entry) for entry in sickos_pack.entries(roster, side)}
    # Prism keeps its own notes in mods/.index; the game loads files only.
    actual = {path.name for path in (root / "mods").iterdir() if path.is_file()}
    require(actual == set(expected), f"{side}: mods folder differs: {sorted(actual ^ set(expected))}")
    for name, (hash_format, digest) in expected.items():
        found = hashlib.new(hash_format, (root / "mods" / name).read_bytes()).hexdigest()
        require(found == digest, f"{side}: {name} is not the pinned file")
    settings = {path.relative_to(root).as_posix() for path in (root / "config").rglob("*") if path.is_file()}
    require(settings == set(sickos_pack.CONFIG_FILES), f"{side}: settings are {sorted(settings)}")
    for name in ("saves", "world", "servers.dat"):
        require(not (root / name).exists(), f"{side}: the pack brought its own {name}")
    print(f"OK    {side}: packwiz installed exactly {len(expected)} mods and the pack's settings", flush=True)


def install_neoforge(root, neoforge):
    name = f"neoforge-{neoforge}-installer.jar"
    (root / name).write_bytes(fetch(f"{NEOFORGE_MAVEN}/{neoforge}/{name}"))
    result = subprocess.run(["java", "-jar", name, "--installServer", "."], cwd=root,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=400)
    require(result.returncode == 0, f"NeoForge installer failed:\n{result.stdout[-3000:]}")
    # A throwaway server that only this machine can reach.
    (root / "eula.txt").write_text("eula=true\n")
    (root / "user_jvm_args.txt").write_text("-Xmx6G\n")
    (root / "server.properties").write_text(
        f"server-ip=127.0.0.1\nserver-port={PORT}\nonline-mode=false\nlevel-seed=sickos\n"
        "view-distance=6\nsimulation-distance=4\nspawn-protection=0\nmax-tick-time=-1\n"
        "gamemode=creative\ndifficulty=peaceful\n")


# -------------------------------------------------------------------- server

class Server:
    def __init__(self, root):
        self.process = subprocess.Popen(
            ["bash", "run.sh", "nogui"], cwd=root, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
            start_new_session=True)
        self.lines = queue.Queue()
        self.log = []
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.process.stdout:
            clean = FORMATTING.sub("", line)
            self.log.append(clean)
            self.lines.put(clean)
        self.lines.put(None)

    def __enter__(self):
        return self

    def __exit__(self, kind, error, trace):
        if self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGTERM)
            try:
                self.process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                os.killpg(self.process.pid, signal.SIGKILL)
                self.process.wait()

    def expect(self, pattern, timeout, what):
        deadline = time.monotonic() + timeout
        while True:
            try:
                line = self.lines.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                raise SuiteError(f"timed out waiting for {what}") from None
            require(line is not None, f"the server exited while waiting for {what}")
            match = re.search(pattern, line)
            if match:
                return match

    def run(self, command, pattern, timeout=60):
        self.process.stdin.write(command + "\n")
        self.process.stdin.flush()
        return self.expect(pattern, timeout, f"the answer to: {command}")

    def block(self, position, block):
        return self.run(f"execute if block {position} {block}", r"Test (passed|failed)").group(1) == "passed"

    def shutdown(self):
        self.process.stdin.write("stop\n")
        self.process.stdin.flush()
        require(self.process.wait(timeout=120) == 0, "the server did not shut down cleanly")


def boot(root, name, logs, steps):
    """Start the server, run the steps, stop it cleanly and keep its log."""
    started = time.monotonic()
    with Server(root) as server:
        try:
            server.expect(READY.pattern, 420, f"{name} to be ready")
            print(f"OK    {name}: ready after {time.monotonic() - started:.0f}s", flush=True)
            steps(server)
            server.shutdown()
        finally:
            (logs / f"{name}.log").write_text("".join(server.log), encoding="utf-8")
            debug = root / "logs" / "debug.log"
            if debug.is_file():
                shutil.copy(debug, logs / f"{name}-debug.log")
    return server.log


# --------------------------------------------------------- the terrain preset

def build_preset_writer(root):
    """Compile the test-only helper against the installed server."""
    build = root / "helper"
    (build / "classes").mkdir(parents=True)
    # NeoForge's patched classes come before the plain Minecraft ones.
    libraries = sorted((root / "libraries").rglob("*.jar"),
                       key=lambda path: (not path.name.startswith("neoforge-"), "slim" in path.name, str(path)))
    classpath = os.pathsep.join(str(path) for path in
                                [*libraries, *sorted((root / "mods").glob("freeterraforged-*.jar"))])
    source = next((FIXTURE / "src/sickostest").glob("*.java"))
    result = subprocess.run(["javac", "-proc:none", "-nowarn", "--release", "21", "-cp", classpath,
                             "-d", str(build / "classes"), str(source)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120)
    require(result.returncode == 0, f"the test-only preset writer did not compile:\n{result.stdout}")
    jar = root / "mods" / "sickos-test-preset-writer.jar"
    with zipfile.ZipFile(jar, "w") as archive:
        for folder in (build / "classes", FIXTURE / "resources"):
            for path in sorted(folder.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(folder).as_posix())
    return jar


def write_preset(root, logs):
    helper = build_preset_writer(root)
    boot(root, "preset-writer", logs, lambda server: None if any(
        "SICKOS PRESET WRITTEN" in line for line in server.log) else
        server.expect(r"SICKOS PRESET WRITTEN", 60, "the FreeTerraForged preset"))
    helper.unlink()
    output = root / "preset-work" / "output"
    require((output / "pack.mcmeta").is_file(), "FreeTerraForged wrote no datapack")
    shutil.rmtree(root / "world")  # the helper's own empty world
    target = root / "world" / "datapacks" / PRESET
    target.parent.mkdir(parents=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(output.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(output).as_posix())
    print(f"OK    FreeTerraForged's default preset: {len(list(output.rglob('*.json')))} files", flush=True)


# --------------------------------------------------------------- world files

def read_nbt(data):
    position = 0

    def take(layout):
        nonlocal position
        value = struct.unpack_from(">" + layout, data, position)
        position += struct.calcsize(">" + layout)
        return value[0]

    def text():
        nonlocal position
        length = take("H")
        position += length
        return data[position - length:position].decode("utf-8", "replace")

    def value(kind):
        nonlocal position
        if kind in (1, 2, 3, 4, 5, 6):
            return take({1: "b", 2: "h", 3: "i", 4: "q", 5: "f", 6: "d"}[kind])
        if kind == 8:
            return text()
        if kind in (7, 11, 12):
            length = take("i")  # moves position, so read it first
            position += length * {7: 1, 11: 4, 12: 8}[kind]
            return None  # nothing here needs the arrays
        if kind == 9:
            inner, count = take("b"), take("i")
            return [value(inner) for _ in range(count)]
        found = {}
        while (inner := take("b")) != 0:
            name = text()
            found[name] = value(inner)
        return found

    take("b")
    text()
    return value(10)


def chunks(world):
    for region in sorted((world / "region").glob("r.*.mca")):
        data = region.read_bytes()
        for slot in range(min(1024, len(data) // 4)):
            offset = int.from_bytes(data[slot * 4:slot * 4 + 3], "big") * 4096
            if offset:
                length = int.from_bytes(data[offset:offset + 4], "big")
                require(data[offset + 4] == 2, "unexpected chunk compression")
                yield read_nbt(zlib.decompress(data[offset + 5:offset + 4 + length]))


def survey(world):
    """Which blocks and biomes each 16-block section holds, by its Y."""
    blocks, biomes, full = collections.defaultdict(collections.Counter), collections.defaultdict(
        collections.Counter), 0
    for chunk in chunks(world):
        if chunk.get("Status") != "minecraft:full":
            continue
        full += 1
        for section in chunk.get("sections", []):
            for item in section.get("block_states", {}).get("palette", []):
                blocks[section["Y"]][item["Name"]] += 1
            for name in section.get("biomes", {}).get("palette", []):
                biomes[section["Y"]][name] += 1
    return full, blocks, biomes


# -------------------------------------------------------------------- checks

def expected_mods(roster, side="server"):
    ids = {"minecraft", "neoforge"}
    for entry in sickos_pack.entries(roster, side):
        ids |= set(entry["mods"]) | set(entry["bundled"])
    return ids


def blockstates(root):
    """Some real blocks of every mod in the folder that has any."""
    found = {}
    for jar in sorted((root / "mods").glob("*.jar")):
        with zipfile.ZipFile(jar) as archive:
            for name in archive.namelist():
                match = re.fullmatch(r"assets/([a-z0-9_.-]+)/blockstates/([a-z0-9_]+)\.json", name)
                if match and match.group(1) != "minecraft":
                    found.setdefault(match.group(1), []).append(match.group(2))
    return found


def check_world(roster, root, server):
    answer = server.run("datapack list enabled", r"There (?:are|is) \d+ data pack.*enabled: (.*)").group(1)
    require(f"file/{PRESET}" in answer, f"the FreeTerraForged preset is not on: {answer}")
    server.run("forceload add 0 0 159 159", r"chunks? in minecraft:overworld|Marked", 300)
    # Forced chunks load over the next ticks; the far corner is the last one.
    for corner in ("0 100 0", "159 100 0", "0 100 159", "159 100 159", "80 100 80"):
        deadline = time.monotonic() + 300
        while not server.run(f"execute if loaded {corner}", r"Test (passed|failed)").group(1) == "passed":
            require(time.monotonic() < deadline, f"the fresh world never generated {corner}")
            time.sleep(2)

    # Vanilla's Overworld ends at 319. FreeTerraForged's default preset ends at 383.
    server.run("setblock 8 350 8 minecraft:stone", CHANGED)
    require(server.block("8 350 8", "minecraft:stone"), "no block above the vanilla height")
    print("OK    FreeTerraForged: the fresh Overworld has its preset's height", flush=True)

    # Loose layers fall without a block to rest on or hang from.
    server.run("setblock 10 299 10 minecraft:stone", CHANGED)
    server.run("setblock 10 304 10 minecraft:stone", CHANGED)
    for layers in (1, 3):
        server.run(f"setblock 10 300 10 dynamicterrain:layered_dirt[layers={layers},anchor=floor]", CHANGED)
        require(server.block("10 300 10", f"dynamicterrain:layered_dirt[layers={layers},anchor=floor]"),
                f"no {layers}-layer dirt")
    server.run("setblock 10 303 10 dynamicterrain:layered_dirt[layers=1,anchor=ceiling]", CHANGED)
    print("OK    Layered Blocks: floor and ceiling layers", flush=True)

    for name in ("fortress", "spire"):
        structure = f"netherdepths:nether_floor_overlay_{name}"
        where = server.run(f"execute positioned 0 100 0 run locate structure {structure}",
                           rf"The nearest {structure} is at (\[[^]]*\])|Could not find a structure|There is no structure",
                           180).group(1)
        require(where, f"/locate found no {structure}")
        print(f"OK    Nether Depths: /locate finds an Overworld {name} at {where}", flush=True)

    server.run("dynamicatmosphere status", r"playerWindUpdates=")
    server.run("dynamicatmosphere smoke status", r"[Ss]moke")
    print("OK    Dynamic Atmosphere: running and answering", flush=True)

    server.run("setblock 12 300 12 create:creative_motor[facing=east]", CHANGED)
    server.run("setblock 13 300 12 create:shaft[axis=x]", CHANGED)
    deadline = time.monotonic() + 30
    speed = 0.0
    while speed == 0.0 and time.monotonic() < deadline:
        time.sleep(1)
        speed = float(server.run("data get block 13 300 12 Speed",
                                 r"has the following block data: (-?[\d.]+)f|Found no elements").group(1) or 0)
    require(speed != 0, "Create's motor does not turn a shaft")
    print(f"OK    Create: a motor turns a shaft at {speed:g} RPM", flush=True)

    placed = {}
    for namespace, names in blockstates(root).items():
        for name in sorted(names)[:12]:
            server.run("setblock 20 300 20 minecraft:air", r"Changed the block|Could not set")
            answer = server.run(f"setblock 20 300 20 {namespace}:{name}",
                                CHANGED + r"|Could not set|Unknown block|<--\[HERE\]").group(0)
            if CHANGED.split()[0] in answer:
                placed[namespace] = name
                break
        require(namespace in placed, f"no block of {namespace} could be placed")
    server.run("setblock 20 300 20 minecraft:air", r"Changed the block|Could not set")
    print(f"OK    one block of each mod placed: {placed}", flush=True)
    server.run("save-all flush", r"Saved the game", 180)


def check_files(root):
    full, blocks, biomes = survey(root / "world")
    require(full >= 100, f"only {full} finished chunks")
    layers = collections.Counter()
    for counter in blocks.values():
        layers.update({name: count for name, count in counter.items() if name.startswith("dynamicterrain:")})
    print(f"      {full} chunks; layered blocks in them (sections): {dict(layers.most_common(8))}", flush=True)
    require(sum(layers.values()) > full / 4, "Layered Block Generation left no layers in the fresh terrain")
    print("OK    Layered Block Generation: layers in the fresh terrain", flush=True)

    # The overlay's band is the bottom 64 blocks: sections -4 to -1.
    band = collections.Counter()
    for y in range(-4, 0):
        band.update(blocks[y])
    above = collections.Counter()
    for y in range(4, 24):
        above.update(blocks[y])
    nether = {name: band[name] for name in ("minecraft:netherrack", "minecraft:basalt", "minecraft:blackstone",
                                            "minecraft:soul_sand", "minecraft:crimson_nylium",
                                            "minecraft:warped_nylium") if band[name]}
    low_biomes = {name for y in range(-4, -1) for name in biomes[y]}
    print(f"      Nether blocks below Y=0 (sections): {nether}; biomes there: {sorted(low_biomes)}", flush=True)
    require(sum(nether.values()) > full, "no Nether floor under the Overworld")
    require(not above["minecraft:netherrack"] or above["minecraft:netherrack"] < full / 10,
            "Nether blocks reach the surface")
    print("OK    Nether Depths: a Nether floor under FreeTerraForged's terrain", flush=True)


def loaded_mods(logs, name):
    """NeoForge writes every mod it loads to its debug log."""
    text = (logs / f"{name}-debug.log").read_text(encoding="utf-8", errors="replace")
    found = set()
    for match in re.finditer(r"Found valid mod file .*? with \{([^}]*)\} mods", text):
        found |= {item.split(":")[0].strip() for item in match.group(1).split(",") if item.strip()}
    return found


def summarize_problems(log):
    problems = collections.Counter(
        re.sub(r"^\[[^\]]*\] ", "", line).strip()[:220] for line in log if "/ERROR]" in line or "/FATAL]" in line)
    print(f"      {sum(problems.values())} error lines in the log, {len(problems)} different:", flush=True)
    for line, count in problems.most_common(40):
        print(f"      {count:4} {line}", flush=True)


def prove(roster, work, bootstrap, installer):
    root, logs = work / "server", work / "logs"
    require(not work.exists(), f"{work} already exists; this only runs in a new folder")
    logs.mkdir(parents=True)
    install(root, bootstrap, installer, "server")
    check_install(roster, root, "server")
    install_neoforge(root, roster["pack"]["versions"]["neoforge"])
    write_preset(root, logs)

    log = boot(root, "fresh-world", logs, lambda server: check_world(roster, root, server))
    summarize_problems(log)
    loaded, expected = loaded_mods(logs, "fresh-world"), expected_mods(roster)
    print(f"      loaded mods: {json.dumps(sorted(loaded))}", flush=True)
    require(loaded == expected, f"loaded mods differ from the roster: {sorted(loaded ^ expected)}")
    print(f"OK    the server loaded exactly the {len(expected)} expected mod ids", flush=True)
    check_files(root)

    def after_restart(server):
        require(server.block("8 350 8", "minecraft:stone"), "the world lost a block over the restart")
        require(server.block("10 300 10", "dynamicterrain:layered_dirt[layers=3,anchor=floor]"),
                "the world lost a layered block over the restart")

    boot(root, "restart", logs, after_restart)
    require(OVERLAY_LINE in (root / "config" / OVERLAY).read_text(encoding="utf-8"),
            "the Nether floor setting did not survive")
    print("OK    a restart kept the world and the pack's settings", flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--bootstrap", required=True, type=Path)
    parser.add_argument("--installer", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        prove(sickos_pack.load_roster(), args.work.resolve(), args.bootstrap.resolve(), args.installer.resolve())
    except (SuiteError, OSError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("OK: a fresh Sickos world works")
    return 0


if __name__ == "__main__":
    sys.exit(main())
