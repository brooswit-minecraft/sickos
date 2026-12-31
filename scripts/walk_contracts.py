#!/usr/bin/env python3
"""THROWAWAY (never merge): a real client takes contracts at a real village and goes all the way on foot.

Keys and mouse only: W, S and Space to move, the mouse to look, real clicks to open, hit and hand over.
The test's own client mod only looks: it says where the player is and which way over the land is open.
From taking a job to its pay the server gets nothing but questions, and the client's own steps are counted:
one step longer than running allows, a new body, or a lost life ends the test. Only being put back by the server, onto the
player's own trail and with a refusal in the server's log for each, is not counted as a step.
"""
import argparse, hashlib, json, math, os, random, re, shutil, sys, time, uuid, zipfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import sickos_pack
from active_suite import SuiteError, require
from check_contracts import (BOUNTY, CANDIDATE, CIRCUIT, FIXTURE, LOCAL, OPTIONS, RACE, RULES, Client, active, ids, left, rows_of, rule, saved, say, tell, test)
from predict_village import next_village, place, race, region, ring, tour
from prove_sickos_world import CHANGED, boot, check_install, install

NEIGHBOR = "Neighbor delivery"
RULES[NEIGHBOR] = (6, 100, 20, 0, 0, 2, 25)
FOUND = "Found a trading post"
RULES[FOUND] = (14, 100, 12, 0, 0, 1, 25)
REGIONAL = "Regional delivery"
RULES[REGIONAL] = (12, 100, 20, 0, 0, 2, 25)
LONG = os.environ.get("LONG") == "1"     # rank 3: six short jobs, a long-distance race and a regional delivery, on the released pack as it is
NO_RACE = os.environ.get("NO_RACE") == "1"       # the race is walked and proven in an earlier run; go on with the regional delivery
RANK2 = os.environ.get("RANK2") == "1"           # with LONG: only three short jobs, then the delivery to a place of ring 2 that opens at rank 2
RING = 2 if RANK2 else 3
MANY = 4 if RANK2 else 7 if NO_RACE else 8       # all jobs of the long walk
MONSTERS = os.environ.get("MONSTERS") == "1"     # the two long ways with monsters on; the player defends itself
FOCUS = os.environ.get("FOCUS") == "1"   # only the founding, close by, with the restart
QUESTIONS = r"save-all$|data get |execute (positioned \S+ \S+ \S+ )?if |clear \w+ \S+ 0$|time query "


def middle(g): return tuple(v + 8 for v in place(*g))
def sea(server, x, z, known={}):
    """How far the sea is; 0 is in it. It asks the generator, no land is made."""
    if (x, z) not in known:
        m = server.run(f"execute positioned {x} 63 {z} run locate biome #minecraft:is_ocean", r"nearest .*?\((\d+) blocks away|(Could not find.*)", 180); known[x, z] = int(m.group(1)) if m.group(1) else 6400
    return known[x, z]
def dry_way(server, points):
    """No sea on the straight line: from each point on it one can go as far as the sea is away."""
    for a, b in zip(points, points[1:]):
        gone, all_ = 0, math.dist(a, b)
        while gone < all_:
            x, z = (round(p + (q - p) * gone / all_) for p, q in zip(a, b)); off = sea(server, x, z)
            if off < 64: say(f"the way {points} meets the sea near {x} {z}"); return False
            gone += max(48, off - 32)
    return True


class Quiet:
    """The server, but while a job is walked it only takes questions."""
    def __init__(self, server): self.server, self.walking = server, False
    def __getattr__(self, name):
        require(name != "process" or not self.walking, "a silent command during the journey")
        return getattr(self.server, name)
    def run(self, command, *more):
        require(not self.walking or re.match(QUESTIONS, command), f"a command during the journey: {command}")
        return self.server.run(command, *more)


class Walker(Client):
    held, turn, looked, fed = frozenset(), None, -9, -999

    def join(self):
        self.server.expect(rf"{self.name} joined the game", 900, f"{self.name} to join")
        ask = lambda: int(self.server.run(f"data get entity {self.name} playerGameType", r"entity data: (\d)").group(1))
        if ask() != 0:
            self.server.run(f"gamemode survival {self.name}", r"game mode"); require(ask() == 0, "not in survival")
        self.expect(rf"SICKOS DRAWN {self.name}", 300)
        self.window = self.xdo("search", "--onlyvisible", "--name", "Minecraft").split()[-1]
        self.xdo("windowfocus", "--sync", self.window); time.sleep(2)
        if self.screen(lambda s: True, "")["screen"] != "none": self.close()
        time.sleep(6)

    def request(self, words):
        self.ask(words); end = time.monotonic() + 15
        while (self.game / "probe-request").exists():
            require(time.monotonic() < end, "the client does not take requests"); time.sleep(.03)

    def state(self, after=-1):
        end = time.monotonic() + 20
        while True:
            try: seen = json.loads((self.game / "probe-state").read_text())
            except (FileNotFoundError, ValueError): seen = {"tick": -1}
            if seen["tick"] > after: return seen
            require(time.monotonic() < end, "the client stands still"); time.sleep(.03)

    def keys(self, *names):
        """Hold exactly these keys."""
        for key in self.held - set(names): self.xdo("keyup", key)
        for key in set(names) - self.held: self.xdo("keydown", key)
        self.held = frozenset(names)

    def learn_mouse(self):
        """How far does the view turn for a real mouse move? And how many pictures does this machine draw?"""
        was = self.state(); time.sleep(5); now = self.state(was["tick"]); say(f"the client draws {(now['frame'] - was['frame']) / 5:.0f} pictures and runs {(now['tick'] - was['tick']) / 5:.0f} ticks a second")
        self.keys(); self.xdo("mousemove_relative", "--", 5, 0); time.sleep(1); was = self.state(); self.xdo("mousemove_relative", "--", 100, 0); time.sleep(1.2)
        now = self.state(was["tick"] + 6); self.turn = (now["yaw"] - was["yaw"]) / 100
        say(f"100 dots of mouse turn the view by {self.turn * 100:.1f} degrees")
        require(.03 < self.turn < 1, "the mouse does not turn the player")

    def look(self, now, point, share=.85):
        """One mouse move toward a point, once the last one shows in the picture. Says how far off the view was."""
        dx, dy, dz = point[0] - now["at"][0], point[1] - now["eye"], point[2] - now["at"][2]
        yaw = (math.degrees(math.atan2(-dx, dz)) - now["yaw"] + 180) % 360 - 180
        pitch = -math.degrees(math.atan2(dy, math.hypot(dx, dz))) - now["pitch"]
        move = [max(-300, min(300, round(a * share / self.turn))) for a in (yaw, pitch)]
        if any(move) and now["frame"] >= self.looked + 3: self.xdo("mousemove_relative", "--", *move); self.looked = now["frame"]
        return yaw, pitch

    def rest(self):
        """Let go of the keys and wait until the player stands still."""
        self.keys(); was = now = self.state(); begun = time.monotonic(); self.drift = []
        while True:
            now = self.state(max(was["tick"] + 6, now["tick"])); self.alive(now)
            self.drift.append([*(round(v, 2) for v in now["at"]), now["frame"], round(time.monotonic() - begun, 1)])
            # a stream may carry it on; but a client that draws nothing hasn't read the keys yet either
            if time.monotonic() > begun + 10 and now["frame"] >= was["frame"] + 3 or time.monotonic() > begun + 60: return now
            if now["frame"] >= was["frame"] + 3 and math.dist(now["at"], was["at"]) < .02: return now
            if now["frame"] >= was["frame"] + 3: was = now

    def eat(self):
        """Eat like a player: food in the hand, eyes to the sky, the right button held; then wait until healed."""
        end = time.monotonic() + 150
        while (now := self.state())["food"] < 18 or now["health"] < 18:
            require(time.monotonic() < end, f"the player does not recover: {now}"); self.alive(now)
            if now["food"] >= 20: time.sleep(1); continue
            self.hold("cooked_beef")
            for _ in range(40):
                now = self.state(now["tick"]); self.look(now, (now["at"][0] + .5, now["eye"] + 3, now["at"][2]))
                if now["pitch"] < -60 and now["frame"] > self.looked + 3: break
            self.xdo("mousedown", 3); time.sleep(2.2); self.xdo("mouseup", 3); time.sleep(.3)
        self.xdo("key", 9); time.sleep(.3)

    def snack(self):
        """On a long way: hurt or hungry, the player stops, eats and rests a moment, then goes on. Nobody waits for it to be well again."""
        self.rest(); begun = time.monotonic()
        while (now := self.state())["food"] < 20 and time.monotonic() - begun < 25:
            self.alive(now)
            if self.threat(now): self.defend("while it stops to eat")
            self.hold("cooked_beef")
            for _ in range(40):
                now = self.state(now["tick"]); self.look(now, (now["at"][0] + .5, now["eye"] + 3, now["at"][2]))
                if now["pitch"] < -60 and now["frame"] > self.looked + 3: break
            self.xdo("mousedown", 3); time.sleep(2.2); self.xdo("mouseup", 3); time.sleep(.3)
        while (now := self.state())["health"] < 12 and now["food"] >= 18 and time.monotonic() - begun < 60:
            self.alive(now); time.sleep(.3)
            if self.threat(now): self.defend("while it rests")
        self.xdo("key", 9); time.sleep(.3); self.fed = time.monotonic()

    def threat(self, now):
        """The nearest monster that is almost here."""
        x, y, z = now["at"]; near = [(math.dist((x, z), (f[0], f[2])), who, f) for who, f in now.get("foes", {}).items() if abs(f[3] - y) < 2.5]
        return min(near, default=None) if MONSTERS and near and min(near)[0] < 4.5 else None

    def defend(self, what):
        """Like a player: turn to whatever comes close, hit it with the sword until it is dead or gone, and never chase it."""
        now = self.state(); first = now["health"]; hits = 0; last = 0; begun = quiet = time.monotonic(); self.keys(); self.hold("iron_sword"); met = set()
        while time.monotonic() - quiet < 1 and time.monotonic() - begun < 45:
            now = self.state(now["tick"]); self.alive(now); near = self.threat(now)
            if not near: self.keys(); continue
            quiet = time.monotonic(); off, who, spot = near; met.add(who); yaw, _ = self.look(now, spot[:3])
            self.keys(*(["w"] if off > 2.9 and abs(spot[3] - now["at"][1]) < 1.2 and abs(yaw) < 30 else []))
            if now["on"] in now["foes"] and time.monotonic() - last > .65: self.xdo("click", 1); hits += 1; last = time.monotonic()
        self.keys(); self.xdo("key", 9); time.sleep(.3); self.met = getattr(self, "met", 0) + len(met)
        say(f"{what}: {len(met)} monsters came close at {[round(v) for v in now['at']]}; {hits} sword strokes in {time.monotonic() - begun:.0f}s, health {first:.0f} before and {now['health']:.0f} after")

    def alive(self, now):
        require(now["health"] > 0 and now["bodies"] == 0, f"{self.name} died on the way: {now}")
        require(now["open"] == "none", f"a screen opened on the way: {now['open']}")

    def way(self, x, y, z, near, held=()):
        self.keys(); number = str(time.monotonic_ns()); self.request(" ".join([f"way {number} {x} {y} {z} {near}", *held]))
        end = time.monotonic() + 30
        while True:
            try: way = json.loads((self.game / "probe-way").read_text())
            except (FileNotFoundError, ValueError): way = {"id": ""}
            if way["id"] == number: return way
            require(time.monotonic() < end, "no way planned"); time.sleep(.05)

    def walk(self, where, near, what, minutes=6, settle=.8):
        """Walk to a place, or after somebody: `where` gives the goal anew for each stretch."""
        begun, stuck, plans, doors, ends, held = time.monotonic(), 0, 0, 0, [], []
        while True:
            goal = where(); now = self.state(); self.alive(now)
            if self.threat(now): self.defend(what); continue
            if LONG and (now["health"] < 11 or now["food"] < 9) and now["food"] < 20 and now["ground"] and not now["water"] and time.monotonic() - self.fed > 20:
                say(f"{what}: health {now['health']:.0f}, food {now['food']} at {[round(v) for v in now['at']]}: stops to eat"); self.snack(); continue
            off = math.hypot(goal[0] - now["at"][0], goal[2] - now["at"][2])
            if off <= near + .3 and (goal[1] < -900 or abs(goal[1] - now["at"][1]) <= 2.8):
                for _ in range(10):                                  # a jump is finished first, not let go of in the air
                    if now["ground"] or now["water"]: break
                    now = self.state(now["tick"])
                came = now["at"]; now = self.rest(); off = math.hypot(goal[0] - now["at"][0], goal[2] - now["at"][2])
                if off <= near + settle: return stuck
                stuck += 1; say(f"{what}: came to {[round(v, 2) for v in came]}, then moved without a key to {[round(v, 2) for v in now['at']]} by way of {self.drift}, against {str(now.get('against'))[:300]}"); continue
            state = f"{what}: at {[round(v, 1) for v in now['at']]}, goal {[round(v, 1) for v in goal]}, stuck {stuck}, plans {plans}, last ends {ends[-8:]}"
            if time.monotonic() - begun > minutes * 60 or stuck > 25 * (1 + LONG) or plans > 150 * (1 + 2 * LONG):
                self.keys(); self.picture(f"lost-{plans}"); require(False, f"the player never got there on foot; {state}")
            # like a player: moved off that spot again, it takes a place closer by
            way = self.way(*goal, max(1.3, near - .3 * min(stuck, 3)) if near > 1.3 else near, held); points = way["points"]; plans += 1; ends.append(f"{way['end']}:{len(points)} of {way['looked']}:{way['ms']}ms")
            if plans % 10 == 0: say(state)
            if len(points) < 2:
                stuck += 1; time.sleep(2)
                if stuck == 3: say(f"{state}; around the player: {way['around']}")
                continue
            # plan again after a stretch: more land is there by then, and people move
            last = len(points) - 1 if way["end"] == "goal" and len(points) < 30 else min(len(points) - 1, max(12, len(points) * 2 // 3))
            at, best, moved, tried, opened = 0, 0, time.monotonic(), 0, set()
            while at < last:
                now = self.state(now["tick"]); self.alive(now); x, y, z = now["at"]
                if now["ground"] and self.threat(now): break
                at = min(range(at, min(at + 5, len(points))), key=lambda i: math.hypot(points[i][0] - x, points[i][2] - z))
                if at > best: best, moved, tried = at, time.monotonic(), 0
                aim = points[min(at + (1 if math.hypot(points[at][0] - x, points[at][2] - z) > .7 else 2), len(points) - 1)]
                door = next((p for p in points[at:at + 3] if p[4] and tuple(p[:3]) not in opened), None)
                if door:
                    self.keys(); time.sleep(.3); block = f"{math.floor(door[0])} {math.floor(door[1] + .1)} {math.floor(door[2])}"
                    if self.click_on(lambda _: (door[0], door[1] + .9, door[2]), lambda on: on.split()[::2] == block.split()[::2], 3, 5): doors += 1
                    opened.add(tuple(door[:3])); time.sleep(.6); moved = time.monotonic(); continue
                yaw, _ = self.look(now, (aim[0], now["eye"] - .4, aim[2]))
                keys = {"w"} if abs(yaw) < 35 else set()
                waiting = time.monotonic() - moved
                if now["water"] or aim[1] - y > .6 or (waiting > 1.5 and int(waiting * 2) % 2): keys.add("space")
                if waiting > 4:       # like a player: a step back, then a step to one side, then look again
                    stuck += 1; say(f"held up at {[round(v, 2) for v in now['at']]} facing {now['yaw']:.0f}, wants {aim}, holds {sorted(self.held)}, crosshair {now['on']}, against {now.get('against')}")
                    if door is None: held = (held + [f"{math.floor(p[0])},{math.floor(p[1])},{math.floor(p[2])}" for p in points[at + 1:at + 3]])[-60:]
                    self.keys("s"); time.sleep(.4); self.keys("a" if stuck % 4 < 2 else "d"); time.sleep(.5); break
                self.keys(*keys)

    def click_on(self, point, wanted, button, seconds):
        """Look at something until the crosshair is on it, then one real click."""
        end = time.monotonic() + seconds; now = self.state()
        while time.monotonic() < end:
            spot = point(now)
            if spot:
                if wanted(now["on"]) and now["frame"] >= self.looked + 3: self.xdo("click", button); return True
                if wanted(now["on"]): now = self.state(now["tick"]); continue
                self.look(now, spot)
            now = self.state(now["tick"] + 2)
        return False

    def click_villager(self, who, seconds):
        """One real click on a villager. Tall grass can hide it from the crosshair: like a player, look at its head and its chest in turn, then cut that grass."""
        begun = time.monotonic(); at = lambda now: now["watched"].get(who)
        spot = lambda now: (lambda w: w and (w[0], w[1] + (.3, .75, 0.)[int((time.monotonic() - begun) / 2) % 3], w[2]))(at(now))
        if self.click_on(spot, lambda on: on == who, 3, seconds): return True
        now = self.state(); there, on = at(now), now["on"].split()
        say(f"no clear sight of the villager at {there and [round(v, 1) for v in there]}: the crosshair is on {now['on'] or 'nothing'}, player at {[round(v, 1) for v in now['at']]}")
        if there and len(on) == 3 and math.dist((int(on[0]) + .5, int(on[2]) + .5), (now["at"][0], now["at"][2])) < 3 and int(on[1]) >= math.floor(now["at"][1] + .1):
            self.xdo("click", 1); time.sleep(.5)
        return False

    def step_out(self, title):
        """The job is taken; from here on only keys and mouse."""
        self.request("start"); self.server.walking = True; self.logged = len(self.server.log); self.begun = time.monotonic(); self.title = title

    def arrived(self):
        now = self.state(); self.server.walking = False; self.keys()
        require(now["bodies"] == 0, "a new body on the way"); require(now["longest"] < 1.2, f"one step of {now['longest']:.2f} blocks: that is no walking")
        # The game's own guard: after a stall the server refuses the last steps and puts the player back. Never forward, and each one is in its log.
        refused = [line.strip()[-90:] for line in self.server.log[self.logged:] if re.search(rf"{self.name} moved (too quickly|wrongly)!", line)]
        require(now["setBacks"] <= len(refused), f"{now['setBacks']} jumps back, the server refused {len(refused)} steps")
        if refused: say(f"{self.title}: the server stalled and set the player back {now['setBacks']} times: {refused}")
        say(f"{self.title}: {now['walked']:.0f} blocks on foot in {time.monotonic() - self.begun:.0f}s, longest single step {now['longest']:.2f}, health {now['health']:.0f}, no command moved anybody")


def main():
    parser = argparse.ArgumentParser()
    for name in ("server", "work", "bootstrap", "installer"): parser.add_argument(f"--{name}", required=True, type=Path)
    a = parser.parse_args()
    root, work = a.server.resolve(), a.work.resolve(); logs = work / "logs"; logs.mkdir(parents=True)
    roster = sickos_pack.load_roster(); neoforge = roster["pack"]["versions"]["neoforge"]
    install(work / "client-Courier", a.bootstrap.resolve(), a.installer.resolve(), "client")
    check_install(roster, work / "client-Courier", "client")
    (work / "client-Courier/options.txt").write_text(OPTIONS.replace("maxFps:15", "maxFps:30").replace("guiScale:2", "guiScale:1")
        + "graphicsMode:0\nparticles:2\nrenderClouds:\"false\"\nao:false\nentityShadows:false\nmipmapLevels:0\nautoJump:true\nrawMouseInput:false\nmouseSensitivity:0.5\n")
    require(bool(CANDIDATE) != LONG, "a commit under review, or the released pack as it is")
    if CANDIDATE:
        for mods in (root / "mods", work / "client-Courier/mods"):
            pinned, = mods.glob("dynamiccontracts-*.jar"); pinned.unlink(); shutil.copy(CANDIDATE, mods / "dynamiccontracts-candidate.jar")
        say(f"Dynamic Contracts under review instead of the pinned release: {os.environ['CONTRACTS_COMMIT']}, sha256 "
            + hashlib.sha256(Path(CANDIDATE).read_bytes()).hexdigest())
    else:
        pinned = {hashlib.sha256(jar.read_bytes()).hexdigest(): jar.name for mods in (root / "mods", work / "client-Courier/mods") for jar in mods.glob("dynamiccontracts-*.jar")}
        require(len(pinned) == 1, f"not one and the same contracts file: {pinned}"); say(f"Sickos {roster['pack']['version']} as released, with its own pinned Dynamic Contracts: {pinned}")
    shutil.copytree(FIXTURE, work / "probe-Courier")
    settings = root / "server.properties"
    settings.write_text(re.sub(r"(?m)^difficulty=.*$", "difficulty=easy", settings.read_text()))
    (root / "user_jvm_args.txt").write_text("-Xmx5G\n")

    settled = {}
    def dispatcher(server, who, words):
        """What the server knows of one villager: its own id, where it is, its work, the board it remembers."""
        def ask(path):
            m = server.run(f"data get entity {who} {path}", r"has the following entity data: (.*)|(No entity was found|Found no elements matching.*)"); return m.group(1) or m.group(2)
        raw = ask("UUID"); require(raw.startswith("[I;"), f"{words}: the villager is not there: {raw}")
        ident = str(uuid.UUID(bytes=b"".join((int(v) & 0xffffffff).to_bytes(4, "big") for v in raw.strip("[]").removeprefix("I;").split(","))))
        now = {"id": ident, "at": [round(float(v.strip("d ")), 1) for v in ask("Pos").strip("[]").split(",")], "work": ask("VillagerData.profession").strip('"'),
               "board": ask('Brain.memories."minecraft:job_site".value.pos'), "xp": ask("Xp"), "health": ask("Health")}
        say(f"{words}: the dispatcher is {now}"); return now
    def standing(server, plain, x, z):
        """The one board of the new post, and its one dispatcher: nobody else lives there, so every villager within 64 blocks counts."""
        tops = [y for y in range(319, -64, -1) if plain.block(f"{x} {y} {z}", "dynamicvehicles:dispatch_board")]; require(len(tops) == 1, f"boards at the new post: {tops}"); y = tops[0]
        def many(more=""): return int(server.run(f"execute positioned {x} {y} {z} if entity @e[type=villager,distance=..64{more}]", r"Test (?:passed, count: (\d+)|failed)").group(1) or 0)
        every, at_work = many(), many(',nbt={VillagerData:{profession:"dynamicvehicles:dispatcher"}}')
        say(f"at the new post: boards at {tops}, villagers within 64 blocks: {every}, of these dispatchers: {at_work}")
        who = settled.get("id") or f"@e[type=villager,x={x},y={y},z={z},distance=..64,sort=nearest,limit=1]"
        now = dispatcher(server, who, "after the restart" if "id" in settled else "just founded")
        require(every == at_work == 1 and now["work"] == "dynamicvehicles:dispatcher", f"{every} villagers, {at_work} dispatchers at the new post")
        require(str([x, y, z]).strip("[]") in now["board"], f"the dispatcher's workplace is not the new board: {now['board']}")
        settled["id"] = now["id"]; return y

    # every sloped block of the pack, with its properties, to name exactly what stands somewhere
    with zipfile.ZipFile(next((root / "mods").glob("layeredslopes-0*.jar"))) as jar:
        sloped = {}
        for n in jar.namelist():
            if re.fullmatch(r"assets/dynamicterrain/blockstates/layered_\w+\.json", n):
                props = sloped.setdefault(f"dynamicterrain:{Path(n).stem}", {})
                for key in json.loads(jar.read(n)).get("variants", {}):
                    for pair in filter(None, key.split(",")): name, value = pair.split("="); props.setdefault(name, {})[value] = 1
    words = ("grass", "dirt", "sand", "terracotta", "stone", "snow", "podzol", "gravel")
    layers = sorted(sloped, key=lambda n: next((k for k, word in enumerate(words) if word in n), 99)); require(len(layers) > 20, "the sloped blocks are not known")
    kinds = [("air", "minecraft:air"), ("water", "minecraft:water"), ("leaves", "#minecraft:leaves"), ("snow", "minecraft:snow"), ("flower", "#minecraft:flowers"), ("plant", "#minecraft:replaceable")]
    ground = [(n, f"minecraft:{n}") for n in ("grass_block", "dirt", "coarse_dirt", "podzol", "stone", "sand", "red_sand", "gravel", "snow_block", "terracotta", "sandstone", "clay", "mycelium", "moss_block", "andesite", "diorite", "granite")]
    ground += [("some terracotta", "#minecraft:terracotta"), ("some log", "#minecraft:logs"), ("board", "dynamicvehicles:dispatch_board")]
    def cell(plain, x, y, z):
        """One block by name; a sloped one with every property."""
        at = f"{x} {y} {z}"; name, block = next(((n, b) for n, b in kinds + ground + [(n, n) for n in layers] if plain.block(at, b)), ("other", None))
        props = {"layers": map(str, range(1, 9))} if name == "snow" else sloped.get(name, {})
        found = {k: next((v for v in values if plain.block(at, f"{block}[{k}={v}]")), "?") for k, values in props.items()}
        return name + (f"[{','.join(f'{k}={v}' for k, v in found.items())}]" if found else "")
    def site(plain, x, z):
        """The land at one column, from two above its highest block down to three below it."""
        top = next(y for y in range(319, -64, -1) if not plain.block(f"{x} {y} {z}", "minecraft:air")); return {y: cell(plain, x, y, z) for y in range(top + 2, top - 4, -1)}

    def day(plain):
        server = Quiet(plain)
        over = lambda x, z: f"positioned {x + .5} 0 {z + .5} positioned over motion_blocking_no_leaves"
        dirt = lambda x, z: any(test(server, f"{over(x, z)} if block ~ ~-1 ~ {b}") for b in ("#minecraft:dirt", "minecraft:dirt_path", "#minecraft:sand"))
        def column(x, z):
            """The four cells from the board's cell up, by name."""
            seen = lambda up, block: test(server, f"positioned {x} 0 {z} positioned over motion_blocking_no_leaves if block ~ ~{up} ~ {block}")
            return [next((n for n, b in kinds + [(n, n) for n in layers] if seen(up, b)), "other") for up in range(4)]
        old = lambda what: what[0] in ("air", "water") and what[1:3] == ["air", "air"]     # the release: air or water, two of air above it
        def new(what):                                                                    # the fix: from the top of a layer, plants give way
            what = what[1:] if what[0].startswith("dynamicterrain:") else what
            return what[0] in ("air", "water", "plant", "flower", "snow") and all(n in ("air", "plant", "flower", "snow") for n in what[1:3])
        far = lambda a, b: math.dist(place(*a), place(*b))
        if FOCUS:
            # SETUP BY COMMAND, all of it before any job is taken: the board is put on open ground of the next region, close to the one founding
            # place where run 51900056891 founded on a ten-layer slope, and one villager stands by for the three short jobs that rank 2 needs.
            home, spot = (1, 0), tuple(v + 8 for v in place(0, 0)); require(spot == (408, 376), f"another world: {spot}")
            server.run("forceload add 536 296 664 456", r"Marked ", 120); server.run(f"forceload add {spot[0] - 24} {spot[1] - 24} {spot[0] + 24} {spot[1] + 24}", r"Marked ", 120); end = time.monotonic() + 600
            for x, z in [(x, z) for x in range(536, 665, 16) for z in range(296, 457, 16)] + [spot]:
                while not test(server, f"if loaded {x} 0 {z}"): require(time.monotonic() < end, "no land"); time.sleep(.5)
            land, same = {}, time.monotonic()
            while time.monotonic() < min(same + 60, end):
                now = {(0, 0): column(*spot)}
                if now != land: land, same = now, time.monotonic()
                time.sleep(5)
            say(f"founding place {spot[0]} {spot[1]}, land at rest: {land[0, 0]}: release {'founds' if old(land[0, 0]) else 'STUCK'}, fix {'founds' if new(land[0, 0]) else 'STUCK'}")
            spots = sorted(((x, z) for x in range(552, 649, 8) for z in range(312, 441, 8)), key=lambda s: math.dist(s, spot))
            board = next(((x, z) for x, z in spots if all(dirt(x + i, z + j) for i, j in ((0, 0), (1, 0), (0, 1), (-1, 0), (0, -1), (6, 0), (20, 0)))), None)
            require(board, "no open ground for the board"); bx, bz = board; say(f"SETUP: the board stands at {bx} {bz}, {math.dist(board, spot):.0f} blocks from the founding place")
            server.run(f"execute {over(bx + 20, bz)} run summon minecraft:villager ~ ~ ~ {{NoAI:1b,PersistenceRequired:1b}}", r"Summoned")
        else:
            def village_at(one):
                """Does a village really stand on the one place of this region where it may? Only its start is worked out, no land is made."""
                x, z = place(*one)
                m = server.run(f"execute positioned {x} 64 {z} run locate structure #minecraft:village", r"nearest .*?\((\S+)\) is at \[(-?\d+), ~, (-?\d+)\] \((\d+) blocks|(Could not find.*)", 180)
                return not m.group(5) and (int(m.group(2)), int(m.group(3))) == (x, z) and m.group(1)
            found = server.run("locate structure #minecraft:village", r"nearest .*?\((\S+)\) is at \[(-?\d+), ~, (-?\d+)\] \((\d+) blocks|(Could not find.*)", 180)
            require(not found.group(5), "no village near"); home = region(int(found.group(2)), int(found.group(3)))
            require(place(*home) == (int(found.group(2)), int(found.group(3))), "the test's arithmetic does not fit this world")
            say(f"the nearest natural village: {found.group(1)}, {found.group(4)} blocks from the start")
            around = [(home[0] + i, home[1] + j) for i in range(-3, 4) for j in range(-3, 4)]; real = {one: kind for one in around if (kind := village_at(one))}
            say(f"of {len(around)} places where a village may stand, {len(real)} hold one: { {place(*k): v for k, v in real.items()} }")
            near = lambda one: [o for o in around if max(abs(o[0] - one[0]), abs(o[1] - one[1])) == 1]
            inner = [one for one in real if len(near(one)) == 8]
            say(f"next-village jobs from the {len(inner)} villages in the middle: {sum(o in real for one in inner for o in near(one))} of {8 * len(inner)} possible goals hold a village")
            reach = lambda one: [o for o in near(one) if o in real and far(one, o) < 1100]
            if LONG:
                # SETUP: the start is the village with the shortest dry way: the job of this rank goes out as many regions as the rank, wherever that is.
                wants = 1 if RANK2 else 2
                ways = []
                for one in real:
                    goals = []
                    for g in ring(*place(*one), RING):
                        if sea(server, *middle(g)): goals.append(g)
                        if len(goals) == wants: break
                    if len(goals) == wants: ways.append((sum(far(*pair) for pair in zip([one, *goals], goals)), one, goals))
                ways.sort(); say(f"ways to ring {RING} from {len(ways)} villages: {[(round(d), place(*one), *map(middle, goals)) for d, one, goals in ways[:8]]}")
                home = next((one for d, one, goals in ways if d < 6500 and dry_way(server, [middle(one), *map(middle, goals)])), None); require(home, "no way without a sea in between")
            elif not reach(home): home = min((one for one in inner if reach(one)), key=lambda one: min(far(one, o) for o in reach(one)), default=None)
            require(home, "no two villages near each other"); vx, vz = place(*home)
            say(f"the journeys start in the village at {vx} {vz}, {real[home]}; next villages within reach: {[(place(*o), round(far(home, o))) for o in reach(home)]}")
            server.run(f"forceload add {vx - 40} {vz - 40} {vx + 40} {vz + 40}", r"Marked ", 120)
            end = time.monotonic() + 300
            for cx in range(vx - 40, vx + 41, 16):
                for cz in range(vz - 40, vz + 41, 16):
                    while not test(server, f"if loaded {cx} 0 {cz}"): require(time.monotonic() < end, "no land"); time.sleep(1)
            # open, natural ground for the board, the one block a player would craft and bring; and for the player's first steps
            spots = [(x, z) for r in range(4, 33, 4) for x, z in ((vx + r, vz), (vx, vz + r), (vx - r, vz), (vx, vz - r), (vx + r, vz + r), (vx - r, vz - r))]
            board = next(((x, z) for x, z in spots if dirt(x, z) and dirt(x + 1, z) and dirt(x, z + 1) and dirt(x + 6, z)), None)
            require(board, "no open ground in the village"); bx, bz = board
            # The founding job puts its board on one fixed column. What stands there, on the places without a village, in this pack's own land?
            # The land is smoothed a while after it is made, so each column is read twice: at once, and when nothing changed for a minute.
            # All 29 places were read in run 51890975458 (the release founds on 11, the fix on 29); here only those within a walk's reach.
            spot = {one: tuple(v + 8 for v in place(*one)) for one in around if one not in real and far(home, one) < 1100 and not LONG}
            for x, z in spot.values():
                server.run(f"forceload add {x} {z}", r"Marked ", 120); end = time.monotonic() + 120
                while not test(server, f"if loaded {x} 0 {z}"): require(time.monotonic() < end, f"no land at {x} {z}"); time.sleep(.3)
                say(f"founding place {x} {z}, land just made: {column(x, z)}")
            land, same = {}, time.monotonic(); end = same + 600
            while spot and time.monotonic() < min(same + 60, end):
                now = {one: column(*spot[one]) for one in spot}
                if now != land: land, same = now, time.monotonic()
                time.sleep(5)
            for one, (x, z) in spot.items(): say(f"founding place {x} {z}, land at rest: {land[one]}: release {'founds' if old(land[one]) else 'STUCK'}, fix {'founds' if new(land[one]) else 'STUCK'}")
            say(f"of {len(land)} places without a village the release can found on {sum(map(old, land.values()))}, the fix on {sum(map(new, land.values()))}")
            server.run("forceload remove all", r"Unmarked|No force loaded|no longer"); server.run(f"forceload add {vx - 40} {vz - 40} {vx + 40} {vz + 40}", r"Marked ", 120)
        put = lambda: server.run(f"execute {over(bx, bz)} run setblock ~ ~ ~ dynamicvehicles:dispatch_board", CHANGED); put()
        server.run("time set 1000", r"Set the time"); tell(server, "weather clear")
        with Walker(server, work, "Courier", neoforge, logs / "client-1-Courier.log", 91) as one:
            one.join()
            # the first steps must start on open land, not in a pen or a walled yard: the player looks for itself
            for n, (sx, sz) in enumerate((x, z) for r in (4, 6, 9, 12) for x, z in ((bx + r, bz), (bx, bz + r), (bx - r, bz), (bx, bz - r), (bx + r, bz + r), (bx - r, bz - r), (bx + r, bz - r), (bx - r, bz + r))):
                server.run(f"execute {over(sx, sz)} run tp Courier ~ ~ ~", r"Teleported"); time.sleep(3 if n else 14)
                there, away = one.way(bx + .5, -999, bz + .5, 2.2), one.way(bx + 5000, -999, bz, 1)
                say(f"start {sx} {sz}: to the board {there['end']} in {len(there['points'])} steps, open land {away['end']}, {away['looked']} places seen; around: {there['around']}")
                if there["end"] == "goal" and away["end"] == "edge": break
            else: one.picture("no-start"); require(False, "no open start near the board")
            for part, item in (("head", "iron_helmet"), ("chest", "iron_chestplate"), ("legs", "iron_leggings"), ("feet", "iron_boots")):
                server.run(f"item replace entity Courier armor.{part} with minecraft:{item}", r"Replaced")
            server.run("give Courier minecraft:iron_sword", r"Gave"); server.run("give Courier minecraft:cooked_beef 32", r"Gave")
            server.run("forceload remove all", r"Unmarked|No force loaded|no longer")   # from here the player loads its own land
            by = next(y for y in range(319, -64, -1) if plain.block(f"{bx} {y} {bz}", "dynamicvehicles:dispatch_board"))
            one.request("start"); one.learn_mouse(); one.xdo("key", 9)   # count from here; an empty hand
            # A board can stand sunk beside a tall layer that hides its side: then a player looks at the top that shows, so both are tried in turn.
            board_sight = lambda _: (bx + .5, by + (.5 if int(time.monotonic() / 3) % 2 else 1.), bz + .5)
            def to_board(minutes=6):
                """Up to the board, and one real click on it: whoever has it under the crosshair is close enough, as in the game."""
                for n in range(6):
                    one.walk(lambda: (bx + .5, by, bz + .5), 2.2, "to the board", minutes, settle=1.8)
                    if one.click_on(board_sight, lambda on: on == f"{bx} {by} {bz}", 3, 18 if n == 5 else 7): return
                one.picture("no-board"); require(False, f"never looked at the board: {one.state()}")
            def at_board(answer, what, minutes=6):
                """One click on the board and its answer. In run 52356413159 one click had none, neither a screen nor a word in the chat; the cause is not
                known. A player clicks again. Each such click is told with all that is known then, so that it is never hidden."""
                for n in range(3):
                    to_board(minutes); shown = len(re.findall("SICKOS SCREEN", one.text())); now = one.state()
                    try: return answer()
                    except SuiteError as error:
                        chat = [l.split("[CHAT]")[1][:120] for l in one.text().splitlines() if "[CHAT]" in l][-3:]
                        say(f"UNANSWERED CLICK {n + 1} on the board: {what}; just after it: {now}; now: {one.state()}; {len(re.findall('SICKOS SCREEN', one.text())) - shown} screens since; the last chat: {chat}")
                        one.picture(f"unanswered-{int(time.monotonic())}")
                        if n == 2: raise error
                        one.request("start")
            menu = lambda: one.screen(lambda s: "rows" in s and s["title"] == "Dispatcher Contracts", "no contracts screen")
            # A board draws its own random id when it is first opened, and with it its jobs. A job may name a place without a village;
            # that is counted above and cannot be finished by anybody. So before any job is taken, new boards are put here until one offers a real one.
            def new_board(job, good):
                """New boards on the same spot, until one offers this job to a place where it can be done."""
                boards = 0
                while True:
                    to_board()
                    one.screen(lambda s: "rows" in s and s["title"] == "Dispatcher Contracts", "no contracts screen"); one.close(); boards += 1
                    ident = [int(v) for v in server.run(f"data get block {bx} {by} {bz} BoardId", r"block data: \[I; (.*?)\]").group(1).split(",")]
                    now = int(server.run("time query gametime", r"The time is (\d+)").group(1))   # offers change every 24000 ticks of the world
                    goals = [next_village(ident, bx, bz, d, job=job) for d in sorted({now // 24000, (now + 14000) // 24000})]
                    if all(good(g) for g in goals): break
                    require(boards < 250, f"no board offers a usable {job}"); server.run(f"setblock {bx} {by} {bz} air", CHANGED); put(); time.sleep(.5)
                say(f"board {boards} offers {job} to a usable place for as long as these journeys take: {[place(*g) for g in goals]}"); return goals
            if LONG: to_board(); one.screen(lambda s: "rows" in s and s["title"] == "Dispatcher Contracts", "no contracts screen"); one.close()   # it draws its id
            else: new_board("local_courier", lambda g: True)
            one.request("start"); one.picture("village")
            say(f"Courier stands {'at the board' if FOCUS else 'in the village'} in iron armor, with an iron sword and no effects; the board is at {bx} {by} {bz}")

            def take(title):
                # Back to the board first. In run 52358331082 the last villager had stood in the village's stream, and the player drowned while it stood there to eat.
                one.walk(lambda: (bx + .5, by, bz + .5), 2.2, "back to the board", settle=1.8); require(not one.state()["water"], "the board's place is under water")
                one.eat(); server.run("time set 1000", r"Set the time")  # a new morning, before the job
                for look in range(3):      # a place whose land isn't told yet comes with a later opening
                    one.request("start")
                    if title in rows_of(at_board(menu, "the offers")): break
                    say(f"no {title} at opening {look + 1}"); one.close(); time.sleep(15)
                try: seen = one.screen(lambda s: "rows" in s and s["title"] == "Dispatcher Contracts", "no contracts screen")
                except SuiteError as error: raise SuiteError(f"{error}; the player: {one.state()}") from None
                say(f"the board offers: {[(r['title'], round(r['distance']), r['reward']) for r in seen['rows']]}")
                rows = rows_of(seen); require(title in rows, f"no {title} on the board")
                require(len(rows) <= (seen["height"] - 56) // 40, "the offer list needs scrolling")
                x, panel = left(seen); had = one.emeralds()
                one.press(seen, x + panel / 2, 44 + 40 * rows.index(title) + 19)
                one.expect(rf"\[CHAT\].*Accepted: {title}"); one.screen(lambda s: s["screen"] == "none", "the offers stayed open"); time.sleep(.5)
                one.step_out(title); job = active(server, root, "Courier", flush=False)
                require(job and job["title"] == title, "the job was not saved"); return job, had

            def paid(job, had, seconds=15):
                line = one.expect(rf"\[CHAT\].*Contract complete: {job['title']}.*score (\d+)", seconds)
                one.expect(r"\[CHAT\].*Reward: (\d+) emeralds"); one.arrived(); time.sleep(1)
                now = saved(server, root, flush=False); score, = [s for s in now["Scores"] if s["instance"] == job["id"]]
                want, pay = rule(job, score); got = one.emeralds() - had
                say(f"{job['title']} finished on foot at rank {job['acceptedRank']}: score {score['score']} (by the rule {want}), received {got} (by the rule {pay}), "
                    f"{job['plannedDistance']:.0f} blocks planned, {score['elapsedTicks'] / 20:.0f}s of {(job['deadlineTick'] - job['acceptedTick']) // 20}s")
                require(score["score"] == want == int(line.group(1)) and got == pay == job["reward"], "wrong score or pay")
                require(not [i for i in now["Active"] if i["player"] == ids(server, "Courier")], "the finished job is still open")

            def give(somebody, what, done=r"Contract complete"):
                """After a villager, as long as it takes to stand before it and hand the parcel over."""
                one.request(f"watch {somebody}")
                def where():
                    seen = one.state()["watched"].get(somebody)
                    if seen: return seen[0], seen[3], seen[2]
                    pos = server.run(f"data get entity {somebody} Pos", r"entity data: \[(\S+)d, (\S+)d, (\S+)d\]|(No entity)")
                    require(not pos.group(4), "the villager is gone"); return tuple(float(pos.group(n)) for n in (1, 2, 3))
                for _ in range(12):
                    one.walk(where, 1.9, what)
                    if one.click_villager(somebody, 6):
                        for _ in range(8):
                            time.sleep(.5)
                            if re.search(done, one.text()[one.read:]): return
                require(False, "the villager never answered")

            # The circuit, the bounty and the next-village delivery were walked in run 51884887098 (commit 2d3b6df); they are not repeated.
            # The founding job needs rank 2: three finished jobs.
            for _ in range(6 if LONG and not RANK2 else 3):
                job, had = take(LOCAL); at_board(lambda: one.expect(r"\[CHAT\].*Deliver parcel to marked villager"), "the parcel")
                require(one.count("minecraft:paper") == 1, "not exactly one parcel"); one.hold("paper")
                give(job["steps"][1]["target"]["participant"], "to the villager"); paid(job, had); one.xdo("key", 9); one.picture("villager")

            if LONG: return far_jobs(server, one, board=(bx, by, bz), home=home, real=real, to_board=to_board, take=take, paid=paid, give=give)

            # ---- a new trading post where no village stands, rank 2; the logs are given before the job is taken, a player would cut them
            near_by = [g for g in land if far(home, g) < 1100 and new(land[g])]; hard = [g for g in near_by if not old(land[g])]
            say(f"founding places within reach: {[place(*g) for g in near_by]}, of these stuck in the release: {[place(*g) for g in hard]}")
            goals = new_board("supply_post", lambda g: g in (hard or near_by))
            server.run("give Courier minecraft:oak_log 64", r"Gave"); job, had = take(FOUND); one.xdo("key", 9)
            t = job["steps"][0]["target"]; require(region(t["x"], t["z"]) in goals, f"another goal than predicted: {t}")
            say(f"the new post: {t['x']} {t['z']}, wants {job['steps'][1]['step']['count']} logs"); spot_at = lambda: (t["x"] + .5, -999, t["z"] + .5)
            one.walk(spot_at, 22, "to the edge of the new post", 25); before = site(plain, t["x"], t["z"]); waits = active(server, root, "Courier", flush=False)
            require(waits["cursor"] == 0 and one.count("minecraft:oak_log") == 64, "the job went on before the player arrived")
            say(f"the site just before the arrival, player at {one.state()['at']}, 64 logs in hand, the first step still open: {before}"); one.walk(spot_at, 6, "to the new post", 5)
            try: paid(job, had, 30)
            except SuiteError as error:
                now = active(server, root, "Courier", flush=False); at = one.state()["at"]
                raise SuiteError(f"{error}; step {now and now['cursor']}, player at {at}, logs left {one.count('minecraft:oak_log')}, the board's column {column(t['x'], t['z'])}") from None
            one.picture("founded"); require(one.count("minecraft:oak_log") == 0, "logs left over")
            settled.update(x=t["x"], z=t["z"], y=standing(server, plain, t["x"], t["z"])); y = settled["y"]
            after = {at: cell(plain, t["x"], at, t["z"]) for at in sorted({*before, *range(y - 2, y + 3)}, reverse=True)}
            say(f"the site after the founding, board at {t['x']} {y} {t['z']}: {after}")
            require(all(after[at] == was for at, was in before.items() if at < y), "the ground under the board changed")
            require(after[y] == "board" and after[y + 1] == after[y + 2] == "air", "no room for the dispatcher")
            require(before.get(y, "air").split("[")[0] in ("air", "plant", "flower", "snow"), "the board replaced a real block")
            say(f"the board replaced {before.get(y, 'air')} and stands on {after[y - 1]}, unchanged; the release looked at {land[region(t['x'], t['z'])]} and {'would have founded' if old(land[region(t['x'], t['z'])]) else 'would have been stuck'}")
            # The arrival counts from 16 blocks off, here down in a river. Nobody leaves the game under water: up to the new post first.
            one.walk(lambda: (t["x"] + .5, y, t["z"] + .5), 2.5, "up to the new post", 5); now = one.state(); require(not now["water"], f"still in the water: {now['at']}")
            one.picture("at-post"); settled["owned"] = one.emeralds()
            now = saved(server, root, flush=False); require(len(now["Completed"]) == len(now["Scores"]) == 4, "not four jobs, one score each")
            say("four jobs from the board to the pay, all on foot, one score and one pay each")
            one.quit()

    def far_jobs(server, one, board, home, real, to_board, take, paid, give):
        """Rank 3. SETUP BY COMMAND, before each job is taken and never during one: the board gets an id whose jobs of the day are a race short enough
        for a walk, and a regional delivery between two villages that stand. Ids are random in the game; here one is looked for among random ones."""
        bx, by, bz = board; start = (bx, bz); dice = random.Random(3)
        def draw(what, good):
            while True:
                now = int(server.run("time query gametime", r"The time is (\d+)").group(1)); left_ = 24000 - now % 24000
                if left_ > 5000: break
                say(f"the offers change in {left_ // 20}s: waits for the new day"); time.sleep(left_ / 20 + 5)
            for tries in range(1, 5_000_000):
                ident = [dice.getrandbits(32) - (1 << 31) for _ in range(4)]; goals = what(ident, bx, bz, now // 24000)
                if good(goals): break
            else: require(False, "no such board")
            server.run(f"data merge block {bx} {by} {bz} {{BoardId:[I;{','.join(map(str, ident))}]}}", r"Modified block data")
            say(f"SETUP: the board's id is number {tries} of random ones: {ident}, it offers {goals}"); return goals
        server.run("gamerule doDaylightCycle false", r"is now set to"); server.run("gamerule doWeatherCycle false", r"is now set to")
        say("SETUP: the sun and the weather stand still, so that both long ways are walked by day; the jobs' own clock is the world's and runs on")
        # A spider in a dark gorge once killed the player here while it ate. MONSTERS OFF is said wherever the result is: it proves nothing about a race among monsters.
        mode = "monsters-on" if MONSTERS else "monsters-off"
        if MONSTERS: say("SETUP: easy difficulty with monsters on both long ways; the player defends itself with its sword")
        else: server.run("difficulty peaceful", r"The difficulty has been set to"); say("SETUP (monsters-off): no monsters on the two long ways; falls, water and the land stay as they are")

        # ---- the race: four checkpoints of the day, the last one is the finish
        if RANK2: return ring_two(server, one, bx, bz, real, to_board, take, paid, give, mode)
        if not NO_RACE:
            def dry(spots):
                """No checkpoint in the sea or beside it."""
                for x, z in spots:
                    m = server.run(f"execute positioned {x} 63 {z} run locate biome #minecraft:is_ocean", r"nearest .*?\((\d+) blocks away|(Could not find.*)", 180)
                    if m.group(1) and int(m.group(1)) < 96: say(f"checkpoint {x} {z} is {m.group(1)} blocks from the sea: another board"); return False
                return True
            fits = lambda p: 1700 <= tour([start, *p]) <= 2500 and math.dist(p[3], start) < 700 and dry(p)
            spots = draw(race, fits); job, had = take(RACE); steps = [s["target"] for s in job["steps"][:4]]
            require([(t["x"], t["z"]) for t in steps] == spots, f"other checkpoints than predicted: {steps}")
            say(f"the race: {job['plannedDistance']:.0f} blocks over four checkpoints, 30 minutes: {spots}")
            for n, t in enumerate(steps):
                begun = time.monotonic(); one.walk(lambda: (t["x"] + .5, -999, t["z"] + .5), 9, f"checkpoint {n + 1}", 28)
                if n < 3: one.expect(rf"\[CHAT\].*Long-distance race . Checkpoint {n + 2}", 10); now = one.state(); say(f"checkpoint {n + 1} counted after {time.monotonic() - begun:.0f}s, health {now['health']:.0f}, food {now['food']}")
                if n == 1: one.picture("race-half")
            paid(job, had); one.picture("race-done"); say(f"RACE DONE, {mode}, {getattr(one, 'met', 0)} monsters met"); say("back to the board, no job open"); one.snack(); to_board(20)
            one.screen(lambda s: "rows" in s and s["title"] == "Dispatcher Contracts", "no contracts screen"); one.close()   # that click opened the offers; the next one needs a free crosshair

        # ---- a parcel from one place of ring 3 to the next, by John's rule: whether anybody lives there is only seen on arrival
        order = ring(bx, bz, 3); off = {g: sea(server, *middle(g)) for g in order}; say(f"ring 3 of this region, in its order, and how far the sea is from each place: {[(*middle(g), d) for g, d in off.items()]}")
        job, had = take(REGIONAL)
        a, b = job["steps"][0]["target"], job["steps"][2]["target"]; first, second = (region(t["x"], t["z"]) for t in (a, b))
        require(all((t["x"], t["z"]) == middle(g) and g in order for t, g in ((a, first), (b, second))), f"no places of ring 3: {a} {b}")
        n, m = order.index(first), order.index(second); require(n < m, "the parcel's two places are not in the rule's order")
        passed = {middle(g): off[g] for g in order[:m] if g != first}; require(all(d < 64 for d in passed.values()), f"dry places were passed over: {passed}")
        require(one.count("minecraft:paper") == 0, "a parcel before the pickup")
        say(f"the delivery: {job['plannedDistance']:.0f} blocks, from {a['x']} {a['z']} ({real.get(first, 'no village known')}) to {b['x']} {b['z']} ({real.get(second, 'no village known')}); numbers {n + 1} and {m + 1} of the ring's {len(order)}, passed over in the sea: {passed}")
        def somebody(step):
            who, end = None, time.monotonic() + 180
            while not who and time.monotonic() < end: time.sleep(2); now = active(server, root, "Courier", flush=False); who = now["cursor"] == step and now["steps"][step]["target"].get("participant")
            require(who, f"nobody in this village for step {step + 1}"); return who
        one.walk(lambda: (a["x"] + .5, -999, a["z"] + .5), 40, "to the pickup village", 50); one.expect(r"\[CHAT\].*Collect parcel locally", 20); one.picture("pickup-village")
        give(somebody(1), "to the villager with the parcel", r"Travel to destination village"); time.sleep(1)
        require(one.count("minecraft:paper") == 1, "not exactly one parcel"); say("the parcel is in the bag"); one.snack()
        one.walk(lambda: (b["x"] + .5, -999, b["z"] + .5), 40, "to the destination village", 60); one.expect(r"\[CHAT\].*Deliver parcel locally", 20); one.picture("destination-village")
        require(one.count("minecraft:paper") == 1, "the parcel was lost on the way"); who = somebody(3); one.hold("paper"); give(who, "to the villager who waits for it"); paid(job, had)
        require(one.count("minecraft:paper") == 0, "the parcel is still in the bag"); one.picture("regional-done"); settled["owned"] = one.emeralds()
        now = saved(server, root, flush=False); require(len(now["Completed"]) == len(now["Scores"]) == MANY and not now["Active"], f"not {MANY} jobs, one score each")
        say(f"{MANY} jobs from the board to the pay, all on foot, one score and one pay each; the long ones {mode}, {getattr(one, 'met', 0)} monsters met"); one.quit()

    def ring_two(server, one, bx, bz, real, to_board, take, paid, give, mode):
        """Rank 2, by John's rule: exactly ring 2, the first place of its order that is not in the sea. Whether anybody lives there is only seen on arrival."""
        now = saved(server, root, flush=False); ranks = [j["acceptedRank"] for j in now["Completed"]]; require(ranks == [1, 1, 1], f"the three short jobs were taken at ranks {ranks}")
        order = ring(bx, bz, 2); require(len(order) == 16, f"ring 2 has {len(order)} places"); off = {g: sea(server, *middle(g)) for g in order}
        say(f"ring 2 of this region, in its order, and how far the sea is from each place: {[(*middle(g), d) for g, d in off.items()]}")
        job, had = take(NEIGHBOR); require(job["acceptedRank"] == 2, f"taken at rank {job['acceptedRank']}"); t = job["steps"][1]["target"]; goal = region(t["x"], t["z"])
        require(goal in order and (t["x"], t["z"]) == middle(goal), f"no place of ring 2: {t}"); n = order.index(goal); passed = {middle(g): off[g] for g in order[:n]}
        require(all(d < 64 for d in passed.values()), f"dry places were passed over: {passed}"); require(one.count("minecraft:paper") == 0, "a parcel before the pickup")
        say(f"the delivery: {job['plannedDistance']:.0f} blocks, to {t['x']} {t['z']} ({real.get(goal, 'no village known')}); number {n + 1} of the ring's 16, passed over in the sea: {passed}")
        to_board(); one.expect(r"\[CHAT\].*Travel to the village location", 15); require(one.count("minecraft:paper") == 1, "not exactly one parcel"); say("the parcel is in the bag"); one.snack()
        one.walk(lambda: (t["x"] + .5, -999, t["z"] + .5), 40, "to the destination village", 50); one.expect(r"\[CHAT\].*Deliver parcel to a local villager", 20); one.picture("destination-village")
        require(one.count("minecraft:paper") == 1, "the parcel was lost on the way"); who, end = None, time.monotonic() + 180
        while not who and time.monotonic() < end: time.sleep(2); now = active(server, root, "Courier", flush=False); who = now["cursor"] == 2 and now["steps"][2]["target"].get("participant")
        require(who, "nobody in this village takes the parcel"); one.hold("paper"); give(who, "to the villager who waits for it"); paid(job, had)
        require(one.count("minecraft:paper") == 0, "the parcel is still in the bag"); one.picture("ring-two-done"); settled["owned"] = one.emeralds()
        now = saved(server, root, flush=False); require(len(now["Completed"]) == len(now["Scores"]) == MANY and not now["Active"], f"not {MANY} jobs, one score each")
        settled["records"] = sorted((s["instance"], s["score"]) for s in now["Scores"])
        say(f"{MANY} jobs from the board to the pay, all on foot, one score and one pay each; the long one {mode}, {getattr(one, 'met', 0)} monsters met"); one.quit()

    boot(root, "contracts-w", logs, day)

    def still(plain):
        """After a restart nothing is open, and nothing is paid twice."""
        with Walker(plain, work, "Courier", neoforge, logs / "client-2-Courier.log", 91) as one:
            one.join(); time.sleep(20); now = saved(plain, root, flush=False)
            require(len(now["Completed"]) == len(now["Scores"]) == MANY and not now["Active"], "the restart changed the jobs"); require(one.emeralds() == settled["owned"], "the restart changed the pay")
            require("records" not in settled or settled["records"] == sorted((s["instance"], s["score"]) for s in now["Scores"]), "the restart changed the scores")
            say(f"after a restart: {MANY} jobs, {MANY} scores, none open, {settled['owned']} emeralds as before"); one.quit()
    if LONG: boot(root, "contracts-x", logs, still); say("walked contracts: everything above held"); return

    def again(plain):
        """After a restart the player comes back to the same one post, and nothing is open or paid twice."""
        x, y, z = settled["x"], settled["y"], settled["z"]
        with Walker(plain, work, "Courier", neoforge, logs / "client-2-Courier.log", 91) as one:
            one.join(); time.sleep(20); now = one.state(); one.alive(now)
            say(f"after a restart: the player stands at {[round(v, 1) for v in now['at']]}, health {now['health']:.0f}")
            now = saved(plain, root, flush=False); require(len(now["Completed"]) == len(now["Scores"]) == 4 and not now["Active"], "the restart changed the jobs")
            require(one.emeralds() == settled["owned"] and one.count("minecraft:oak_log") == 0, "the restart changed what the player owns")
            say(f"after a restart: four jobs, four scores, none open, {settled['owned']} emeralds as before, no logs"); require(standing(plain, plain, x, z) == y, "the post moved")
            say(f"after a restart: the post still at {x} {y} {z} with the same one dispatcher, on {cell(plain, x, y - 1, z)}")
            one.picture("restarted")
            # A villager strolls in its free hours. In its working hours (from 2000) this one must come back to its board by itself: within the 9 blocks the game itself calls near enough.
            off = lambda now: math.dist(now["at"], (x + .5, y + .5, z + .5)); was = dispatcher(plain, settled["id"], "before its working hours")
            plain.run("time set 2500", r"Set the time"); tell(plain, "weather clear"); begun = time.monotonic()
            while off(now := dispatcher(plain, settled["id"], "at work")) > 9: require(time.monotonic() - begun < 240, f"the dispatcher never came back to its board: {now}"); time.sleep(10)
            say(f"the dispatcher came from {off(was):.0f} blocks away back to {off(now):.1f} blocks from its board within {time.monotonic() - begun:.0f}s")
            # And it must be of use: walk up to it and open its jobs with one real click. Then watch it for a while.
            one.request("start"); one.learn_mouse(); one.request(f"watch {settled['id']}")
            def where():
                seen = one.state()["watched"].get(settled["id"])
                if seen: return seen[0], seen[3], seen[2]
                at = dispatcher(plain, settled["id"], "out of the player's sight")["at"]; return tuple(at)
            for _ in range(8):
                one.walk(where, 1.9, "to the dispatcher")
                if one.click_villager(settled["id"], 6): break
            else: one.picture("no-dispatcher"); require(False, "never got to click the dispatcher")
            seen = one.screen(lambda s: "rows" in s and s["title"] == "Dispatcher Contracts", "the dispatcher shows no jobs")
            say(f"the dispatcher offers after the restart: {[(r['title'], round(r['distance']), r['reward']) for r in seen['rows']]}"); require(seen["rows"], "no jobs at the dispatcher"); one.picture("dispatcher"); one.close()
            time.sleep(60); require(standing(plain, plain, x, z) == y, "the post moved"); one.quit()
    boot(root, "contracts-x", logs, again)
    say("walked contracts: everything above held")


def fight(one, server, root, group):
    """Real sword hits, aimed by the mouse; the player walks up to whoever does not come."""
    one.request("watch " + " ".join(group)); gone, hits, end, last = {}, 0, time.monotonic() + 240, 0
    while True:
        now = one.state(); one.alive(now); near = now["watched"]
        if not near:
            alive = [t for t in group if test(server, f"if entity {t}")]
            if not alive: break
            require(time.monotonic() < end, f"targets out of sight: {len(alive)}"); time.sleep(.5); continue
        if time.monotonic() > end: one.picture("no-kill"); require(False, f"the fight never ended: {now}")
        chosen, spot = min(near.items(), key=lambda e: math.dist(e[1][:3], now["at"])); off = math.dist(spot[:3], (now["at"][0], now["eye"], now["at"][2]))
        if off > 7: one.walk(lambda: (lambda w: (w[0], w[3], w[2]))(one.state()["watched"].get(chosen, spot)), 4, "to a target", 2); continue
        one.look(now, (spot[0], spot[1] + .3, spot[2])); one.keys(*(["w"] if off > 2.9 else []))
        if now["on"] in group and time.monotonic() - last > .7: one.xdo("click", 1); hits += 1; last = time.monotonic()
        one.state(now["tick"] + 2)
    one.keys(); time.sleep(1); job = active(server, root, "Courier", flush=False)
    say(f"the fight: {hits} sword strokes, {len(job['defeated'])} of {len(group)} counted, health {one.state()['health']:.0f}")
    require(len(job["defeated"]) == len(group) and job["cursor"] == 3, "kills not counted")


if __name__ == "__main__":
    main()
