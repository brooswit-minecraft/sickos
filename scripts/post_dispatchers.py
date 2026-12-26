#!/usr/bin/env python3
"""THROWAWAY (never merge): does the dispatcher of a new trading post keep its job, on the pack's own land?

At each founding place the board and its villager are put exactly as SettlementFounder puts them: the board on the ground's top or on
the layer there, a new villager with the dispatcher profession on the board. Then the villagers are only read: where, which profession,
what they remember of their workplace. Once more after a restart. Then the same again with villagers that own one point of experience.
"""
import argparse, os, re, shutil, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from active_suite import require
from check_contracts import CANDIDATE, say, tell, test
from prove_sickos_world import CHANGED, boot

SPOTS = [(-1352, 728), (-1240, 1224), (-1016, 24), (-984, 904), (-744, 1768), (-456, 88), (-456, 1352), (408, 376), (280, 664), (232, 1208), (648, 744)]
TOP = {}


def look(server, words, seconds, tag):
    """Every villager of the posts, every ten seconds; only what changed is printed."""
    seen, begun = {}, time.monotonic()
    while time.monotonic() - begun < seconds:
        for n, (x, z) in enumerate(SPOTS):
            who = f"@e[type=villager,tag={tag}{n},limit=1]"
            def ask(path):
                m = server.run(f"data get entity {who} {path}", r"has the following entity data: (.*)|(No entity was found|Found no elements matching.*)"); return m.group(1) or m.group(2)
            job, at, brain = ask("VillagerData.profession"), ask("Pos"), ask("Brain.memories")
            spot = [round(float(v.strip("d ")), 1) for v in at.strip("[]").split(",")] if at.startswith("[") else at
            site = {k: re.sub(r"\s+", " ", v)[:150] for k, v in re.findall(r'"minecraft:((?:potential_)?job_site)": \{value: (\{[^}]*\})', brain)}
            now = (job, tuple(site))
            if now != seen.get(n):
                seen[n] = now; say(f"{words}, {time.monotonic() - begun:.0f}s, post {n} at {x} {TOP[n]} {z}: profession {job}, stands at {spot}, remembers {site or brain[:200]}")
        time.sleep(max(0, 10 - (time.monotonic() - begun) % 10))
    kept = [n for n, (job, _) in seen.items() if "dispatcher" in job]
    say(f"{words}, after {seconds}s: {len(kept)} of {len(SPOTS)} are dispatchers; not: {[(n, seen[n][0]) for n in seen if n not in kept]}")
    for n, (x, z) in enumerate(SPOTS):
        near = server.run(f'execute positioned {x} {TOP[n]} {z} if entity @e[type=villager,distance=..12,nbt={{VillagerData:{{profession:"dynamicvehicles:dispatcher"}}}}]', r"Test (?:passed, count: (\d+)|failed)").group(1) or 0
        say(f"{words}, post {n}: {near} dispatchers within 12 blocks; board there: {server.block(f'{x} {TOP[n]} {z}', 'dynamicvehicles:dispatch_board')}")


def villagers(server, tag, more=""):
    for n, (x, z) in enumerate(SPOTS):
        server.run(f'summon villager {x + .5} {TOP[n] + 1} {z + .5} {{Tags:["{tag}{n}"],VillagerData:{{profession:"dynamicvehicles:dispatcher",level:1,type:"minecraft:plains"}}{more}}}', r"Summoned")


def main():
    parser = argparse.ArgumentParser(); parser.add_argument("--server", required=True, type=Path); parser.add_argument("--work", required=True, type=Path)
    a = parser.parse_args(); root, logs = a.server.resolve(), a.work.resolve() / "logs"; logs.mkdir(parents=True)
    pinned, = (root / "mods").glob("dynamiccontracts-*.jar"); pinned.unlink(); shutil.copy(CANDIDATE, root / "mods/dynamiccontracts-candidate.jar")
    say(f"Dynamic Contracts: {os.environ['CONTRACTS_COMMIT']}")
    settings = root / "server.properties"; settings.write_text(re.sub(r"(?m)^difficulty=.*$", "difficulty=easy", settings.read_text()))

    def first(server):
        for x, z in SPOTS: server.run(f"forceload add {x - 24} {z - 24} {x + 24} {z + 24}", r"Marked ", 120)
        end = time.monotonic() + 420
        for x, z in SPOTS:
            while not test(server, f"if loaded {x} 0 {z}"): require(time.monotonic() < end, "no land"); time.sleep(1)
        def top(x, z): return next(y for y in range(319, -64, -1) if not server.block(f"{x} {y} {z}", "minecraft:air")) + 1
        def solid(x, y, z): return not any(server.block(f"{x} {y} {z}", b) for b in ("#minecraft:replaceable", "#minecraft:flowers"))
        time.sleep(75)                                             # the pack smooths its land a while after making it
        for n, (x, z) in enumerate(SPOTS):
            y = top(x, z)
            if not solid(x, y - 1, z) and not server.block(f"{x} {y - 1} {z}", "minecraft:water"): y -= 1
            TOP[n] = y; server.run(f"setblock {x} {y} {z} dynamicvehicles:dispatch_board", CHANGED)
        server.run("time set 8600", r"Set the time"); tell(server, "weather clear")   # as late in the day as the walked founding
        villagers(server, "plain"); look(server, "as the mod founds it", 90, "plain")
    boot(root, "posts-a", logs, first)

    def second(server):
        look(server, "after the restart", 90, "plain")
        for n in range(len(SPOTS)): tell(server, f"kill @e[type=villager,tag=plain{n}]")
        time.sleep(3)
        for n, (x, z) in enumerate(SPOTS): server.run(f"setblock {x} {TOP[n]} {z} air", CHANGED); server.run(f"setblock {x} {TOP[n]} {z} dynamicvehicles:dispatch_board", CHANGED)
        server.run("time set 8600", r"Set the time"); villagers(server, "known", ",Xp:1"); look(server, "with one point of experience", 90, "known")
    boot(root, "posts-b", logs, second)
    say("posts: all read")


if __name__ == "__main__":
    main()
