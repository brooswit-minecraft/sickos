#!/usr/bin/env python3
"""THROWAWAY check for beta.16 (never merge): layers, water and hills with the whole pack.

  grow   SERVER OUT        load new land, sprint, save, measure its surface
  same   BEFORE AFTER      compare two measurements column by column
  place  SERVER LOGS       every slime and blackstone brick layer, beside water, over a restart
"""
import collections, json, struct, sys, time, zlib
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from active_suite import require
from prove_sickos_world import CHANGED, boot

AREA = "320 320 479 479"
CORNERS = ("320 100 320", "479 100 320", "320 100 479", "479 100 479", "400 100 400")
GROUND = ("grass_block", "dirt", "stone", "sand", "snow_block", "podzol", "gravel", "terracotta", "andesite", "diorite",
          "granite", "tuff", "mycelium", "calcite", "clay", "mud", "moss_block", "coarse_dirt", "sandstone")


def nbt(data):
    p = 0
    def take(f):
        nonlocal p
        v = struct.unpack_from(">" + f, data, p); p += struct.calcsize(">" + f); return v[0]
    def text():
        nonlocal p
        n = take("H"); p += n; return data[p - n:p].decode("utf-8", "replace")
    def value(k):
        nonlocal p
        if k in (1, 2, 3, 4, 5, 6): return take({1: "b", 2: "h", 3: "i", 4: "q", 5: "f", 6: "d"}[k])
        if k == 8: return text()
        if k in (7, 11, 12):
            n = take("i"); f = {7: "b", 11: "i", 12: "Q"}[k]
            v = struct.unpack_from(f">{n}{f}", data, p); p += struct.calcsize(f">{n}{f}"); return v
        if k == 9:
            i, n = take("b"), take("i"); return [value(i) for _ in range(n)]
        out = {}
        while (i := take("b")) != 0:
            name = text(); out[name] = value(i)
        return out
    take("b"); text(); return value(10)


def chunks(world, x0, z0, x1, z1):
    for rx in range(x0 >> 9, (x1 >> 9) + 1):
        for rz in range(z0 >> 9, (z1 >> 9) + 1):
            path = world / "region" / f"r.{rx}.{rz}.mca"
            if not path.is_file(): continue
            data = path.read_bytes()
            for slot in range(1024):
                cx, cz = rx * 32 + slot % 32, rz * 32 + slot // 32
                if not (x0 >> 4 <= cx <= x1 >> 4 and z0 >> 4 <= cz <= z1 >> 4): continue
                at = int.from_bytes(data[slot * 4:slot * 4 + 3], "big") * 4096
                if at:
                    n = int.from_bytes(data[at:at + 4], "big")
                    yield nbt(zlib.decompress(data[at + 5:at + 4 + n]))


def unpack(longs, bits, count):
    per, mask = 64 // bits, (1 << bits) - 1
    return [(longs[i // per] >> (i % per * bits)) & mask for i in range(count)]


def surface(world, x0=320, z0=320, x1=479, z1=479):
    """Top of the ground of every column: height in blocks, block, and what is right above."""
    out, info = {}, collections.Counter()
    for c in chunks(world, x0, z0, x1, z1):
        if c.get("Status") != "minecraft:full": info["unfinished chunks"] += 1; continue
        info["chunks"] += 1
        saved = c.get("neoforge:attachments", {}).get("smoothslopes:natural_heights")
        if saved: info["chunks with saved heights"] += 1; info["chunks still waiting"] += bool(saved.get("pending"))
        parts = {}
        for s in c["sections"]:
            b = s.get("block_states")
            if b:
                pal = b["palette"]; bits = max(4, (len(pal) - 1).bit_length())
                parts[s["Y"]] = (pal, unpack(b["data"], bits, 4096) if "data" in b else None)
        def at(x, y, z):
            part = parts.get(y >> 4)
            if part is None: return {"Name": "minecraft:air"}
            pal, idx = part
            return pal[idx[(y & 15) << 8 | z << 4 | x]] if idx else pal[0]
        tops = c["Heightmaps"]["MOTION_BLOCKING_NO_LEAVES"]
        low = c["yPos"] * 16
        height = 16 * len([s for s in c["sections"] if s["Y"] >= c["yPos"]])
        for i, h in enumerate(unpack(tops, 64 // (len(tops) and -(-256 // len(tops))), 256)):
            x, z, y = i % 16, i // 16, low + h - 1
            # A thin layer doesn't block motion for the heightmap, so it lies one block above its top.
            over = at(x, y + 1, z)
            if over["Name"].startswith("dynamicterrain:layered_") and over["Properties"].get("anchor") == "floor": y += 1
            b = at(x, y, z); name = b["Name"].split(":")[1]; props = b.get("Properties", {})
            key = f'{c["xPos"] * 16 + x},{c["zPos"] * 16 + z}'
            if name.startswith("layered_") and props.get("anchor") == "floor":
                out[key] = [y + int(props["layers"]) / 16, b["Name"]]
                info["layer columns"] += 1
            elif name == "snow": out[key] = [y + (int(props["layers"]) - 1) / 8, b["Name"]]
            elif name in ("water", "lava"):
                out[key] = [None, b["Name"]]; info["liquid columns"] += 1
                k = y
                while at(x, k, z)["Name"] in ("minecraft:water", "minecraft:lava", "minecraft:seagrass", "minecraft:kelp",
                                              "minecraft:kelp_plant", "minecraft:tall_seagrass"): k -= 1
                if at(x, k, z)["Name"].startswith("dynamicterrain:layered_"): info["layers right under liquid"] += 1
            elif name.endswith(GROUND): out[key] = [y + 1, b["Name"]]
            else: out[key] = [None, b["Name"]]
    return out, dict(info)


def jumps(cols):
    pairs = quarter = half = 0
    for key, (h, _) in cols.items():
        if h is None: continue
        x, z = map(int, key.split(","))
        for other in (f"{x + 1},{z}", f"{x},{z + 1}"):
            o = cols.get(other, [None])[0]
            if o is None or abs(o - h) > 1: continue
            pairs += 1; quarter += abs(o - h) >= .25; half += abs(o - h) >= .5
    return {"pairs": pairs, "jump 1/4 or more %": round(100 * quarter / max(pairs, 1), 1),
            "jump 1/2 or more %": round(100 * half / max(pairs, 1), 1)}


def gentle_view(cols):
    """The 48 by 48 patch with most sloped columns, for the client's picture."""
    best = None
    for x0 in range(320, 432, 8):
        for z0 in range(320, 432, 8):
            hs = [cols.get(f"{x},{z}", [None])[0] for x in range(x0, x0 + 48, 2) for z in range(z0, z0 + 48, 2)]
            good = [h for h in hs if h is not None]
            if len(good) < .9 * len(hs) or max(good) - min(good) > 14 or max(good) - min(good) < 3: continue
            score = sum(h % 1 != 0 for h in good)
            if best is None or score > best[0]: best = (score, x0, z0, max(good))
    return best


def grow(root, out):
    logs = root.parent / "extra-logs"; logs.mkdir(exist_ok=True)
    def steps(server):
        server.run(f"forceload add {AREA}", r"chunks? in minecraft:overworld|Marked", 300)
        for corner in CORNERS:
            end = time.monotonic() + 420
            while server.run(f"execute if loaded {corner}", r"Test (passed|failed)").group(1) != "passed":
                require(time.monotonic() < end, f"{corner} never loaded"); time.sleep(2)
        server.process.stdin.write("tick sprint 12000\n"); server.process.stdin.flush()
        print("      " + server.expect(r"Sprint completed.*", 900, "the sprint").group(0), flush=True)
        server.run("save-all flush", r"Saved the game", 240)
    boot(root, out.stem, logs, steps)
    cols, info = surface(root / "world")
    out.write_text(json.dumps(cols))
    print(f"RESULT {out.stem}: {json.dumps(info)} {json.dumps(jumps(cols))} view={gentle_view(cols)}", flush=True)
    require(info.get("chunks", 0) == 100, "not all 100 new chunks finished")
    require(info.get("layer columns", 0) > 100, "no sloped ground was measured")


def same(before, after):
    a, b = json.loads(before.read_text()), json.loads(after.read_text())
    changed = {k: (a[k], b.get(k)) for k in a if a[k] != b.get(k)}
    lower = [k for k, (o, n) in changed.items() if n is None or (o[0] is not None and n[0] is not None and o[0] != n[0])]
    print(f"RESULT {before.stem} against {after.stem}: {len(a)} columns, {len(changed)} differ, {len(lower)} in height; "
          f"examples {list(changed.items())[:6]}", flush=True)


def place(root, logs):
    logs.mkdir(parents=True, exist_ok=True)
    want = []
    for n in range(1, 17):
        for k, kind in enumerate(("slime_block", "polished_blackstone_bricks", "cracked_polished_blackstone_bricks")):
            want.append((f"{20 + 2 * n} 300 {40 + 6 * k}", f"dynamicterrain:layered_{kind}[layers={n},anchor=floor]"))
            want.append((f"{20 + 2 * n} 304 {40 + 6 * k}", f"dynamicterrain:layered_{kind}[layers={n},anchor=ceiling]"))
    def all_there(server, when):
        gone = [f"{b} at {p}" for p, b in want if not server.block(p, b)]
        require(not gone, f"{when}: {gone[:5]} ({len(gone)} in all)")
        print(f"RESULT {when}: all {len(want)} layer states are as placed", flush=True)
    def first(server):
        server.run("fill 20 299 38 56 299 56 minecraft:stone", r"Successfully filled")
        server.run("fill 20 305 38 56 305 56 minecraft:stone", r"Successfully filled")
        for p, b in want: server.run(f"setblock {p} {b}", CHANGED)
        time.sleep(3); all_there(server, "after placing")
        # Real flowing water between the rows, held in by a rim.
        for z in (38, 56): server.run(f"fill 20 300 {z} 56 300 {z} minecraft:stone", r"Successfully filled")
        for x in (20, 56): server.run(f"fill {x} 300 38 {x} 300 56 minecraft:stone", r"Successfully filled")
        for z in (41, 47, 53): server.run(f"setblock 38 300 {z} minecraft:water", CHANGED)
        time.sleep(20)
        wet = sum(server.run(f"execute if block {x} 300 {z} minecraft:water", r"Test (passed|failed)").group(1) == "passed"
                  for x in range(30, 47) for z in (41, 47, 53))
        print(f"RESULT water flowed into {wet} of 51 cells beside the layers", flush=True)
        require(wet > 3, "the water did not flow")
        all_there(server, "with water beside them")
        server.run("save-all flush", r"Saved the game", 240)
    boot(root, "place", logs, first)
    boot(root, "place-restart", logs, lambda server: all_there(server, "after a restart"))


if __name__ == "__main__":
    {"grow": grow, "same": same, "place": place}[sys.argv[1]](*[Path(a).resolve() for a in sys.argv[2:]])
