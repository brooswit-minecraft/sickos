#!/usr/bin/env python3
"""THROWAWAY (never merge): real clients play a bounty, a circuit, a race and a two-player job in the full pack.

Real mouse clicks and keys open the board, pick offers, hit the targets, hand things over.
Commands move the players, give them a sword and keep them alive. They never touch a contract.
"""
import argparse, gzip, hashlib, json, math, os, re, shutil, signal, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import sickos_pack
from active_suite import SuiteError, require
from prove_sickos_world import CHANGED, PORT, boot, check_install, install, read_nbt

FIXTURE = sickos_pack.ROOT / "tests/fixtures/client-probe"
# the jar of an unreleased Dynamic Contracts, built from the commit under review; it takes the pinned one's place
CANDIDATE = os.environ.get("CONTRACTS_JAR")
OPTIONS = ("onboardAccessibility:false\nrenderDistance:4\nsimulationDistance:5\nmaxFps:15\nguiScale:2\n"
           "pauseOnLostFocus:false\ntutorialStep:none\njoinedFirstServer:true\nskipMultiplayerWarning:true\n")
BOARD, HOUSE = "44 300 50", "60 298 50"                       # board; villager in a pit
AT_BOARD, AT_HOUSE = "44.5 300 52.5 180 29", "61.5 300 50.5 90 62"
PARK = {"Courier": "72.5 300 47.5 0 30", "Rival": "72.5 300 55.5 180 30"}
LOCAL, BOUNTY, CIRCUIT, RACE = "Local delivery", "Monster bounty", "Local circuit", "Long-distance race"
# what the mod's own files promise: base pay, base score, per 100 blocks, per kill, per checkpoint, per second left, per rank
RULES = {LOCAL: (2, 100, 20, 0, 0, 2, 25), BOUNTY: (5, 100, 8, 100, 0, 1, 40),
         CIRCUIT: (3, 100, 8, 0, 50, 4, 25), RACE: (16, 100, 8, 0, 50, 4, 25)}


def say(text): print(f"RESULT {text}", flush=True)


class Client:
    def __init__(self, server, base, name, neoforge, log, display):
        self.server, self.name, self.log, self.read = server, name, log, 0
        self.far = True
        self.game, self.env = base / f"client-{name}", {**os.environ, "DISPLAY": f":{display}"}
        self.out = log.open("w", encoding="utf-8")
        self.process = subprocess.Popen(
            ["gradle", "-p", str(base / f"probe-{name}"), "runClient", "--no-daemon", f"-PneoVersion={neoforge}",
             f"-PgameDir={self.game}", f"-Pjoin=127.0.0.1:{PORT}", f"-Pplayer={name}"], env=self.env,
            stdin=subprocess.DEVNULL, stdout=self.out, stderr=subprocess.STDOUT, start_new_session=True)

    def xdo(self, *words):
        return subprocess.run(["xdotool", *map(str, words)], env=self.env, check=True, stdout=subprocess.PIPE, text=True, timeout=30).stdout

    def text(self): return self.log.read_text(encoding="utf-8", errors="replace")

    def expect(self, pattern, seconds=30):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            match = re.search(pattern, self.text()[self.read:])
            if match:
                self.read += match.end(); return match
            require(self.process.poll() is None, f"{self.name}'s client ended while waiting for {pattern}")
            time.sleep(.25)
        tail = [l[-200:] for l in self.text().splitlines() if "SICKOS" in l or "[CHAT]" in l][-12:]
        require(False, f"{self.name}'s client never showed {pattern}; last: {tail}")

    def ask(self, words):
        part = self.game / "probe-part"; part.write_text(words); part.rename(self.game / "probe-request")

    def picture(self, name):
        time.sleep(1); self.ask(f"picture {name}.png"); self.expect(rf"SICKOS PICTURE {name}")

    def screen(self, wanted, what):
        end = time.monotonic() + 20
        while time.monotonic() < end:
            seen = json.loads(re.findall(r"SICKOS SCREEN (\{.*\})", self.text())[-1])
            if wanted(seen): return seen
            time.sleep(.25)
        require(False, f"{what}; {self.name}'s client shows {seen}")

    def go(self, spot):
        self.server.run(f"tp {self.name} {spot}", rf"Teleported {self.name}")
        time.sleep(8 if self.far else 1.5); self.far = False       # let the real client load the land again

    def park(self): self.go(PARK[self.name])

    def use(self): self.xdo("click", 3)

    def press(self, seen, x, y):
        self.xdo("mousemove", "--window", self.window, round(x * seen["scale"]), round(y * seen["scale"])); time.sleep(.5); self.xdo("click", 1)

    def close(self):
        self.xdo("key", "Escape"); self.screen(lambda s: s["screen"] == "none", "the screen did not close"); time.sleep(.5)

    def contracts(self):
        self.go(AT_BOARD); self.use()
        return self.screen(lambda s: "rows" in s and s["title"] == "Dispatcher Contracts", "no contracts screen")

    def join(self):
        self.server.expect(rf"{self.name} joined the game", 900, f"{self.name} to join")
        ask = lambda: int(self.server.run(f"data get entity {self.name} playerGameType", r"entity data: (\d)").group(1))
        if ask() != 0:
            self.server.run(f"gamemode survival {self.name}", r"game mode"); require(ask() == 0, "not in survival")
        self.go(PARK[self.name])
        for effect in ("resistance", "fire_resistance", "saturation", "water_breathing"):
            self.server.run(f"effect give {self.name} minecraft:{effect} infinite 4 true", r"Applied effect|Unable to apply")
        self.expect(rf"SICKOS DRAWN {self.name}", 300)
        self.window = self.xdo("search", "--onlyvisible", "--name", "Minecraft").split()[-1]
        self.xdo("windowfocus", "--sync", self.window); time.sleep(2)
        if self.screen(lambda s: True, "")["screen"] != "none": self.close()
        say(f"{self.name} joined with a real client")

    def quit(self):
        self.ask("quit"); require(self.process.wait(120) == 0, f"{self.name}'s client did not end cleanly")

    def count(self, item):
        m = self.server.run(f"clear {self.name} {item} 0", r"Found (\d+) matching item|No items were found")
        return int(m.group(1) or 0)

    def emeralds(self):
        """All the player owns, in emeralds. The pack's Dynamic Backpacks packs what is over 64 into blocks, nine to one."""
        loose, blocks = self.count("minecraft:emerald"), self.count("minecraft:emerald_block")
        if blocks: say(f"{self.name} holds {loose} emeralds and {blocks} emerald blocks")
        return loose + 9 * blocks

    def hold(self, item):
        """Press the item's own hotbar key and see that the server agrees; the pack's own first items fill the first slots."""
        where = lambda: int(self.server.run(f'data get entity {self.name} Inventory[{{id:"minecraft:{item}"}}].Slot', r"entity data: (\d+)b").group(1))
        slot = where()
        if slot > 8:       # what a player does then: open the bag, point at the item, press 9
            self.xdo("key", "e"); seen = self.screen(lambda s: s.get("slots"), "the bag did not open")
            spots = [s for s in seen["slots"] if s[0] == f"minecraft:{item}"]; require(len(spots) == 1, f"not one {item} in the bag: {seen}")
            self.xdo("mousemove", "--window", self.window, *(round(v * seen["scale"]) for v in spots[0][1:])); time.sleep(.7)
            self.xdo("key", 9); time.sleep(1); self.close(); say(f"the {item} lay in the bag at {slot}; moved to {slot := where()} with the mouse and key 9")
        require(slot < 9, f"the {item} is not in the hotbar")
        self.xdo("key", slot + 1); time.sleep(.7)
        self.server.run(f"data get entity {self.name} SelectedItem.id", rf'entity data: "minecraft:{item}"')

    def drop(self, item):
        """Press the item's own hotbar key, then Q."""
        self.hold(item); self.xdo("key", "q"); time.sleep(1); self.xdo("key", 1); time.sleep(.5)

    def pick_up(self, item, want):
        end = time.monotonic() + 45
        while self.count(f"minecraft:{item}") < want:
            require(time.monotonic() < end, f"{self.name} never got the {item}")
            chosen = f'@e[type=item,nbt={{Item:{{id:"minecraft:{item}"}}}},limit=1]'
            tell(self.server, f"execute at {chosen} run tp {self.name} ~ ~ ~"); time.sleep(1.5)

    def __enter__(self): return self
    def __exit__(self, error, *_):
        if self.process.poll() is None:
            if error:
                self.ask(f"picture failure-{self.name}.png"); time.sleep(4)
            os.killpg(self.process.pid, signal.SIGKILL); self.process.wait()


def tell(server, line):
    """A command whose answer does not matter (its target may be gone by now)."""
    server.process.stdin.write(line + "\n"); server.process.stdin.flush()


def test(server, condition):
    """One condition at a time: of several, the server only answers for the last, and says nothing at all if an earlier one fails."""
    require(len(re.findall(r"(?:^| )(?:if|unless) ", condition)) == 1, f"not exactly one condition: {condition}")
    answer = server.run(f"execute {condition}", r"Test (passed|failed)|(That position is .*|Unknown or incomplete command.*|Incorrect argument.*|.*<--\[HERE\].*)")
    require(answer[1], f"the server can't answer '{condition}': {answer[2]}")
    return answer[1] == "passed"


def free(server, over):
    """Both blocks a target stands in are plain air, as the bounty's own code wants."""
    return test(server, f"{over} if block ~ ~ ~ minecraft:air") and test(server, f"{over} if block ~ ~1 ~ minecraft:air")


def saved(server, root, flush=True):
    # A flush waits for all land still being made around a player: in new, far land that froze the server
    # for 31 s, and clients give up after 30. There, save without it and let the caller look again.
    server.run("save-all flush" if flush else "save-all", r"Saved the game", 180)
    data = read_nbt(gzip.decompress((root / "world/data/dynamiccontracts_instances.dat").read_bytes()))["data"]
    return {k: [json.loads(v) for v in data[k]] for k in ("Active", "Completed", "Scores")}


def ids(server, name, cache={}):
    if name not in cache:
        text = server.run(f"data get entity {name} UUID", r"entity data: \[I; ([-\d, ]+)\]").group(1)
        cache[name] = "".join(f"{int(part) & 0xffffffff:08x}" for part in text.split(","))
        h = cache[name]; cache[name] = f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"
    return cache[name]


def active(server, root, name, flush=True):
    rows = [i for i in saved(server, root, flush)["Active"] if i["player"] == ids(server, name)]
    require(len(rows) < 2, "two open jobs for one player")
    return rows[0] if rows else None


def rows_of(seen): return [r["title"] for r in seen["rows"]]
def left(seen): return (seen["width"] - min(340, seen["width"] - 16)) // 2, min(340, seen["width"] - 16)


def accept(client, server, root, title):
    seen = client.contracts(); rows = rows_of(seen)
    say(f"the board offers {client.name}: {[(r['title'], round(r['distance']), r['reward']) for r in seen['rows']]}")
    require(title in rows, f"no {title} on the board")
    require(len(rows) <= (seen["height"] - 56) // 40, "the offer list needs scrolling")
    x, panel = left(seen)
    client.press(seen, x + panel / 2, 44 + 40 * rows.index(title) + 19)
    client.expect(rf"\[CHAT\].*Accepted: {title}")
    client.screen(lambda s: s["screen"] == "none", "the offers stayed open")
    job = active(server, root, client.name); require(job and job["title"] == title, "the job was not saved")
    return job


def ground(client, server, x, z, near=1):
    server.run(f"forceload add {x - near} {z - near} {x + near} {z + near}", r"Marked |No chunks were marked")
    end = time.monotonic() + 300
    for cx, cz in ((x, z), (x - near, z - near), (x + near, z - near), (x - near, z + near), (x + near, z + near)):
        while not test(server, f"if loaded {cx} 0 {cz}"):
            require(time.monotonic() < end, f"no land at {cx} {cz}"); time.sleep(1)
    server.run(f"execute positioned {x + .5} 0 {z + .5} positioned over motion_blocking_no_leaves run tp {client.name} ~ ~ ~", r"Teleported")
    client.far = True


def rule(job, score):
    pay, base, per100, kill, checkpoint, second, per_rank = RULES[job["title"]]
    rank, far = job["acceptedRank"], job["plannedDistance"]
    want = (base + math.floor(far * per100 / 100) + len(job["spawned"]) * kill
            + sum(s["step"]["action"] == "CHECKPOINT" for s in job["steps"]) * checkpoint
            + sum(s["step"]["count"] for s in job["steps"] if s["step"]["action"] == "RESOURCE_TURN_IN") * 5
            + (rank - 1) * per_rank + (job["deadlineTick"] - score["completedTick"]) // 20 * second)
    return want, math.floor((pay + far * .025) * (1 + (rank - 1) * .15) + .5)


def finished(client, server, root, job, before, paid_later=False):
    line = client.expect(rf"\[CHAT\].*Contract complete: {job['title']}.*score (\d+)", 40)
    if not paid_later: client.expect(r"\[CHAT\].*Reward: (\d+) emeralds"); time.sleep(3)
    if client.far and not paid_later: client.park()                # out of new land before the full save
    now = saved(server, root); score, = [s for s in now["Scores"] if s["instance"] == job["id"]]
    want, pay = rule(job, score); paid = client.emeralds() - before
    say(f"{client.name} finished {job['title']} at rank {job['acceptedRank']}: score {score['score']} (by the rule {want}), "
        f"pay {job['reward']} (by the rule {pay}), received {paid}, {job['plannedDistance']:.0f} blocks, {score['elapsedTicks'] / 20:.0f}s")
    require(score["score"] == want == int(line.group(1)) and score["playerName"] == client.name, "wrong score")
    require(job["reward"] == pay, "the promised pay is not the rule's")
    require(paid == (0 if paid_later else pay), "wrong pay")
    require(not [i for i in now["Active"] if i["player"] == ids(server, client.name)], "the finished job is still open")
    return score["score"]


def collect(client, server, root):
    job = accept(client, server, root, LOCAL)
    client.go(AT_BOARD); client.use(); client.expect(r"\[CHAT\].*Deliver parcel to marked villager")
    require(client.count("minecraft:paper") == 1, "not exactly one parcel")
    return job


def courier(client, server, root):
    before = client.emeralds(); job = collect(client, server, root)
    client.go(AT_HOUSE); client.use()
    return finished(client, server, root, job, before)


def site_of(job):
    target = job["steps"][0]["target"]; return target["x"], target["z"]


def go_to_targets(client, server, root, job):
    """Stand on the natural ground of the site. If no target shows up, say what is in the way and clear only that."""
    if CANDIDATE: return targets_come(client, server, root, job)
    x, z = site_of(job); ground(client, server, x, z, 16)
    n = job["steps"][1]["step"]["count"]
    columns = [(x + ((i % 4) - 2) * 3, z + (i // 4 - 2) * 3) for i in range(n)]
    over = lambda cx, cz: f"positioned {cx + .5} 0 {cz + .5} positioned over motion_blocking_no_leaves"
    water = [test(server, f"{over(*c)} if block ~ ~-1 ~ minecraft:water") for c in columns]
    clear = [free(server, over(*c)) for c in columns]
    time.sleep(8); now = active(server, root, client.name)
    say(f"natural site {x} {z}: over water {water}, spawn spots empty {clear}, targets after 8 s: {len(now['spawned'])}, step {now['cursor']}")
    if not now["spawned"]:
        client.picture(f"stuck-{client.name}"); time.sleep(12)
        kinds = ("#minecraft:replaceable", "minecraft:short_grass", "minecraft:tall_grass", "minecraft:snow", "#minecraft:flowers", "#minecraft:leaves")
        say(f"in those spots: {[[k.split(':')[1] for k in kinds if test(server, f'{over(*c)} if block ~ ~ ~ {k}')] for c in columns]}")
        now = active(server, root, client.name)
        say(f"after 20 s at the site: {len(now['spawned'])} targets, step {now['cursor']}: the bounty is stuck here")
        for c in columns:
            tell(server, f"execute {over(*c)} run fill ~ ~ ~ ~ ~1 ~ minecraft:air")
        time.sleep(6); now = active(server, root, client.name)
        say(f"after emptying those {n} spots: {len(now['spawned'])} targets")
    require(len(now["spawned"]) == n and now["cursor"] == 2, "the marked group never came")
    return now


def targets_come(client, server, root, job):
    """The corrected mod: nothing is cleared. A site without dry ground may move; then the player follows the marker."""
    n, start = job["steps"][1]["step"]["count"], site_of(job)
    for move in range(8):
        target = job["steps"][1]["target"]; x, z = target["x"], target["z"]; ground(client, server, x, z, 16)
        spots = [f"positioned {x + ((i % 4) - 2) * 3 + .5} 0 {z + (i // 4 - 2) * 3 + .5} positioned over motion_blocking_no_leaves" for i in range(n)]
        state = f"empty {[free(server, c) for c in spots]}, over water {[test(server, f'{c} if block ~ ~-1 ~ minecraft:water') for c in spots]}"
        for _ in range(10):
            time.sleep(2); job = active(server, root, client.name)
            if job["spawned"] or (job["steps"][1]["target"]["x"], job["steps"][1]["target"]["z"]) != (x, z): break
        say(f"natural site {x} {z} (accepted at {start}), nothing cleared: wanted spots {state}, targets {len(job['spawned'])}")
        if job["spawned"]: break
    require(len(job["spawned"]) == n and job["cursor"] == 2, "the marked group never came")
    require(all(test(server, f"if entity {t}") for t in job["spawned"]), "a target is missing")
    return job


def sun_and_lost_proof(two, server, root):
    """The corrected mod at noon: the group waits for the player. Then its proof is lost for real, by its own old age."""
    server.run("time set 6000", r"Set the time"); job = targets_come(two, server, root, accept(two, server, root, BOUNTY))
    time.sleep(100); now = active(server, root, "Rival"); alive = [test(server, f"if entity {t}") for t in job["spawned"]]
    say(f"bounty at noon, nobody hits anything for 100 s: {len(now['defeated'])} counted as defeated, alive {alive}")
    require(not now["defeated"] and all(alive), "the sun still does the player's job")
    server.run('give Rival minecraft:netherite_sword[enchantments={levels:{"minecraft:sharpness":5}},unbreakable={}]', r"Gave")
    for t in now["spawned"][:-1]: kill(two, server, root, t)
    proof = '@e[type=item,nbt={Item:{id:"minecraft:name_tag"}},limit=1]'
    last = now["spawned"][-1]
    # from here the player's bag is full of stone but for the sword, so that nothing on the ground is picked up
    had = two.emeralds(); server.run("give Rival minecraft:cobblestone 2304", r"Gave")
    kill(two, server, root, last); time.sleep(2); now = active(server, root, "Rival")
    require(len(now["defeated"]) == 3 and now["cursor"] == 3 and two.count("minecraft:name_tag") == 0, "kills not counted, or the proof is already taken")
    require(test(server, f"if entity {proof}"), "no proof on the ground")
    time.sleep(4); require(two.count("minecraft:name_tag") == 0, "a second proof beside the one on the ground")
    server.run(f"data merge entity {proof} {{Age:5990}}", r"Modified"); time.sleep(3)
    require(not test(server, f"if entity {proof}"), "the proof did not grow too old")
    two.go(AT_BOARD); tell(server, 'kill @e[type=item,nbt={Item:{id:"minecraft:cobblestone"}}]')
    server.run("clear Rival minecraft:cobblestone", r"Removed"); time.sleep(4); require(two.count("minecraft:name_tag") == 0, "a replacement away from the site")
    two.use(); two.expect(r"\[CHAT\].*Bring the contract's proof.*one replacement there")
    target = now["steps"][1]["target"]; ground(two, server, target["x"], target["z"], 16)
    two.expect(r"\[CHAT\].*only replacement for this contract"); time.sleep(5)
    require(two.count("minecraft:name_tag") == 1, "not exactly one replacement")
    two.go(AT_BOARD); two.use(); finished(two, server, root, now, had)
    require(two.count("minecraft:name_tag") == 0, "the replacement is still there")
    say("a proof that grew too old was replaced once, at the site only, and the bounty was paid once")


def kill(client, server, root, target):
    """Real sword hits; the player is only placed next to the target and turned to it, eyes to eyes."""
    client.hold("netherite_sword")
    for hit in range(80):
        if not test(server, f"if entity {target}"): return hit
        dx, dz = [(0, 1.7), (1.7, 0), (0, -1.7), (-1.7, 0)][hit % 4]; up = hit // 4 % 2
        free = " ".join(f"if block ~{dx} ~{y} ~{dz} #minecraft:replaceable" for y in (up, up + 1))
        tell(server, f"execute as {target} at @s anchored eyes {free} run tp {client.name} ~{dx} ~{up} ~{dz} facing entity @s eyes")
        time.sleep(.45); client.xdo("click", 1); time.sleep(.8)
    client.picture(f"no-kill-{client.name}")
    for what in (f"{target} Health", f"{target} Pos", f"{client.name} Pos", f"{client.name} Rotation", f"{client.name} SelectedItem.id"):
        say(f"{what.replace(target, 'target')}: " + server.run(f"data get entity {what}", r"entity data: (.*)|(No entity was found)").group(0))
    require(False, "the target never died")


def survey(server):
    """How often would a bounty at a random natural spot find its three spawn spots free?"""
    total = stuck = wet = plants = 0
    for ox, oz in ((0, 0), (1500, 0), (0, 1500), (-1500, -800), (2500, 2500)):
        # land the world already keeps loaded gets another answer; the wait below holds for every chunk either way
        ours = server.run(f"forceload add {ox} {oz} {ox + 111} {oz + 111}", r"(Marked )|No chunks were marked", 120).group(1)
        for corner in [(cx, cz) for cx in range(0, 112, 16) for cz in range(0, 112, 16)]:
            end = time.monotonic() + 240
            while not test(server, f"if loaded {ox + corner[0]} 0 {oz + corner[1]}"):
                require(time.monotonic() < end, "no land"); time.sleep(1)
        area = [0, 0, 0]
        for i in range(36):
            x, z = ox + 12 + 18 * (i % 6), oz + 12 + 18 * (i // 6); blocked = water = False
            for dx in (-6, -3, 0):
                over = f"positioned {x + dx + .5} 0 {z - 6 + .5} positioned over motion_blocking_no_leaves"
                if free(server, over): continue
                blocked = True; plants += test(server, f"{over} if block ~ ~ ~ #minecraft:replaceable")
            water = test(server, f"positioned {x + .5} 0 {z - 6 + .5} positioned over motion_blocking_no_leaves if block ~ ~-1 ~ minecraft:water")
            area = [area[0] + 1, area[1] + blocked, area[2] + water]
        say(f"survey around {ox} {oz}: of {area[0]} natural sites {area[1]} blocked, {area[2]} on water")
        total += area[0]; stuck += area[1]; wet += area[2]
        if ours: server.run(f"forceload remove {ox} {oz} {ox + 111} {oz + 111}", r"Unmarked")
    say(f"survey total: {stuck} of {total} natural bounty sites would never bring their targets ({plants} spots hold a replaceable plant or layer), {wet} on water")


def boards(client, title, want, picture=None):
    seen = client.contracts(); names = [b["title"] for b in seen["boards"]]
    rows = [(r["player"], r["score"]) for r in seen["boards"][names.index(title)]["standings"]]
    say(f"{client.name} sees the {title} leaderboard: {rows}")
    require(rows == want, f"wrong leaderboard, wanted {want}")
    if picture:
        x, panel = left(seen); client.press(seen, x + 3 * panel / 4, 31)
        for _ in range(names.index(title)): client.press(seen, x + panel - 8, 54)
        client.picture(picture)
    client.close()


def main():
    parser = argparse.ArgumentParser()
    for name in ("server", "work", "bootstrap", "installer"): parser.add_argument(f"--{name}", required=True, type=Path)
    a = parser.parse_args()
    root, work = a.server.resolve(), a.work.resolve(); logs = work / "logs"; logs.mkdir(parents=True)
    roster = sickos_pack.load_roster(); neoforge = roster["pack"]["versions"]["neoforge"]
    install(work / "client-Courier", a.bootstrap.resolve(), a.installer.resolve(), "client")
    check_install(roster, work / "client-Courier", "client")
    (work / "client-Courier/options.txt").write_text(OPTIONS)
    shutil.copytree(work / "client-Courier", work / "client-Rival")
    if CANDIDATE:
        for mods in (root / "mods", work / "client-Courier/mods", work / "client-Rival/mods"):
            pinned, = mods.glob("dynamiccontracts-*.jar"); pinned.unlink(); shutil.copy(CANDIDATE, mods / "dynamiccontracts-candidate.jar")
        say(f"Dynamic Contracts under review instead of the pinned release: {os.environ['CONTRACTS_COMMIT']}, sha256 "
            + hashlib.sha256(Path(CANDIDATE).read_bytes()).hexdigest())
    for name in ("Courier", "Rival"): shutil.copytree(FIXTURE, work / f"probe-{name}")
    settings = root / "server.properties"
    settings.write_text(re.sub(r"(?m)^difficulty=.*$", "difficulty=easy", settings.read_text()))
    (root / "user_jvm_args.txt").write_text("-Xmx4G\n")
    done = {}

    def first(server):
        server.run("fill 38 297 44 78 299 58 minecraft:stone", r"Successfully filled")
        server.run("fill 60 298 50 60 299 50 minecraft:air", r"Successfully filled")
        server.run(f"setblock {BOARD} dynamicvehicles:dispatch_board", CHANGED)
        server.run("summon minecraft:villager 60.5 298 50.5 {PersistenceRequired:1b}", r"Summoned new")
        for line in ("gamerule doMobSpawning false", "gamerule doDaylightCycle false", "gamerule keepInventory true",
                     "gamerule doWeatherCycle false", "time set 15000", "weather clear"):
            tell(server, line)
        survey(server)
        with Client(server, work, "Courier", neoforge, logs / "client-1-Courier.log", 91) as courier_:
            courier_.join()
            server.run('give Courier minecraft:netherite_sword[enchantments={levels:{"minecraft:sharpness":5}},unbreakable={}]', r"Gave")
            job = accept(courier_, server, root, BOUNTY)
            job = go_to_targets(courier_, server, root, job); courier_.picture("bounty-site")
            hits = kill(courier_, server, root, job["spawned"][0]); time.sleep(2)
            job = active(server, root, "Courier")
            say(f"first target down after {hits} tries; the job counts {len(job['defeated'])} of {len(job['spawned'])}")
            require(job["defeated"] == [job["spawned"][0]], "the kill was not counted")
            done["job"] = job; courier_.quit()

    def second(server):
        with Client(server, work, "Courier", neoforge, logs / "client-2-Courier.log", 91) as one:
            one.join()
            kept, was = active(server, root, "Courier"), done["job"]
            require(kept == was, "the open bounty changed over the restart")
            ground(one, server, *site_of(kept), 16); time.sleep(8)
            alive = [test(server, f"if entity {t}") for t in kept["spawned"]]
            say(f"after a server restart the bounty is unchanged; targets still there: {alive}")
            require(alive == [False, True, True], "the marked group changed over the restart")
            for t in kept["spawned"][1:]: kill(one, server, root, t)
            one.pick_up("name_tag", 1); time.sleep(3)
            kept = active(server, root, "Courier"); require(len(kept["defeated"]) == 3 and kept["cursor"] == 3, "kills not counted")
            require(not test(server, 'if entity @e[type=item,nbt={Item:{id:"minecraft:name_tag"}}]'), "a second proof")
            one.go(AT_BOARD); one.use(); best_bounty = finished(one, server, root, kept, 0)
            require(one.count("minecraft:name_tag") == 0, "the proof is still there")
            total = kept["reward"]; one.use(); one.screen(lambda s: "rows" in s, "no board after the bounty"); one.close()
            require(one.emeralds() == total, "the bounty paid twice")
            boards(one, BOUNTY, [("Courier", best_bounty)])

            job = accept(one, server, root, CIRCUIT)                       # ---- circuit, with a full bag at the finish
            spots = [(s["target"]["x"], s["target"]["z"]) for s in job["steps"][:4]]
            ground(one, server, *spots[1]); time.sleep(3)
            first_step = active(server, root, "Courier")["cursor"]
            apart = math.dist(spots[0], spots[1]) > 16
            say(f"circuit: standing at checkpoint 2 first leaves the step at {first_step}")
            require(first_step == 0 or not apart, "checkpoints count out of order")
            for spot in spots[:3]: ground(one, server, *spot); time.sleep(2.5)
            require(active(server, root, "Courier")["cursor"] == 3, "the checkpoints did not count")
            server.run("give Courier minecraft:cobblestone 2304", r"Gave")
            tell(server, 'kill @e[type=item]')
            server.run("clear Courier minecraft:emerald", r"Removed"); server.run("give Courier minecraft:cobblestone 64", r"Gave")
            one.go(AT_BOARD); circuit = finished(one, server, root, job, 0, paid_later=True)
            time.sleep(3); require(one.emeralds() == 0, "paid into a full bag")
            server.run("clear Courier minecraft:cobblestone", r"Removed"); one.expect(r"\[CHAT\].*Reward: (\d+) emeralds"); time.sleep(3)
            say(f"with a full bag the circuit's pay waited, then {one.count('minecraft:emerald')} of {job['reward']} emeralds came")
            require(one.emeralds() == job["reward"], "the waiting pay is wrong")
            tell(server, 'kill @e[type=item]')
            one.park()

            with Client(server, work, "Rival", neoforge, logs / "client-2-Rival.log", 92) as two:
                two.join()                                                 # ---- two players, one board, one villager
                before = {c.name: c.emeralds() for c in (one, two)}
                jobs = {}
                for c in (one, two): jobs[c.name] = collect(c, server, root); c.park()
                require(jobs["Courier"]["id"] != jobs["Rival"]["id"], "both players share one job")
                one.drop("paper"); two.pick_up("paper", 2)
                require(one.count("minecraft:paper") == 0, "the thrown parcel is still with Courier")
                one.go(AT_HOUSE); one.use(); one.expect(r"\[CHAT\].*Bring the contract's parcel"); one.park()
                two.go(AT_HOUSE); two.use(); rival = finished(two, server, root, jobs["Rival"], before["Rival"])
                require(two.count("minecraft:paper") == 1, "Rival's delivery took the wrong number of parcels")
                two.go(AT_HOUSE); two.use(); time.sleep(3)
                if two.screen(lambda s: True, "")["screen"] != "none": two.close()
                require(two.emeralds() == before["Rival"] + jobs["Rival"]["reward"] and two.count("minecraft:paper") == 1,
                        "Rival got paid for Courier's parcel")
                require(active(server, root, "Courier")["id"] == jobs["Courier"]["id"], "Courier's job is gone")
                two.park(); two.drop("paper"); one.pick_up("paper", 1)
                one.go(AT_HOUSE); one.use(); mine = finished(one, server, root, jobs["Courier"], before["Courier"])
                say("two players: each job only took its own parcel, each player was paid once, for the own job")
                one.park(); order = sorted((("Courier", mine), ("Rival", rival)), key=lambda r: -r[1])
                boards(one, LOCAL, order); one.park(); boards(two, LOCAL, order, "two-players"); two.park()

                try:                                                       # ---- what the sun does to a bounty: only look
                    if CANDIDATE: sun_and_lost_proof(two, server, root); raise StopIteration
                    server.run("time set 6000", r"Set the time"); job = accept(two, server, root, BOUNTY)
                    job = go_to_targets(two, server, root, job); end = time.monotonic() + 100
                    while time.monotonic() < end and any(test(server, f"if entity {t}") for t in job["spawned"]): time.sleep(3)
                    now = active(server, root, "Rival")
                    say(f"bounty at noon, nobody hits anything: {len(now['defeated'])} of {len(now['spawned'])} targets count as defeated after "
                        f"{100 - max(0, end - time.monotonic()):.0f}s, step {now['cursor']}")
                    if now["cursor"] == 3:
                        two.pick_up("name_tag", 1); two.go(AT_BOARD); two.use()
                        finished(two, server, root, now, two.emeralds())
                except StopIteration: pass
                except SuiteError as error:
                    if CANDIDATE: raise
                    say(f"NOON PART DID NOT FINISH: {error}")
                server.run("time set 15000", r"Set the time"); two.park()

                scores = [mine]                                            # ---- rank 3, then the race
                while len([i for i in saved(server, root)["Completed"] if i["player"] == ids(server, "Courier")]) < 6:
                    scores.append(courier(one, server, root))
                before = one.emeralds(); job = accept(one, server, root, RACE)
                require(job["acceptedRank"] == 3, "not rank 3 after six jobs")
                for n, step in enumerate(job["steps"][:4]):
                    ground(one, server, step["target"]["x"], step["target"]["z"])
                    for _ in range(10):
                        time.sleep(3); now = active(server, root, "Courier", flush=False)
                        if (now["cursor"] if now else 5) >= n + 1: break
                    require((now["cursor"] if now else 5) >= n + 1, f"race checkpoint {n + 1} did not count")
                race = finished(one, server, root, job, before)
                boards(one, RACE, [("Courier", race)], "race-board"); one.park()

                job = active(server, root, "Rival") or accept(two, server, root, CIRCUIT)   # ---- running out of time
                two.park(); held, number = two.emeralds(), len(saved(server, root)["Scores"])
                clock = int(server.run("time query gametime", r"The time is (\d+)").group(1))
                server.run(f"tick sprint {job['deadlineTick'] - clock + 100}t", r"[Ss]print")
                two.expect(r"\[CHAT\].*Contract expired", 900); time.sleep(5)
                require(not active(server, root, "Rival") and two.emeralds() == held
                        and len(saved(server, root)["Scores"]) == number, "an expired job paid, scored or stayed")
                accept(two, server, root, CIRCUIT)
                say(f"an expired {job['title']} paid nothing, scored nothing, and the player could take the next job")
                now = saved(server, root)
                require(len(now["Scores"]) == len(now["Completed"]) == len({s["instance"] for s in now["Scores"]}), "not one score per finished job")
                say(f"at the end: {len(now['Completed'])} finished jobs, one score each")
                two.quit()
            one.quit()

    boot(root, "contracts-1", logs, first)
    boot(root, "contracts-2", logs, second)
    say("contracts: everything above held")


if __name__ == "__main__":
    main()
