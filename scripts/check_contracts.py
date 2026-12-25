#!/usr/bin/env python3
"""THROWAWAY (never merge): a real client does courier contracts in the full pack.

Real mouse clicks open the board, pick the offer, collect and deliver the parcel.
The test only moves the player between the spots; it never touches the contract.
"""
import argparse, gzip, json, math, os, re, shutil, signal, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import sickos_pack
from active_suite import require
from prove_sickos_world import CHANGED, PORT, boot, check_install, install, read_nbt

FIXTURE = sickos_pack.ROOT / "tests/fixtures/client-probe"
OPTIONS = ("onboardAccessibility:false\nrenderDistance:4\nsimulationDistance:5\nmaxFps:20\nguiScale:2\n"
           "pauseOnLostFocus:false\ntutorialStep:none\njoinedFirstServer:true\nskipMultiplayerWarning:true\n")
BOARD, HOUSE, POST = "44 300 50", "60 298 50", "80 298 50"      # board; villager in a pit; second villager's pit
AT_BOARD = "44.5 300 52.5 180 29"
AT_HOUSE = "61.5 300 50.5 90 62"
AT_POST = "81.5 300 50.5 90 62"
LOCAL = "Local delivery"


def xdo(*words): return subprocess.run(["xdotool", *map(str, words)], check=True, stdout=subprocess.PIPE, text=True, timeout=30).stdout


class Client:
    def __init__(self, server, game, project, neoforge, log):
        self.server, self.game, self.log, self.read = server, game, log, 0
        self.out = log.open("w", encoding="utf-8")
        self.process = subprocess.Popen(
            ["gradle", "-p", str(project), "runClient", "--no-daemon", f"-PneoVersion={neoforge}",
             f"-PgameDir={game}", f"-Pjoin=127.0.0.1:{PORT}"],
            stdin=subprocess.DEVNULL, stdout=self.out, stderr=subprocess.STDOUT, start_new_session=True)

    def expect(self, pattern, seconds=30):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            text = self.log.read_text(encoding="utf-8", errors="replace")
            for match in re.finditer(pattern, text[self.read:]):
                self.read += match.end()
                return match
            require(self.process.poll() is None, f"the client ended while waiting for {pattern}")
            time.sleep(.25)
        tail = [l for l in self.log.read_text(errors="replace").splitlines() if "SICKOS" in l or "[CHAT]" in l][-12:]
        require(False, f"the client never showed {pattern}; last: {tail}")

    def ask(self, words):
        part = self.game / "probe-part"; part.write_text(words); part.rename(self.game / "probe-request")

    def picture(self, name):
        time.sleep(1); self.ask(f"picture {name}.png"); self.expect(rf"SICKOS PICTURE {name}")

    def screen(self, wanted, what):
        end = time.monotonic() + 20
        while time.monotonic() < end:
            seen = json.loads(re.findall(r"SICKOS SCREEN (\{.*\})", self.log.read_text(errors="replace"))[-1])
            if wanted(seen): return seen
            time.sleep(.25)
        require(False, f"{what}; the client shows {seen}")

    def look(self, spot):
        self.server.run(f"tp Courier {spot}", r"Teleported"); time.sleep(1.5)

    def use(self): xdo("click", 3)

    def press(self, seen, x, y):
        xdo("mousemove", "--window", self.window, round(x * seen["scale"]), round(y * seen["scale"])); time.sleep(.5); xdo("click", 1)

    def close(self):
        xdo("key", "Escape"); self.screen(lambda s: s["screen"] == "none", "the screen did not close"); time.sleep(.5)

    def contracts(self, title):
        self.use(); return self.screen(lambda s: "rows" in s and s["title"] == title, "no contracts screen")

    def join(self):
        self.server.expect(r"Courier joined the game", 900, "the client to join")
        ask = lambda: int(self.server.run("data get entity Courier playerGameType", r"entity data: (\d)").group(1))
        mode = ask()     # the game says nothing back when the mode is already right, so ask first
        if mode != 0:
            self.server.run("gamemode survival Courier", r"game mode")
            require(ask() == 0, "the player is not in survival")
        print(f"RESULT the player joined in game mode {mode} and is in survival (0)", flush=True)
        self.server.run(f"tp Courier {AT_BOARD}", r"Teleported")
        self.expect(r"SICKOS DRAWN Courier", 300)
        self.window = xdo("search", "--onlyvisible", "--name", "Minecraft").split()[-1]
        xdo("windowfocus", "--sync", self.window); time.sleep(2)
        shown = self.screen(lambda s: True, "")
        if shown["screen"] != "none":
            print(f"RESULT the client opened {shown} by itself; closed with Escape", flush=True); self.close()

    def quit(self):
        self.ask("quit"); require(self.process.wait(120) == 0, "the client did not end cleanly")

    def __enter__(self): return self
    def __exit__(self, error, *_):
        if self.process.poll() is None:
            if error:
                self.ask("picture failure.png"); time.sleep(4)
            os.killpg(self.process.pid, signal.SIGKILL); self.process.wait()


def saved(server, root):
    server.run("save-all flush", r"Saved the game", 180)
    data = read_nbt(gzip.decompress((root / "world/data/dynamiccontracts_instances.dat").read_bytes()))["data"]
    return {k: [json.loads(v) for v in data[k]] for k in ("Active", "Completed", "Scores")}


def count(server, item):
    m = server.run(f"clear Courier {item} 0", r"Found (\d+) matching item|No items were found")
    return int(m.group(1) or 0)


def rows_of(seen): return [r["title"] for r in seen["rows"]]


def left(seen): return (seen["width"] - min(340, seen["width"] - 16)) // 2, min(340, seen["width"] - 16)


def accept_and_collect(client, server, root):
    client.look(AT_BOARD)
    seen = client.contracts("Dispatcher Contracts")
    print(f"RESULT the board offers {rows_of(seen)}", flush=True)
    require(LOCAL in rows_of(seen), "no local courier job")
    x, panel = left(seen)
    client.press(seen, x + panel / 2, 44 + 40 * rows_of(seen).index(LOCAL) + 19)
    client.expect(rf"\[CHAT\].*Accepted: {LOCAL}")
    client.screen(lambda s: s["screen"] == "none", "the offers stayed open")
    require(count(server, "minecraft:paper") == 0, "a parcel before collecting it")
    client.look(AT_BOARD); client.use()
    client.expect(r"\[CHAT\].*Deliver parcel to marked villager")
    require(count(server, "minecraft:paper") == 1, "no parcel")
    now = saved(server, root)
    require(len(now["Active"]) == 1 and now["Active"][0]["cursor"] == 1, "the job is not under way")
    print("RESULT accepted the local courier job with the mouse and collected the parcel at the board", flush=True)
    return now["Active"][0]


def deliver(client, server, root, job, before):
    client.look(AT_HOUSE); client.use()
    line = client.expect(r"\[CHAT\].*Contract complete: Local delivery.*score (\d+)")
    client.expect(r"\[CHAT\].*Reward: (\d+) emeralds"); time.sleep(3)
    paid, parcels = count(server, "minecraft:emerald") - before, count(server, "minecraft:paper")
    now = saved(server, root); score, = [s for s in now["Scores"] if s["instance"] == job["id"]]
    left_seconds = (job["deadlineTick"] - score["completedTick"]) // 20
    want = 100 + math.floor(job["plannedDistance"] * 20 / 100) + left_seconds * 2
    print(f"RESULT delivered: paid {paid} of {job['reward']} emeralds, {parcels} parcels left, score {score['score']} "
          f"(by the rule {want}), by {score['playerName']}, {score['elapsedTicks'] / 20:.0f}s", flush=True)
    require(paid == job["reward"] and parcels == 0, "wrong pay or the parcel is still there")
    require(score["score"] == want == int(line.group(1)) and score["playerName"] == "Courier", "wrong score")
    require(not now["Active"], "the finished job is still under way")
    return score["score"]


def leaderboard(client, spot, best, picture, title="Dispatcher Contracts"):
    client.look(spot); seen = client.contracts(title)
    names = [b["title"] for b in seen["boards"]]
    rows = seen["boards"][names.index(LOCAL)]["standings"]
    print(f"RESULT leaderboards shown for {names}; {LOCAL}: {rows}", flush=True)
    require([(r["player"], r["score"]) for r in rows] == ([("Courier", best)] if best else []), "wrong leaderboard")
    x, panel = left(seen)
    client.press(seen, x + 3 * panel / 4, 31)
    for _ in range(names.index(LOCAL)): client.press(seen, x + panel - 8, 54)
    client.picture(picture); client.close()


def main():
    parser = argparse.ArgumentParser()
    for name in ("server", "work", "bootstrap", "installer"): parser.add_argument(f"--{name}", required=True, type=Path)
    a = parser.parse_args()
    root, work = a.server.resolve(), a.work.resolve(); logs = work / "logs"; logs.mkdir(parents=True)
    game, project, roster = work / "client", work / "probe", sickos_pack.load_roster()
    neoforge = roster["pack"]["versions"]["neoforge"]
    install(game, a.bootstrap.resolve(), a.installer.resolve(), "client"); check_install(roster, game, "client")
    (game / "options.txt").write_text(OPTIONS); shutil.copytree(FIXTURE, project)
    done = {}

    def first(server):
        server.run("fill 38 297 44 90 299 58 minecraft:stone", r"Successfully filled")
        server.run("fill 60 298 50 60 299 50 minecraft:air", r"Successfully filled")
        server.run(f"setblock {BOARD} dynamicvehicles:dispatch_board", CHANGED)
        server.run("summon minecraft:villager 60.5 298 50.5 {PersistenceRequired:1b}", r"Summoned new")
        for line in ("time set 4000", "weather clear"): server.process.stdin.write(line + "\n")
        with Client(server, game, project, neoforge, logs / "client-1.log") as client:
            client.join()
            print("RESULT a real client with the full pack joined", flush=True)
            job = accept_and_collect(client, server, root)
            done["best"] = deliver(client, server, root, job, 0)
            done["job"] = accept_and_collect(client, server, root)
            done["emeralds"] = count(server, "minecraft:emerald")
            client.quit()

    def second(server):
        with Client(server, game, project, neoforge, logs / "client-2.log") as client:
            client.join()
            now = saved(server, root) if (root / "world/data/dynamiccontracts_instances.dat").is_file() else {}
            require(len(now["Active"]) == 1, f"open jobs after the restart: {len(now['Active'])}")
            kept, was = now["Active"][0], done["job"]
            moved = [k for k in was.keys() | kept.keys() if was.get(k) != kept.get(k)]
            print(f"RESULT the open job after the restart: same id {kept['id'] == was['id']}, step {kept['cursor']}, "
                  f"fields that differ: {[(k, was.get(k), kept.get(k)) for k in moved]}", flush=True)
            require(set(moved) <= {"steps"}, "the open job changed over the restart")
            require([s["score"] for s in now["Scores"]] == [done["best"]], f"the first score changed: {now['Scores']}")
            require(count(server, "minecraft:emerald") == done["emeralds"], "the first pay changed")
            leaderboard(client, AT_BOARD, done["best"], "leaderboard-kept")
            require(count(server, "minecraft:paper") == 1, "the parcel is gone after the restart")
            print("RESULT after a server restart the open job, the parcel and the first score are still there", flush=True)
            best = max(done["best"], deliver(client, server, root, done["job"], done["emeralds"]))
            for spot in (AT_HOUSE, AT_HOUSE): client.look(spot); client.use(); time.sleep(3)
            if client.screen(lambda s: True, "")["screen"] != "none": client.close()
            now = saved(server, root)
            print(f"RESULT after two more clicks on the villager: {count(server, 'minecraft:emerald')} emeralds, "
                  f"{count(server, 'minecraft:paper')} parcels, {len(now['Scores'])} scores, {len(now['Active'])} open jobs", flush=True)
            require(count(server, "minecraft:emerald") == done["emeralds"] + done["job"]["reward"], "paid twice")
            require(count(server, "minecraft:paper") == 0 and not now["Active"], "a second parcel or job")
            require(len(now["Scores"]) == len({s["instance"] for s in now["Scores"]}) == 2, "not one score per delivery")
            leaderboard(client, AT_BOARD, best, "leaderboard-after-restart")
            server.run("fill 80 298 50 80 299 50 minecraft:air", r"Successfully filled")
            server.run("setblock 80 298 51 dynamicvehicles:dispatch_board", CHANGED)
            server.run("summon minecraft:villager 80.5 298 50.5 {PersistenceRequired:1b,Tags:[\"post\"]}", r"Summoned new")
            end = time.monotonic() + 120
            while "dispatcher" not in server.run("data get entity @e[tag=post,limit=1] VillagerData.profession",
                                                 r'entity data: "([^"]*)"').group(1):
                require(time.monotonic() < end, "the villager by the board never became a Dispatcher"); time.sleep(3)
            print("RESULT a jobless villager by a board took the Dispatcher job", flush=True)
            leaderboard(client, AT_POST, best, "dispatcher")
            client.quit()

    boot(root, "contracts-1", logs, first)
    boot(root, "contracts-2", logs, second)
    print("RESULT contracts: everything above held", flush=True)


if __name__ == "__main__":
    main()
