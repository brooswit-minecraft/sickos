"""THROWAWAY check for beta.26 (never merge): what Passable Foliage left in an old world must outlive the change to
Dynamic Foliage: converted and hand-laid snow on leaves, Leaf Walker boots and books, animals inside trees.
plant OLD_SERVER LOGS   then, after the upgrade,   check NEW_SERVER LOGS"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from active_suite import require
from prove_sickos_world import CHANGED, boot

GROUND = [*(f"{k}_leaves[persistent=true]" for k in ("oak", "spruce", "birch", "jungle", "acacia", "dark_oak", "mangrove",
                                                     "cherry", "azalea", "flowering_azalea")), "stone"]
SNOW = [(layers, migrated) for migrated in ("true", "false") for layers in (2, 8)]
CELLS = [(100 + 3 * k, 100 + 3 * n, ground, f"dynamicterrain:layered_snow_block[layers={layers},anchor=floor,migrated={migrated}]")
         for k, ground in enumerate(GROUND) for n, (layers, migrated) in enumerate(SNOW)]
WALKER = '{levels:{"passablefoliage:leaf_walker":1}}'
BOOTS = '{%sid:"minecraft:diamond_boots",count:1,components:{"minecraft:enchantments":' + WALKER + "}}"
BOOK = '{%sid:"minecraft:enchanted_book",count:1,components:{"minecraft:stored_enchantments":' + WALKER + "}}"
WORN, STORED = ('components."minecraft:%s".levels."passablefoliage:leaf_walker"' % n for n in ("enchantments", "stored_enchantments"))
GEAR = {"boots in a chest": f"block 100 320 113 Items[0].{WORN}", "a book in a chest": f"block 100 320 113 Items[1].{STORED}",
        "boots in a barrel": f"block 103 320 113 Items[0].{WORN}", "a book in a barrel": f"block 103 320 113 Items[1].{STORED}",
        "boots on a stand": f"entity @e[tag=sickos_stand,limit=1] ArmorItems[0].{WORN}"}
BOX = "101 320 119 105 323 123"   # leaves, with a fence of glass around and above them


def passed(server, test): return server.run(f"execute if {test}", r"Test (passed|failed)").group(1) == "passed"


def ready(server):
    end = time.monotonic() + 300
    while not all(passed(server, f"loaded {c}") for c in ("98 320 98", "133 320 126")):
        require(time.monotonic() < end, "the trees never loaded"); time.sleep(2)
    time.sleep(10)


def snow(server, when):
    gone = [(x, z, g, s) for x, z, g, s in CELLS if not server.block(f"{x} 321 {z}", s)]
    require(not gone, f"{when}: snow gone from {len(gone)} of {len(CELLS)}: {gone[:6]}")
    print(f"RESULT {when}: all {len(CELLS)} snow layers are there, on {len(GROUND) - 1} kinds of leaves and on stone", flush=True)


def gear(server, when, more={}):
    gone = [n for n, path in {**GEAR, **more}.items() if not passed(server, f"data {path}")]
    require(not gone, f"{when}: Leaf Walker is gone from {gone}")
    print(f"RESULT {when}: Leaf Walker is on {', '.join({**GEAR, **more})}", flush=True)


def animal(server, tag, when):
    require(passed(server, f"entity @e[tag={tag}]"), f"{when}: the {tag} is gone")
    health = float(server.run(f"data get entity @e[tag={tag},limit=1] Health", r"entity data: ([\d.]+)f").group(1))
    y = float(server.run(f"data get entity @e[tag={tag},limit=1] Pos[1]", r"entity data: ([\d.]+)d").group(1))
    print(f"RESULT {when}: {tag} at height {y:.2f}, health {health:g}", flush=True)
    return health, y


def dropped(server, tag, kind, when):
    """An animal let go above the leaves must come down through all four blocks of them, unharmed."""
    server.run(f'summon minecraft:{kind} 103.5 325 121.5 {{Tags:["{tag}"],PersistenceRequired:1b}}', r"Summoned new")
    end = time.monotonic() + 40
    while True:
        time.sleep(3); health, y = animal(server, tag, when)
        if y < 320.6: break
        require(time.monotonic() < end, f"{when}: the {tag} stays on top of the leaves")
    require(health > 0, f"{when}: the {tag} died")


def plant(root, logs):
    logs.mkdir(parents=True, exist_ok=True)
    def steps(server):
        ready(server)
        server.run("gamerule randomTickSpeed 0", r"is now set to")
        for area, block in (("98 319 98 133 319 126", "stone"), ("100 320 118 106 330 124", "glass"),
                            ("101 324 119 105 330 123", "air"), (BOX, "oak_leaves[persistent=true]")):
            server.run(f"fill {area} minecraft:{block}", r"Successfully filled")
        for x, z, ground, layer in CELLS:
            server.run(f"setblock {x} 320 {z} minecraft:{ground}", CHANGED)
            server.run(f"setblock {x} 321 {z} {layer}", CHANGED)
        for x, kind in ((100, "chest"), (103, "barrel")):
            server.run(f"setblock {x} 320 113 minecraft:{kind}{{Items:[{BOOTS % 'Slot:0b,'},{BOOK % 'Slot:1b,'}]}}", CHANGED)
        server.run(f'summon minecraft:armor_stand 106.5 320 113.5 {{Tags:["sickos_stand"],ArmorItems:[{BOOTS % ""},{{}},{{}},{{}}]}}',
                   r"Summoned new")
        dropped(server, "old_cow", "cow", "old pack")
        time.sleep(5); snow(server, "old pack"); gear(server, "old pack")
        server.run("save-all flush", r"Saved the game", 240)
    boot(root, "trees-old-pack", logs, steps)


def check(root, logs):
    logs.mkdir(parents=True, exist_ok=True)
    fresh = {"boots made with the new pack": f"entity @e[tag=sickos_stand,limit=1] ArmorItems[3].{WORN}"}
    def first(server):
        ready(server); snow(server, "new pack"); gear(server, "new pack"); animal(server, "old_cow", "new pack")
        for x, z, ground, _ in CELLS:   # the block beside, over and under each layer changes
            if ground != "stone":
                name = ground.split("[")[0]
                server.run(f"setblock {x} 320 {z} minecraft:{name}[persistent=true,distance=1]", r"Changed the block|Could not set")
            for p in (f"{x + 1} 321 {z}", f"{x} 322 {z}"):
                server.run(f"setblock {p} minecraft:glass", CHANGED); server.run(f"setblock {p} minecraft:air", CHANGED)
        time.sleep(8); snow(server, "new pack, after the blocks around it changed")
        server.run("item replace entity @e[tag=sickos_stand,limit=1] armor.head with "
                   'minecraft:diamond_boots[enchantments={levels:{"passablefoliage:leaf_walker":1}}]', r"Replaced a slot")
        gear(server, "new pack", fresh)
        dropped(server, "new_sheep", "sheep", "new pack")
        server.run("save-all flush", r"Saved the game", 240)
    def again(server):
        ready(server); snow(server, "after a restart"); gear(server, "after a restart", fresh)
        for tag in ("old_cow", "new_sheep"): animal(server, tag, "after a restart")
    boot(root, "trees-new-pack", logs, first)
    boot(root, "trees-new-pack-restart", logs, again)


if __name__ == "__main__":
    {"plant": plant, "check": check}[sys.argv[1]](*[Path(a).resolve() for a in sys.argv[2:]])
