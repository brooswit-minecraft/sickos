"""THROWAWAY (never merge): what the five trial packs register and what a world made with them
does when a server without them opens a COPY of it. Test worlds only."""
import argparse, collections, json, os, re, shutil, subprocess, sys, time, zipfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import find_pack_references as finder, prove_sickos_world as world, sickos_pack  # noqa: E402
from active_suite import require  # noqa: E402

FILES = ("unu-civilian-pack", "unu-parts-pack", "trin-civil-pack", "trin-part-pack", "belroft-transport-empire")
HERE = sickos_pack.ROOT / "tests/fixtures/pack-references"
WANTED = finder.matcher(finder.LEAVING)


def helper(root):
    build = root / "refs-helper"; (build / "classes").mkdir(parents=True)
    libraries = sorted((root / "libraries").rglob("*.jar"),
                       key=lambda p: (not p.name.startswith("neoforge-"), "slim" in p.name, str(p)))
    done = subprocess.run(["javac", "-proc:none", "-nowarn", "--release", "21", "-cp", os.pathsep.join(map(str, libraries)),
                           "-d", str(build / "classes"), str(HERE / "src/sickostest/PackReferences.java")],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120)
    require(done.returncode == 0, f"helper did not compile:\n{done.stdout}")
    with zipfile.ZipFile(root / "mods/sickos-test-references.jar", "w") as jar:
        for folder in (build / "classes", HERE / "resources"):
            for path in sorted(folder.rglob("*")):
                if path.is_file(): jar.write(path, path.relative_to(folder).as_posix())


def kinds(root):
    """(pack, item name) -> kind of definition, from the packs' own file names."""
    found = {}
    for jar in (root / "mods").glob("*.jar"):
        with zipfile.ZipFile(jar) as archive:
            for name in archive.namelist():
                m = re.search(r"([a-z0-9_]+)/jsondefs/([a-z]+)/(?:.*/)?([^/]+)\.json$", name)
                if m: found[m[1], m[3].lower()] = m[2]
    return found


def references(server, what, words=""):
    mark = len(server.log)
    line = server.run(f"refs {what} {words}".strip(), rf"REFS {what} (.*)", 180).group(1)
    time.sleep(1)
    more = [l[l.index("REFS entity"):].strip() for l in server.log[mark:] if "REFS entity" in l]
    print(f"      {what} {words}: {line[:900]}", flush=True)
    for l in more: print("        ", l[:900], flush=True)
    return line, more


def look(server, spots):
    for corner in ("0 100 0", "159 100 63"):
        until = time.monotonic() + 120
        while server.run(f"execute if loaded {corner}", r"Test (passed|failed)").group(1) != "passed":
            require(time.monotonic() < until, f"{corner} never loaded"); time.sleep(1)
    time.sleep(20)
    for spot in spots: references(server, "block", spot)
    server.run("data get block 4 101 4 Items", r"(has the following block data: .*|Found no elements.*|not a block entity.*)")
    print("      chest:", [l for l in server.log if "block data" in l][-1][:1500].strip(), flush=True)
    answer = server.run("data get block 6 101 4 Items", r"(has the following block data: .*|Found no elements.*|not a block entity.*)").group(1)
    print("      barrel with a box in it:", answer[:900], flush=True)
    references(server, "entities")


def report(name, root):
    result = finder.scan(root / "world")
    by = collections.Counter(); 
    for row in result["found"]: by[row["pack"]] += row["count"]
    print(f"SCAN  {name}: read {result['read']} unread {result['unread']} references {sum(by.values())} {dict(by)}", flush=True)
    for row in result["found"]:
        print(f"      {row['count']:3} {row['text'][:90]} in {row['in']} ({row['where']}; {row['field']}) at {row['places'][:3]}", flush=True)


def problems(name, log):
    seen = collections.Counter(re.sub(r"^\[[^\]]*\] ", "", l).strip()[:260] for l in log
                               if re.search(r"/(ERROR|FATAL|WARN)\]", l) and (WANTED.search(l) or re.search(r"mts|item|missing|unknown|invalid|registr", l, re.I)))
    print(f"      {name}: {sum(seen.values())} lines worth reading, {len(seen)} kinds", flush=True)
    for line, count in seen.most_common(60): print(f"      {count:4} {line}", flush=True)


def main():
    p = argparse.ArgumentParser()
    for n in ("work", "bootstrap", "installer"): p.add_argument("--" + n, type=lambda v: Path(v).resolve(), required=True)
    a = p.parse_args(); roster = sickos_pack.load_roster()
    five, logs = a.work / "five", a.work / "logs"; logs.mkdir(parents=True)
    world.install(five, a.bootstrap, a.installer, "server"); world.check_install(roster, five, "server")
    world.install_neoforge(five, roster["pack"]["versions"]["neoforge"])
    with (five / "server.properties").open("a") as f: f.write("level-type=minecraft\\:flat\n")
    helper(five); defs = kinds(five)
    entries = {e["id"]: e for e in sickos_pack.entries(roster, "server")}
    spots, chosen = [], {}

    def make(server):
        references(server, "dump")
        rows = [l.split(" ", 1) for l in (five / "refs.txt").read_text().splitlines()]
        shutil.copy(five / "refs.txt", logs / "registry-five.txt")
        def pack_of(name): m = WANTED.search(name); return m and m[1]
        seen = collections.Counter((k.split(":")[0] + ":" if k.startswith(("tag", "recipe-")) else k, pack_of(n)) for k, n in rows if pack_of(n))
        print("REGISTERED by the leaving packs:", flush=True)
        for (k, pack), c in sorted(seen.items()): print(f"      {pack:18} {c:5} {k}", flush=True)
        for k, n in rows:
            if (k.startswith(("tag:", "recipe"))) and pack_of(n + " " + k.split(":", 1)[-1]): print("      OUTSIDE", k, n, flush=True)
        items = [n for k, n in rows if k == "minecraft:item" and n.startswith("mts:")]
        by_kind = {}
        for item in items:
            pack, _, name = item[4:].partition(".")
            names = [s for (q, s) in defs if q == pack and name.startswith(s)]
            if names: by_kind.setdefault((pack, defs[pack, max(names, key=len)]), []).append((item, max(names, key=len)))
        print("ITEMS by pack and kind:", {f"{k[0]}/{k[1]}": len(v) for k, v in sorted(by_kind.items())}, flush=True)
        server.run("forceload add 0 0 159 63", r"chunks? in minecraft:overworld|Marked |No chunks were marked", 120)
        time.sleep(15)
        for x in (0, 80): server.run(f"fill {x} 100 0 {x + 79} 100 63 minecraft:stone", r"Successfully filled|No blocks")
        # Things kept in containers, in a frame and on the ground.
        server.run("setblock 4 101 4 minecraft:chest", world.CHANGED)
        packs = sorted({k[0] for k in by_kind if k[0] in finder.LEAVING})
        first = {q: next(v[0][0] for k, v in sorted(by_kind.items()) if k[0] == q) for q in [*packs, "mtsofficialpack"]}
        for slot, item in enumerate(["minecraft:diamond", *first.values()]):
            server.run(f"item replace block 4 101 4 container.{slot} with {item}", r"Replaced a slot|Unknown item|<--")
        some = first[packs[0]]
        server.run("setblock 6 101 4 minecraft:barrel", world.CHANGED)
        server.run('item replace block 6 101 4 container.0 with minecraft:shulker_box[container=['
                   '{slot:0,item:{id:"minecraft:diamond",count:3}},{slot:1,item:{id:"%s",count:1}}]]' % some, r"Replaced a slot|<--")
        server.run("item replace block 6 101 4 container.1 with minecraft:emerald", r"Replaced a slot|<--")
        server.run('summon minecraft:item 8 102 4 {Item:{id:"%s",count:1},Age:-32768,PickupDelay:32767}' % some, r"Summoned|Unable|<--")
        server.run('setblock 10 101 3 minecraft:stone', world.CHANGED)
        server.run('summon minecraft:item_frame 10 101 4 {Facing:3b,Item:{id:"%s",count:1}}' % some, r"Summoned|Unable|<--")
        # One vehicle and one decoration of every pack that has them, set down the way a player does.
        x = 10
        for (pack, kind), found in sorted(by_kind.items()):
            if kind not in ("vehicles", "decors") or pack not in (*packs, "mtsofficialpack"): continue
            tries = found if kind == "decors" else sorted(found, key=lambda f: any(w in f[0] for w in ("trailer", "plane", "heli")))
            before = len(references(server, "entities")[1])
            for item, _ in tries[:4]:
                place = (x, 100, 20 if kind == "vehicles" else 44)
                references(server, "use", f"{item} {place[0]} {place[1]} {place[2]}"); time.sleep(2)
                if kind == "decors":
                    spot = f"{place[0]} 101 {place[2]}"
                    if " air" not in (got := references(server, "block", spot)[0]) and "minecraft:air" not in got:
                        spots.append(spot); chosen[f"{pack}/{kind}"] = item; break
                elif len(references(server, "entities")[1]) > before:
                    chosen[f"{pack}/{kind}"] = item; break
            x += 14
        print("PLACED", json.dumps(chosen), flush=True)
        wheels = [s for (q, s), k in defs.items() if q == "unuparts" and k == "parts"]
        references(server, "graft", f"mtsofficialpack unuparts {sorted(wheels)[0] if wheels else 'none'} 150 102 20")
        time.sleep(5); look(server, spots); server.run("save-all flush", r"Saved the game", 120)

    def again(server):
        look(server, spots); server.run("save-all flush", r"Saved the game", 120)

    def go(name, root, steps):
        print(f"\n==== {name}", flush=True)
        log = world.boot(root, name, logs, steps); problems(name, log); report(name, root); return log

    def gate(name, wanted):
        result = finder.scan(five / "world"); reason = finder.refusal(result)
        kinds = collections.Counter()
        for row in result["found"]: kinds[row["kind"]] += row["count"]
        files = collections.Counter(p.suffix or p.name for p in (five / "world").rglob("*") if p.is_file())
        print(f"GATE  {name}: {reason or 'ALLOWED'}; kinds {dict(kinds)}; read {result['read']}; installed {len(result['installed'])}; "
              f"statistics {result['statistics']}; files {dict(files)}", flush=True)
        for line in result["unread"][:80]: print("      NOT READ", line, flush=True)
        problems_.extend([] if (reason or "") == wanted else [f"{name}: {reason!r}, not {wanted!r}"])
        return result

    problems_ = []
    def only_installed(server):
        server.run("forceload add 0 0 159 63", r"chunks? in minecraft:overworld|Marked |No chunks were marked", 120); time.sleep(20)
        server.run("save-all flush", r"Saved the game", 120)
    go("only-installed", five, only_installed); clean = gate("only installed", "")
    require(clean == {**finder.scan(five / "world"), "checked": clean["checked"]}, "two looks at the same world differ")
    go("made-with-five", five, make); full = gate("with their things in it", "the world still holds something of the trial packs")
    require({"vehicle", "vehicle part", "item", "placed decoration"} <= {row["kind"] for row in full["found"]}, "a kind is missing")
    require(not problems_, "; ".join(problems_)); print("gate: everything above held", flush=True)


if __name__ == "__main__":
    main()
