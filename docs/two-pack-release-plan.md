# Plan: the two-pack release candidate

**For review. Nothing here is approved, pinned or started.** Written December 25, 2026
from Sickos 0.75.0-beta.18 (`efef7cb9d4229b331462d07e25a2ac98d6f71e40`).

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

| | Now (beta.18) | Two-pack candidate |
|---|---|---|
| Vehicle packs | Official Content Pack V29 and the five trial packs | Official Content Pack V29, Sickos car pack |
| Vehicle mods | Immersive Vehicles 24.0.0, Dynamic Immersive Vehicles, Sable | same mods; Dynamic Immersive Vehicles at the release that passes the physics gate |
| Everything else | as pinned | as pinned, plus whatever reviewed pins staging has taken by then |
| Files, client / server | 37 / 32 | 33 / 28 |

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
five packs, so a production world should hold nothing of them. The staging world has been open
to them since beta.13 and may hold some. Nobody has looked yet.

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
| **4a. Contracts: accounting and restart** | the open job, parcel and scores survive a restart, and a delivery pays exactly once ([51852713418](https://github.com/brooswit-minecraft/sickos/actions/runs/51852713418)) | the same for bounty, race and circuit |
| **4b. Contracts: natural journeys** | nothing; in the runs a command moved the player | board to delivery between natural villages, on foot and driving: local, neighbor village and regional, and a supply expedition |
| **4c. Contracts: bounty** | the board offers one | taking, killing, counting, paying |
| **4d. Contracts: race and circuit** | the board offers a circuit | checkpoints, deadline, paying |
| **4e. Contracts: multiplayer** | nothing | two players on one server: separate jobs, no double pay, shared leaderboard |
| **5. Release safeguards** | an ordinary beta can't reach production; the one-time path is merged and tested in this repository (#163); a 0.74.2 world opens in the 0.75 pack (#162) | the receiver on the host is still the older one; no permit; that path has never run against the real host; the 0.74.2 upgrade check on the candidate's exact files |
| **6. World data** | what the leaving packs do to a world, above; the gate that keeps them in until staging's world is clean | the look at staging's world itself |

Gates 1, 2, 4b and the driving feel in 3 need people. The accounting parts of 4c, 4d and 4e
can be shown by automated runs first.

## Later and separate: Dynamic Foliage for Passable Foliage

Dynamic Foliage is meant to be in the final roster. It is not one of the gates above and
doesn't hold them up. **Nothing is pinned now:** it has no release, and Passable Foliage stays
until it has an exact, reviewed one. Then it gets its own staging pull request, not combined
with the two-pack change, and never reaches production before phase 1 is signed off.

**Kiwi can leave with Passable Foliage.** All jars of beta.17 were opened (beta.18 changes only
Layered Block Generation), nested ones
included: 154 on the client, 70 on the server
([run 51855889424](https://github.com/brooswit-minecraft/sickos/actions/runs/51855889424)).
Only Passable Foliage declares Kiwi or uses its code. The one other mention is a word in a
language file of Pam's HarvestCraft 2 Crops. No shipped setting names Kiwi. The same check is
repeated on the exact files of that pin, because Dynamic Foliage must not need Kiwi either.

**One thing the swap may cost:** Passable Foliage also adds an enchantment, `leaf_walker`, with
recipes for it and for its book. Gear and books that carry it are expected to lose it. That is
read from its files, not tested.

Files it touches: `pack/roster.toml`, `pack/curseforge.toml`, the generated files, `ALLOWED`,
the library list in `tests/test_sickos_pack.py`, two rows in `README.md`, release notes.

Before its review, on the exact files:

- a copy of an existing world, with leaves, leaf-walker gear and mobs in trees, opened with
  the swap and restarted: only what is named above may change;
- a new world and a real client joining;
- walking, falling and driving through leaves, for players, mobs and vehicles.
