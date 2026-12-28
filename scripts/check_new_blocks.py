"""THROWAWAY check for beta.26 (never merge): in the old world opened with the new pack, every block that
beta.25 didn't have can be placed and is still there after a restart.   OLD_SERVER NEW_SERVER LOGS"""
import re, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from active_suite import require
from prove_sickos_world import CHANGED, blockstates, boot
old, new, logs = (Path(a).resolve() for a in sys.argv[1:4]); logs.mkdir(parents=True, exist_ok=True)
before, now = blockstates(old), blockstates(new)
fresh = sorted(f"{s}:{n}" for s, names in now.items() for n in names if n not in before.get(s, ()))
print(f"RESULT {len(fresh)} new blocks: {fresh}", flush=True)
litter = [b for b in fresh if b.startswith("dynamicterrain:layered_")]
others = [b for b in fresh if b not in litter and "potted" not in b]
require(len(litter) == 10 and len(others) >= 5, "not the new blocks the releases name")
want = [(f"{20 + n} {y} {220 + k}", f"{b}[layers={n},anchor={a}]") for k, b in enumerate(litter)
        for n in range(1, 17) for y, a in ((310, "floor"), (312, "ceiling"))]
flowers = [(f"{20 + 2 * k} 320 220", b) for k, b in enumerate(others)]
def there(server, when):
    gone = [(p, b) for p, b in want + flowers if not server.block(p, b)
            and not (b.startswith("dynamicatmosphere:") and server.block(p, "minecraft:short_grass"))]  # by its own rule
    require(not gone, f"{when}: {len(gone)} gone, {gone[:5]}")
    print(f"RESULT {when}: all {len(want)} leaf litter states and {len(flowers)} other new blocks are there", flush=True)
def first(server):
    server.run("gamerule randomTickSpeed 0", r"is now set to")
    server.run("forceload add 16 216 48 232", r"chunks? in minecraft:overworld|Marked", 300)
    time.sleep(20)
    for y, b in ((309, "stone"), (313, "stone"), (319, "grass_block")):
        server.run(f"fill 18 {y} 218 46 {y} 231 minecraft:{b}", r"Successfully filled")
    server.run("fill 18 325 218 46 325 231 minecraft:glowstone", r"Successfully filled")
    for p, b in want + flowers: server.run(f"setblock {p} {b}", CHANGED)
    there(server, "after placing"); server.run("save-all flush", r"Saved the game", 240)
boot(new, "new-blocks", logs, first)
log = boot(new, "new-blocks-restart", logs, lambda server: (time.sleep(10), there(server, "after a restart")))
odd = {re.sub(r"\d+", "#", line.split("] ", 2)[-1].strip())[:200] for line in log
       if re.search(r"dynamicatmosphere|layeredslopes|dynamicterrain|dynamicfoliage", line) and re.search(r"/(WARN|ERROR)\]", line)}
print(f"RESULT warnings that name the changed mods: {sorted(odd) or 'none'}", flush=True)
