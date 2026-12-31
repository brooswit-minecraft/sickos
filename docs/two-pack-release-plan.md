# Plan: the two-pack release candidate

**For review. Nothing here is approved, pinned or started.** Written December 25, 2026
from Sickos 0.75.0-beta.18 (`efef7cb9d4229b331462d07e25a2ac98d6f71e40`); the roster table, the gates and
the Dynamic Foliage section were brought up to 0.75.0-beta.32 on December 29.

The final Sickos carries two vehicle packs: the **MTS Official Content Pack** (the
Official Vehicle Set, V29) and the original **Sickos car pack**. The five packs on staging
since beta.13 (UNU Civilian, UNU Parts, Trin Civil, Trin Parts, Belroft) were a trial. They
were not accepted for the release and leave the roster. They stay compatibility targets for
Dynamic Immersive Vehicles, tested in disposable profiles only.

This plan changes no pin, setting, server or world. Until its step 3 is reviewed and
merged, staging keeps the roster it runs now. Production stays on 0.74.2 throughout.

**What the candidate waits for:** the Sickos car pack's first release, and a clean look at
staging's world (the gate below). The car pack is not published: Tayne is still refining the
V11 art, and V9 has its photo, feel and compatibility gate open.

## The candidate's roster

| | Now (beta.32) | Two-pack candidate |
|---|---|---|
| Vehicle packs | Official Content Pack V29 and the five trial packs | Official Content Pack V29, Sickos car pack |
| Vehicle mods | Immersive Vehicles 24.0.0, Dynamic Immersive Vehicles, Sable | same mods; Dynamic Immersive Vehicles at the release that passes the physics gate |
| Everything else | as pinned | as pinned, plus whatever reviewed pins staging has taken by then |
| Files, client / server | 37 / 31 | 33 / 27 |

The Sickos car pack has no published release yet, so its line can't be written. The pin needs
from it:

- a published release: tag, commit, file name and SHA-256;
- its mod id or ids, and a dependency on `mts` that accepts 24.0.0;
- the same file on client and server;
- no dependency on any of the five trial packs, parts included.

## What the change touches

One pull request, generated files made from the roster and checked with `make pack-check`:

- remove `mods/unu-civilian-pack`, `unu-parts-pack`, `trin-civil-pack`, `trin-part-pack` and
  `belroft-transport-empire` (`.pw.toml`), add the car pack's;
- `pack/roster.toml` and `pack/curseforge.toml`, then `index.toml`, `pack.toml` and both manifests;
- `ALLOWED` in `scripts/sickos_pack.py`;
- `pack/world-inventory.json`, the clean look at staging's world (the gate below);
- the counts and the two trial tests in `tests/test_sickos_pack.py`, the counts in
  `tests/test_side_specific_pins.py`, and `tests/test_curseforge_pack.py`;
- the vehicle row, the Belroft download note and the trial paragraph in `README.md`, the comment
  at the top of `pack/roster.toml`, and new release notes.

`docs/releases/0.75.0-beta.13.md` stays as it is: it is history.

## What the leaving packs left behind

### In the repository

Outside the files above nothing of ours names them: no config, datapack, recipe, tag or
contract data, neither here nor on the main branches of our own mods. Among all jars of the
pack, nested ones included, the only declared dependency on one of them is UNU Civilian's on
UNU Parts. Both leave together.

### In the game

On a real server with the beta.17 pack they register about 3,300 items, all under Immersive
Vehicles' own `mts:` names, and 13 creative tabs. They add no blocks or entities under names
of their own, and no recipe or tag outside their own files. Immersive Vehicles also writes
their names into its generated `config/mtsconfig.json`, which did no harm in the test.

### In a world

Tested with real servers and worlds made for the test
([run 51855186259](https://github.com/brooswit-minecraft/sickos/actions/runs/51855186259)):
one world saved with the five packs, then a copy opened without them.

| In the copy, opened without the five packs | Result |
|---|---|
| Server start | normal, with exactly the expected 35 mods |
| Placed vehicles of the leaving packs (Belroft and Trin; 6) and a Trin decoration | gone |
| Their items in a chest, in a shulker box, in an item frame and on the ground | gone |
| Everything else: diamonds, the shulker box itself, official pack items, a placed official vehicle, an official pack block | kept |
| Log | errors about unknown items and vehicles on the first start, clean on the second |
| References left in the parts that were loaded and saved | 0 |
| **Putting the five packs back afterwards** | **brings nothing back** |

So the loss is permanent, and it happens piece by piece as each chunk is loaded and saved
again. Chunks nobody visits keep their references until somebody does.

**Which worlds are concerned.** Production runs 0.74.2, and no stable release has ever had the
five packs, so a production world should hold nothing of them. The staging world is open to
them and may hold some. Since #182 staging starts a new world with every deployment that changes
the pack, so only the time since the last one counts there, and the two-pack beta starts on a new
world too. The old one stays in the snapshot. The gate below still asks for the clean look:
#182 did not change it. Nobody has looked yet.

**Not covered by the test:** a placed UNU vehicle (only UNU items were tried), an official
vehicle carrying a real UNU or Trin part, items in a player's inventory, ender chest or
backpack, a contract that involves a leaving vehicle, and the client's side.

## The gate before the trial packs leave

`make pack-check` refuses a roster that lacks any of the five trial packs until the pull
request also carries a clean inventory of staging's world, in `pack/world-inventory.json`. The
same check runs on the pull request, before a release is built and before every deployment. It
only refuses. Nothing here removes a pack, deletes, repairs or converts anything.

The inventory comes from `scripts/find_pack_references.py`. It only reads, and needs nothing
but Python:

```sh
python3 scripts/find_pack_references.py /path/to/a/COPY/of/world --json result.json
# 0 = clean, 3 = found something, 2 = something could not be read, so not clean
```

It lists every place where the world still names one of the five packs, with the kind of
thing it is (placed vehicle, vehicle part, placed decoration, block, item, other entity) and
where it is: loose or in containers, in containers inside containers, in players' inventories,
in vehicles and in other mods' saved data.

The gate stays closed when the inventory

- is missing, or was made by another version of the script;
- names a single thing of the five packs;
- could not read everything: a damaged piece of land, a region file or a moving structures file
  that was cut short or whose table of places is torn (half an entry, a place past the end, two
  chunks in one place), a closed folder, a link, a kind of file the script doesn't know, or a
  world that changed while it was being read;
- comes from a world where the five packs never ran, because that isn't staging's.

Two mentions don't count, because they are records and not things in the world: the list of
installed mods in `level.dat`, and players' statistics. Both are reported apart.

**What a person still has to see to.** The gate can't know which copy was read or when. The
copy must be of the stopped staging world, or a backup made while it was stopped, and the look
is repeated on the last backup before the merge. The result also counts region files of no bytes.
The game leaves some itself, but so does a failed copy: that number must be the same in the
original. A server that was killed instead of stopped leaves files that end inside a sector, and
those are refused too: take a copy after a clean stop.

A clean record holds only counts and a checksum of the world. A record with findings holds
players' coordinates: **never commit that one**, this repository is public.

**If it finds something**, the packs stay. The owner decides: take those things out by hand in
the game and look again, or keep that world aside untouched and let staging start a new one
while it still runs the five packs. There is no way to accept the loss.

## Order of work

Each step waits for the one before it. No step deletes a world, a save or an old release.

1. **Look at staging's world**, on a copy, as the gate above describes. Somebody with access to
   the host does it. A first look can happen now, so that there is time to deal with findings.
2. **The car pack's first release**, with the facts listed above.
3. **Two-pack beta for staging**, as one reviewed pull request with only that change. Before
   its review: a copy of a beta world opened without the five packs, a new world, and a real
   client joining, all on the exact files. Before its merge: a fresh backup of the staging
   world, and the gate's clean inventory of that backup. This beta is also the first place
   where the cars can be judged beside the official set alone.
4. **The gates below**, played and measured on that beta or a later one.
5. **`0.75.0-rc.1`**: version, title and notes only, on the same files as the accepted beta.
   It is the last merge to `main` until its promotion is over, because a later staging
   deployment, even one that only moves the recorded commit, ends the permit's match.
6. **Final production playtest** along the one-time path in
   [server-deployment.md](server-deployment.md). The host's receiver update and the permit
   each need the owner's own yes. Neither has been given.
7. **Stable**, only after that.

The five-pack candidate prepared earlier was never pushed and won't be.

## Phase 1 gates

A gate closes on its own evidence, never on that of another one. "Proven" means a run or a
person showed it on the named files.

| Gate | Proven so far | Open |
|---|---|---|
| **1. Every original car accepted** beside the official set only | nothing accepted yet; Tayne is refining the V11 art | V9's photo, feel and compatibility check; the pack's release; Tayne's acceptance car by car |
| **2. Cockpits and customizable instruments** | on V9 all 8 cars drive under power and 38 selectable instruments work in the game (Tayne's native test, reported by JW) | how they look and feel, on the published pack |
| **3. Functional matched physics** | the test harness runs ([51852026315](https://github.com/brooswit-minecraft/dynamic-immersive-vehicles/actions/runs/51852026315)); two civilian planes taxi and brake level ([51849638480](https://github.com/brooswit-minecraft/dynamic-immersive-vehicles/actions/runs/51849638480)) | steering: the quad still ends upside down twice, the Silver stays upright ([51854157982](https://github.com/brooswit-minecraft/dynamic-immersive-vehicles/actions/runs/51854157982)); hills: coupled trailers don't reach the ramp, and the braked quad still slides 14.2 blocks downhill ([51855249457](https://github.com/brooswit-minecraft/dynamic-immersive-vehicles/actions/runs/51855249457)); no flight has passed; none of it done with the Sickos cars |
| **4a. Contracts: accounting and restart** | the open job, parcel and scores survive a restart, and a delivery pays exactly once ([51852713418](https://github.com/brooswit-minecraft/sickos/actions/runs/51852713418)); bounty, circuit and race count and pay by the rule, and a bounty survives a restart ([51871928228](https://github.com/brooswit-minecraft/sickos/actions/runs/51871928228)) | the same on the candidate's exact files |
| **4b. Contracts: natural journeys** | on foot with a real client, no command moving it: local delivery, circuit, bounty and next-village delivery ([51884887098](https://github.com/brooswit-minecraft/sickos/actions/runs/51884887098)); a supply expedition, which founds a trading post, with a restart ([51905945210](https://github.com/brooswit-minecraft/sickos/actions/runs/51905945210)); on beta.25 as released, with monsters on, a rank 3 regional delivery (2,777 blocks planned, 3,407 walked) between two places that had no village, finished in 1,211 of its 9,600 contract seconds (1,221 seconds walking), paid 106 emeralds and scored 17,483 by the rule; its score and pay kept over a restart ([52360750702](https://github.com/brooswit-minecraft/sickos/actions/runs/52360750702)). That run was on easy, with the time held at day and the weather held clear, over a route chosen because it can be walked, and no monster came near | every journey by car; a person's own played check |
| **4b2. Contracts: rank 2** (its own line; a natural journey does not stand in for it) | with contracts 0.1.0-beta.3 on beta.24, a real client reached rank 2 by three finished jobs, and three local deliveries were paid by the rule while the player was rank 2 ([52190284378](https://github.com/brooswit-minecraft/sickos/actions/runs/52190284378), whose later race was not finished); the code of 0.1.0-beta.4, tried in the full beta.24 pack before its release, opened rank 2 boards with jobs at the places its new rule names, and the places stayed the same over a restart; with 0.1.0-beta.4 as released, in beta.25, three local deliveries were finished on foot and paid by the rule while the player was rank 2 (26, 20 and 28 blocks planned; not rank-2 regional-ring deliveries) ([52346497415](https://github.com/brooswit-minecraft/sickos/actions/runs/52346497415)); with 0.1.0-beta.5 as released, in beta.36, a real client took the neighbor delivery that opens at rank 2 and finished it on foot, to the first place of ring 2 in the rule's order; it was paid by the rule, and the finished jobs, scores and pay were kept over a restart ([53001627648](https://github.com/brooswit-minecraft/sickos/actions/runs/53001627648); conditions and limits in [the record](contracts-rank2-beta36-evidence.md), which waits for independent review) | finish a rank-2 destination-ring delivery and verify rank progression, accounting and restart on the candidate's exact files |
| **4c. Contracts: bounty** | taken, killed, counted and paid, by command ([51871928228](https://github.com/brooswit-minecraft/sickos/actions/runs/51871928228)) and on foot ([51884887098](https://github.com/brooswit-minecraft/sickos/actions/runs/51884887098)) | John's sign-off |
| **4d. Contracts: race and circuit** | circuit paid by command and on foot, same runs; a full race paid while commands moved the player, and an expired job paid nothing ([51871928228](https://github.com/brooswit-minecraft/sickos/actions/runs/51871928228)); on beta.25 as released, with monsters on, a race of 2,234 blocks planned (2,549 walked) was finished on foot in 815 of its 1,800 seconds, paid 93 emeralds and scored 4,468 by the rule ([52346497415](https://github.com/brooswit-minecraft/sickos/actions/runs/52346497415)). That run was on easy, with the time held at day and the weather held clear, over a route chosen because it can be walked, and no monster came near. The overall run failed at a later regional parcel handover; this is evidence for the completed race, not a green full-pack journey suite. An earlier race on beta.24 with monsters switched off ([52196598399](https://github.com/brooswit-minecraft/sickos/actions/runs/52196598399)) is only a baseline | a race at night, or with monsters that do attack; a race of ordinary length by car |
| **4e. Contracts: multiplayer** | two players on one server: separate jobs, each paid once, one shared leaderboard ([51871928228](https://github.com/brooswit-minecraft/sickos/actions/runs/51871928228)) | two people playing it |
| **5. Release safeguards** | an ordinary beta can't reach production; the one-time path is merged and tested in this repository (#163); a 0.74.2 world opens in the 0.75 pack (#162) | the receiver on the host is still the older one; no permit; that path has never run against the real host; the 0.74.2 upgrade check on the candidate's exact files |
| **6. World data** | what the leaving packs do to a world, above; the gate that keeps them in until staging's world is clean | the look at staging's world itself |

Gates 1, 2, the driving parts of 4b and 4d, and the driving feel in 3 need people. An automated
run closes no gate by itself: Dynamic Contracts also needs John's sign-off.

Dynamic Contracts counts on being installed when a world is first made. What it adds to new
land is not added to land that was made before it came, so its gates are shown on fresh,
disposable worlds, and older saves stay as they are.

## Done apart from this: Dynamic Foliage for Passable Foliage

Since 0.75.0-beta.26 (#180) the pack carries Dynamic Foliage 0.1.1 in place of Passable Foliage,
and Kiwi left with it, because no other mod needs it. It was its own staging pull request and is
not one of the gates above. The candidate takes it over as pinned. It reaches production only
with the candidate.

Production's worlds were made with Passable Foliage. The check that opens a 0.74.2 world in the
new pack passed with the swap. Dynamic Foliage keeps the `leaf_walker` enchantment for gear that
already has it, but not the recipes; that is from its release notes. Gear with that enchantment
in an upgraded world has not been looked at with Dynamic Foliage in the pack.
