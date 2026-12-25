#!/usr/bin/env python3
"""THROWAWAY check for beta.19 (never merge): thrown buckets with the whole pack.

  buckets SERVER LOGS   dispensers throw a water and a lava bucket into closed basins, exact levels,
                        and one more is saved in the air by a restart and lands exactly afterwards
"""
import collections, re, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from active_suite import require
from check_beta17 import chunks, unpack
from prove_sickos_world import CHANGED, boot

DROP = "type=dynamicatmosphere:falling_condensation"
# name: (inside from, inside to, dispenser, its facing, redstone)
BASINS = {
    "water": ((20, 304, 21), (29, 306, 21), (19, 306, 21), "east", (18, 306, 21)),
    "lava": ((20, 304, 27), (29, 306, 27), (19, 306, 27), "east", (18, 306, 27)),
    "shaft": ((41, 304, 21), (41, 315, 21), (41, 316, 21), "down", (41, 317, 21)),
}
at = lambda p: "{} {} {}".format(*p)


def there(server, basin):
    """Whether a drop is inside this basin now."""
    a, b, *_ = BASINS[basin]
    d = [q - p for p, q in zip(a, b)]
    return server.run(f"execute if entity @e[{DROP},x={a[0]},y={a[1]},z={a[2]},dx={d[0]},dy={d[1]},dz={d[2]}]",
                      r"Test (passed|failed)").group(1) == "passed"


def levels(world, basin):
    """The liquid in the saved basin: levels by kind, and how each block is written."""
    a, b, *_ = BASINS[basin]
    total, seen = collections.Counter(), collections.Counter()
    for c in chunks(world, a[0], a[2], b[0], b[2]):
        for s in c["sections"]:
            data = s.get("block_states")
            if not data: continue
            pal = data["palette"]; bits = max(4, (len(pal) - 1).bit_length())
            idx = unpack(data["data"], bits, 4096) if "data" in data else [0] * 4096
            for i, v in enumerate(idx):
                p = (c["xPos"] * 16 + (i & 15), s["Y"] * 16 + (i >> 8), c["zPos"] * 16 + (i >> 4 & 15))
                if not all(lo <= q <= hi for lo, q, hi in zip(a, p, b)): continue
                name = pal[v]["Name"].split(":")[1]
                if name not in ("water", "lava"):
                    if name != "air": seen[name] += 1
                    continue
                level = int(pal[v].get("Properties", {}).get("level", 0))
                total[name] += 8 if level in (0, 8) else 8 - level % 8
                seen[f"{name} level={level}"] += 1
    return dict(total), dict(seen)


def saved(server, root, basin):
    server.run("save-all flush", r"Saved the game", 240)
    return levels(root / "world", basin)


def landed(server, root, basin, want):
    end = time.monotonic() + 90
    while there(server, basin):
        require(time.monotonic() < end, f"the drop in the {basin} basin never landed")
        time.sleep(1)
    for wait in (3, 12):  # and nothing changes afterwards
        time.sleep(wait)
        total, seen = saved(server, root, basin)
        print(f"RESULT {basin}: {total} {seen}", flush=True)
        require(total == want, f"{basin}: expected exactly {want}")
    slot = server.run(f"data get block {at(BASINS[basin][2])} Items", r"block data: (.*)").group(1)
    require("minecraft:bucket" in slot and "_bucket" not in slot, f"the dispenser holds {slot}")


def throw(server, basin, bucket):
    _, _, place, facing, power = BASINS[basin]
    server.run(f"setblock {at(place)} minecraft:dispenser[facing={facing}]"
               f'{{Items:[{{Slot:0b,id:"minecraft:{bucket}",count:1}}]}}', CHANGED)
    server.run(f"setblock {at(power)} minecraft:redstone_block", CHANGED)


def counts(server):
    found = server.run("dynamicatmosphere status", r"dropsFormed=\d+.*dropsReturned=\d+").group(0)
    return {k: int(v) for k, v in re.findall(r"(drops\w+)=(\d+)", found)}


def buckets(root, logs):
    logs.mkdir(parents=True, exist_ok=True)

    def first(server):
        server.run("gamerule randomTickSpeed 0", r"is now set to")
        for a, b, *_ in BASINS.values():
            one, two = tuple(q - 1 for q in a), tuple(q + 1 for q in b)
            server.run(f"fill {at(one)} {at(two)} minecraft:obsidian", r"Successfully filled")
            server.run(f"fill {at(a)} {at(b)} minecraft:air", r"Successfully filled")
        before = counts(server)
        for basin in ("water", "lava"): throw(server, basin, f"{basin}_bucket")
        time.sleep(1)
        for basin in ("water", "lava"): landed(server, root, basin, {basin: 8})
        after = counts(server)
        print(f"RESULT drops before {before} after {after}", flush=True)
        require(after["dropsThrown"] - before["dropsThrown"] == 2, "the dispensers did not throw")
        throw(server, "shaft", "water_bucket")
        server.run("tick freeze", r"frozen")
        end = time.monotonic() + 60
        while not there(server, "shaft"):
            require(time.monotonic() < end, "no drop appeared in the shaft")
            server.run("tick step 1", r"[Ss]tepping"); time.sleep(.5)
        total, seen = saved(server, root, "shaft")
        require(not total and there(server, "shaft"), f"the drop was no longer in the air: {seen}")
        print("RESULT shaft: the drop is in the air, no liquid placed, saved like that", flush=True)

    def second(server):
        landed(server, root, "shaft", {"water": 8})
        for basin in ("water", "lava"):
            total, seen = saved(server, root, basin)
            print(f"RESULT {basin} after the restart: {total} {seen}", flush=True)
            require(total == {basin: 8}, "it changed over the restart")
        server.run("gamerule randomTickSpeed 3", r"is now set to")

    boot(root, "buckets", logs, first)
    log = boot(root, "buckets-restart", logs, second)
    print("RESULT buckets: thrown, landed and kept over a restart, exactly", flush=True)
    odd = {re.sub(r"\d+", "#", line.split("] ", 2)[-1].strip())[:200] for line in log
           if re.search(r"dynamicatmosphere|falling_condensation", line) and re.search(r"/(WARN|ERROR)\]", line)}
    print(f"RESULT warnings that name the mod: {sorted(odd) or 'none'}", flush=True)


if __name__ == "__main__":
    buckets(*[Path(a).resolve() for a in sys.argv[2:]])
