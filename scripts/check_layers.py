#!/usr/bin/env python3
"""THROWAWAY check for beta.17 (never merge): layers, water and hills with the whole pack.

  grow   SERVER OUT        load new land, sprint, save, measure its surface
  same   BEFORE AFTER      compare two measurements column by column
  place  SERVER LOGS       every slime and blackstone brick layer, beside water, over a restart
"""
import collections, json, re, struct, sys, time, zlib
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


def grid_kinds(root):
    return sorted(n for n in blockstates_all(root) if n.startswith("layered_") and not n.endswith("_side"))


def fill_grid(root, logs):
    """In the old pack's world: every layered material, 1 to 16 layers, on a floor and under a ceiling."""
    logs.mkdir(parents=True, exist_ok=True)
    kinds = grid_kinds(root)
    def steps(server):
        server.run("gamerule randomTickSpeed 0", r"is now set to")
        last = 40 + len(kinds)
        server.run(f"fill 20 299 40 35 299 {last} minecraft:stone", r"Successfully filled")
        server.run(f"fill 20 303 40 35 303 {last} minecraft:stone", r"Successfully filled")
        for k, kind in enumerate(kinds):
            for n in range(1, 17):
                for y, anchor in ((300, "floor"), (302, "ceiling")):
                    server.process.stdin.write(f"setblock {19 + n} {y} {40 + k} dynamicterrain:{kind}[layers={n},anchor={anchor}]\n")
            server.process.stdin.flush()
        server.run("list", r"players online", 240); time.sleep(8)
        server.run("save-all flush", r"Saved the game", 240)
    boot(root, "grid", logs, steps)
    print(f"RESULT placed {len(kinds)} layered materials", flush=True)


def blockstates_all(root):
    import zipfile
    jar, = (root / "mods").glob("layeredslopes-*.jar")
    with zipfile.ZipFile(jar) as z:
        return {Path(n).stem for n in z.namelist() if n.startswith("assets/dynamicterrain/blockstates/") and n.endswith(".json")}


def layered(world):
    """Every layered block of the saved world: place -> exact state; and the chunks whose ground is still waiting."""
    out, waiting, full = {}, set(), set()
    for c in chunks(world, 0, 0, 479, 479):
        if c.get("Status") != "minecraft:full": continue
        here = (c["xPos"], c["zPos"]); full.add(here)
        saved = c.get("neoforge:attachments", {}).get("smoothslopes:natural_heights")
        if saved and saved.get("pending"): waiting.add(here)
        for s in c["sections"]:
            b = s.get("block_states")
            if not b: continue
            pal = b["palette"]; bits = max(4, (len(pal) - 1).bit_length())
            names = [p["Name"] + json.dumps(p.get("Properties", {}), sort_keys=True)
                     if p["Name"].startswith("dynamicterrain:") else None for p in pal]
            if not any(names): continue
            idx = unpack(b["data"], bits, 4096) if "data" in b else [0] * 4096
            for i, v in enumerate(idx):
                if names[v]: out[here[0] * 16 + (i & 15), s["Y"] * 16 + (i >> 8), here[1] * 16 + (i >> 4 & 15)] = names[v]
    return out, waiting, full


PAID = {"glowstone": ("dynamicatmosphere:glowstone_gas", 64), "slime_block": ("dynamicatmosphere:slime_block_gas", 20)}


def paid(world, land):
    """Everything glowstone and slime are worth in these chunks: blocks, layers and gas, in gas units."""
    layers, gas = collections.Counter(), collections.Counter()
    for c in chunks(world, -8192, -8192, 8191, 8191):
        if (c["xPos"], c["zPos"]) not in land: continue
        for name, (material, _) in PAID.items():
            cells = c.get("neoforge:attachments", {}).get("dynamicatmosphere:materials", {}).get(material, {}).get("cells", ())
            gas[name] += sum(cells[3::4])
        for s in c.get("sections", ()):
            b = s.get("block_states")
            if not b: continue
            pal = b["palette"]; worth = []
            for p in pal:
                m = re.fullmatch(r"(?:minecraft:|dynamicterrain:layered_)(glowstone|slime_block)(?:_side)?", p["Name"])
                worth.append(m and (m[1], int(p.get("Properties", {}).get("layers", 16))))
            if not any(worth): continue
            for v in unpack(b["data"], max(4, (len(pal) - 1).bit_length()), 4096) if "data" in b else [0] * 4096:
                if worth[v]: layers[worth[v][0]] += worth[v][1]
    return {n: (layers[n], gas[n], layers[n] * price + gas[n]) for n, (_, price) in PAID.items()}


def keep(old, new):
    a, waiting, full = layered(old / "world"); b, _, now = layered(new / "world")
    # Since Dynamic Atmosphere 1.11.0 glowstone and slime layers turn into gas and back on purpose. So for these two
    # the world must still hold exactly as much as before, layers and gas together. Everything else must not change.
    # New land brings natural glowstone of its own, so only the chunks the old world had finished count.
    land = {(c["xPos"], c["zPos"]) for c in chunks(old / "world", -8192, -8192, 8191, 8191) if c.get("Status") == "minecraft:full"}
    before, after = paid(old / "world", land), paid(new / "world", land)
    print(f"RESULT glowstone and slime in the {len(land)} finished chunks of the old world (layers, gas, worth together): {before} before, {after} after", flush=True)
    require(all(before[n][0] >= 272 and before[n][2] == after[n][2] for n in PAID), "glowstone or slime does not add up")
    trades = lambda v: re.match(r"dynamicterrain:layered_(glowstone|slime_block)(_side)?\{", v)
    moved = [(p, v, b.get(p)) for p, v in a.items() if trades(v) and b.get(p) != v] + [(p, None, v) for p, v in b.items() if trades(v) and p not in a]
    print(f"RESULT places where glowstone or slime layers changed: {len(moved)}; {moved[:5]}", flush=True)
    a, b = ({p: v for p, v in w.items() if not trades(v)} for w in (a, b))
    require(full <= now, f"{len(full - now)} finished chunks are gone")
    settled = {p: v for p, v in a.items() if (p[0] >> 4, p[2] >> 4) not in waiting}
    changed = [(p, v, b.get(p)) for p, v in settled.items() if b.get(p) != v]
    fresh = [(p, b[p]) for p in b if p not in a and "_side{" not in b[p] and (p[0] >> 4, p[2] >> 4) in full - waiting]
    # Dynamic Foliage lets trees drop leaf litter, so new litter on old land is meant to happen. It is counted apart.
    litter = [f for f in fresh if "leaf_litter" in f[1]]; fresh = [f for f in fresh if f not in litter]
    print(f"RESULT leaf litter that fell on the old land since the upgrade: {len(litter)}; {litter[:3]}", flush=True)
    kinds = {v.split("{")[0] for v in settled.values()}
    print(f"RESULT layers of the old world: {len(a)} in {len(full)} finished chunks ({len(waiting)} chunks still being shaped); "
          f"{len(settled)} settled ones of {len(kinds)} materials, {len({v for v in settled.values()})} states; "
          f"{len(changed)} changed, {len(fresh)} new; examples {changed[:5]} {fresh[:5]}", flush=True)
    late = [(p, v, b.get(p)) for p, v in a.items() if p not in settled and b.get(p) != v]
    print(f"RESULT in chunks that were still being shaped: {len(late)} changed; {late[:5]}", flush=True)
    # How many chunks still wait for a neighbour differs from world to world, so the sample that must hold is the
    # placed grid: every material, 1 to 16 layers, floor and ceiling, whether or not its chunk still waits.
    grid = {p: v for p, v in a.items() if 20 <= p[0] <= 35 and p[1] in (300, 302) and 40 <= p[2] < 40 + len(grid_kinds(old))}
    lost = [(p, v, b.get(p)) for p, v in grid.items() if b.get(p) != v]
    print(f"RESULT placed grid: {len(grid)} of {32 * (len(grid_kinds(old)) - len(PAID))} other layer states in the old world, {len(lost)} changed; {lost[:5]}", flush=True)
    require(len(grid) == 32 * (len(grid_kinds(old)) - len(PAID)) and not lost, "the placed layers changed")
    require(settled and not changed and not fresh, "layers of the old world changed")


def walls(root, logs):
    """Wall layers of all three materials, 1 to 16 thick, on all four sides, with real water or lava running past them."""
    logs.mkdir(parents=True, exist_ok=True)
    want, runs = [], []
    for k, kind in enumerate(("dirt", "glowstone", "slime_block")):
        liquid = ("water", "water", "lava")[k]
        z0, x0 = 120 + 6 * k, 60 + 6 * k
        for n in range(1, 17):
            a = 19 + n
            for p, side in ((f"{a} 300 {z0 + 1}", "north"), (f"{a} 300 {z0 + 3}", "south"),
                            (f"{x0 + 1} 300 {a}", "west"), (f"{x0 + 3} 300 {a}", "east")):
                want.append((p, f"dynamicterrain:layered_{kind}_side[layers={n},support={side}]"))
        runs.append((liquid, [f"{a} 300 {z0 + 2}" for a in range(20, 36)], (f"19 300 {z0}", f"36 300 {z0 + 4}"), (f"20 300 {z0 + 1}", f"35 300 {z0 + 3}"), (f"19 299 {z0}", f"36 299 {z0 + 4}")))
        runs.append((liquid, [f"{x0 + 2} 300 {a}" for a in range(20, 36)], (f"{x0} 300 19", f"{x0 + 4} 300 36"), (f"{x0 + 1} 300 20", f"{x0 + 3} 300 35"), (f"{x0} 299 19", f"{x0 + 4} 299 36")))
    def all_there(server, when):
        gone = [f"{b} at {p}" for p, b in want if not server.block(p, b)]
        require(not gone, f"{when}: {gone[:5]} ({len(gone)} in all)")
        print(f"RESULT {when}: all {len(want)} wall layer states are as placed", flush=True)
    def first(server):
        for _, _, rim, inside, floor in runs:
            for one, two in (floor, rim): server.run(f"fill {one} {two} minecraft:stone", r"Successfully filled")
            server.run(f"fill {inside[0]} {inside[1]} minecraft:air", r"Successfully filled")
        for p, b in want: server.run(f"setblock {p} {b}", CHANGED)
        time.sleep(3); all_there(server, "after placing")
        for liquid, cells, *_ in runs:
            for i in (3, 8, 12): server.run(f"setblock {cells[i]} minecraft:{liquid}", CHANGED)
        time.sleep(45)
        for liquid, cells, *_ in runs:
            wet = sum(server.run(f"execute if block {c} minecraft:{liquid}", r"Test (passed|failed)").group(1) == "passed" for c in cells)
            print(f"RESULT {liquid} runs in {wet} of {len(cells)} cells between the walls", flush=True)
            require(wet > 3, "it did not flow")
        all_there(server, "with liquid running past them")
        server.run("save-all flush", r"Saved the game", 240)
    boot(root, "walls", logs, first)
    boot(root, "walls-restart", logs, lambda server: all_there(server, "after a restart"))


if __name__ == "__main__":
    {"grow": grow, "same": same, "grid": fill_grid, "keep": keep, "walls": walls}[sys.argv[1]](*[Path(a).resolve() for a in sys.argv[2:]])
