#!/usr/bin/env python3
"""THROWAWAY: which threads start Create's classes while the mods are being built."""
import re, sys
LINE = re.compile(r"^\[([\d.]+)s\]\[(\d+)\s*\] ?(?:\[[^\]]*\])* ?\d+ Initializing '([^']+)'(?:.*by thread \"([^\"]+)\")?")
QUIET = ("java/", "javax/", "jdk/", "sun/", "com/google/", "org/slf4j", "org/apache", "it/unimi", "com/mojang", "org/objectweb", "net/minecraft/", "net/neoforged", "org/spongepowered", "com/llamalad7", "kotlin", "com/tterrag")
def report(path, everything=False):
    last, rows, owner = {}, [], {}
    for line in open(path, errors="replace"):
        m = LINE.match(line)
        if not m: continue
        when, tid, name, thread = float(m[1]), m[2], m[3], m[4] or m[2]
        if name.startswith("com/simibubi/create/"):
            rows.append((when, thread, name[20:], last.get(tid, "-")))
        elif not name.startswith(QUIET): last[tid] = name
    if not rows: return "no Create class started", None
    found = {n: (w, t) for w, t, n, _ in rows}
    stop = found.get("foundation/advancement/AllAdvancements", (1e9,))[0]
    main = found.get("Create", (0, "?"))[1]
    others = [r for r in rows if r[1] != main and r[0] < stop]
    head = "; ".join(f"{n} {found[n][0]:.2f}s {found[n][1]}" for n in ("Create", "AllBlocks", "AllItems", "AllFluids", "AllBlockEntityTypes", "foundation/advancement/AllAdvancements") if n in found)
    odd = found.get("AllBlocks", (0, 1))[1] != found.get("AllItems", (0, 1))[1]
    text = [("SPLIT " if odd else "") + head] + [f"   other thread: {w:.2f}s {t} {n}  (that thread was last in {l})" for w, t, n, l in others[:60 if everything else 25]]
    return "\n".join(text), odd
if __name__ == "__main__": print(report(sys.argv[1], True)[0])
