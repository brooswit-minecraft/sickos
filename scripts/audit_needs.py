"""THROWAWAY (never merge), read-only: which jars of the installed packs, nested jars included,
declare or use Kiwi, Passable Foliage or a leaving vehicle pack."""
import argparse, io, re, sys, tomllib, zipfile, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import prove_sickos_world as world, sickos_pack  # noqa: E402
PACKS = "unucivil unucustom unudecor unuparts unupartsexpanded iv_tcp_v3 iv_tcp_v3_civil iv_tcp_v3_parts iv_tcp_v3_service iv_tcp_v3_txs iv_tcp_v3_utility iv_tpp iv_tpp_v4_tests belroftmotors".split()
WATCH = {"kiwi", "passablefoliage", *PACKS}
USES = {"kiwi": re.compile(rb"snownee/kiwi|snownee\.kiwi|\bkiwi:|\"kiwi\"", re.I),
        "passablefoliage": re.compile(rb"passablefoliage|passable_foliage", re.I),
        "vehicle packs": re.compile(rb"(?<![a-z0-9_])(?:" + "|".join(PACKS).encode() + rb")(?![a-z0-9_])")}
def jars(name, data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        yield name, z
        for n in z.namelist():
            if n.endswith(".jar"): yield from jars(name + " > " + n.split("/")[-1], z.read(n))
def main():
    p = argparse.ArgumentParser()
    for n in ("work", "bootstrap", "installer"): p.add_argument("--" + n, type=lambda v: Path(v).resolve(), required=True)
    a = p.parse_args(); roster = sickos_pack.load_roster()
    wanted = []
    for side in ("client", "server"):
        root = a.work / side; a.work.mkdir(parents=True, exist_ok=True)
        world.install(root, a.bootstrap, a.installer, side); world.check_install(roster, root, side)
        count = 0; declared = 0
        for path in sorted((root / "mods").glob("*.jar")):
            for name, z in jars(path.name, path.read_bytes()):
                count += 1; ids, deps = [], []
                for meta in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
                    if meta in z.namelist():
                        t = tomllib.loads(z.read(meta).decode("utf-8-sig")); declared += 1
                        ids += [m["modId"] for m in t.get("mods", [])]
                        found = t.get("dependencies", {})
                        for owner, rows in (found.items() if isinstance(found, dict) else [("?", found)]):
                            deps += [(owner, d.get("modId"), d.get("type", "mandatory=" + str(d.get("mandatory"))), d.get("versionRange")) for d in rows]
                        break
                if "fabric.mod.json" in z.namelist():
                    try: deps += [("fabric", k, kind, str(v)) for kind in ("depends", "recommends", "suggests") for k, v in json.loads(z.read("fabric.mod.json"), strict=False).get(kind, {}).items()]
                    except ValueError: print("   unread fabric.mod.json in", name)
                print(f"{side} JAR {name} mods={ids} needs={sorted({d[1] for d in deps if d[1]} - {'minecraft', 'neoforge', 'java', 'fabricloader', 'fabric'})}", flush=True)
                for d in deps:
                    if str(d[1]).lower() in WATCH:
                        wanted.append((name, d)); print(f"   >>> {side} DECLARES {name}: {d}")
                for what, regex in USES.items():
                    hits = [n for n in z.namelist() if not n.endswith((".jar", ".png", ".ogg", "/")) and (regex.search(z.read(n)) or regex.search(n.encode()))]
                    if hits: print(f"   >>> {side} NAMES {what} in {name}: {len(hits)} files, e.g. {hits[:12]}")
        for path in (root / "config").rglob("*"):
            if path.is_file():
                for what, regex in USES.items():
                    if regex.search(path.read_bytes()): print("   >>> SETTING", path.relative_to(root), "names", what)
        print(f"{side}: {count} jars, {declared} with NeoForge metadata", flush=True)
    ids = {m for e in sickos_pack.entries(roster, "client") for m in (*e["mods"], *e["bundled"])}
    missing = [w for w in wanted if str(w[1][1]).lower() not in ids and str(w[1][2]).lower() not in ("optional", "mandatory=false", "suggests", "recommends", "incompatible", "discouraged")]
    print(f"RESULT mods that need something the pack no longer has: {missing or 'none'}", flush=True)
    if missing: sys.exit(1)
main()
