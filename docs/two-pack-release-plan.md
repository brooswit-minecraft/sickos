# Plan: the two-pack release candidate

**For review. Nothing here is approved, pinned or started.** Written December 25, 2026
from Sickos 0.75.0-beta.17 (`2cbf0ec8095bc5e3b6f2ca738f833954fc3aa677`).

The final Sickos carries two vehicle packs: the **MTS Official Content Pack** (the
Official Vehicle Set, V29) and the original **Sickos car pack**. The five packs on staging
since beta.13 (UNU Civilian, UNU Parts, Trin Civil, Trin Parts, Belroft) were a trial. They
were not accepted for the release and leave the roster. They stay compatibility targets for
Dynamic Immersive Vehicles, tested in disposable profiles only.

This plan changes no pin, setting, server or world. Until its step 3 is reviewed and
merged, staging keeps the roster it runs now. Production stays on 0.74.2 throughout.

## The candidate's roster

| | Now (beta.17) | Two-pack candidate |
|---|---|---|
| Vehicle packs | Official Content Pack V29 and the five trial packs | Official Content Pack V29, Sickos car pack |
| Vehicle mods | Immersive Vehicles 24.0.0, Dynamic Immersive Vehicles, Sable | same mods; Dynamic Immersive Vehicles at the release that passes the physics gate |
| Everything else | as pinned | as pinned, plus whatever reviewed pins staging has taken by then |
| Files, client / server | 37 / 32 | 33 / 28 |

The Sickos car pack has no repository or release I could find in `brooswit-minecraft` yet,
so its line can't be written. The pin needs from it:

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

### The check to run on a copy

`scripts/find_pack_references.py` lists every place where a saved world still names the five
packs: blocks, containers, nested containers, vehicles and their parts, players, saved data.
It only reads, needs nothing but Python, and says so when it could not read something.

```sh
python3 scripts/find_pack_references.py /path/to/a/COPY/of/world --json result.json
# 0 = nothing found, 3 = found, 2 = something could not be read, so not clean
```

The list of installed mods inside `level.dat` names the packs as long as they are installed.
That entry alone is harmless.

## Order of work

Each step waits for the one before it. No step deletes a world, a save or an old release.

1. **Look at staging's world.** Somebody with access to the host copies the stopped or backed
   up world and runs the check on the copy. If it finds something, the owner decides what
   happens to it before step 3: remove it by hand first, accept the loss, or keep that world
   aside and start staging on a new one.
2. **The car pack's first release**, with the facts listed above.
3. **Two-pack beta for staging**, as one reviewed pull request with only that change. Before
   its review: a copy of a beta world opened without the five packs, a new world, and a real
   client joining, all on the exact files. Before its merge: a fresh backup of the staging
   world. This beta is also the first place where the cars can be judged beside the official
   set alone.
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
| **1. Every original car accepted** beside the official set only | nothing | the pack's release, then Tayne's acceptance car by car |
| **2. Cockpits and customizable instruments** | nothing | all of it, for each car |
| **3. Functional matched physics** | the test harness runs ([51852026315](https://github.com/brooswit-minecraft/dynamic-immersive-vehicles/actions/runs/51852026315)); two civilian planes taxi and brake level ([51849638480](https://github.com/brooswit-minecraft/dynamic-immersive-vehicles/actions/runs/51849638480)) | the quad's roll-over after the ramp (handling, or the edge of the test floor: being checked); loaded trailers moving under braking on a slope; the coupled trailer fix's review; no flight has passed; none of it done with the Sickos cars |
| **4a. Contracts: accounting and restart** | the open job, parcel and scores survive a restart, and a delivery pays exactly once ([51852713418](https://github.com/brooswit-minecraft/sickos/actions/runs/51852713418)) | the same for bounty, race and circuit |
| **4b. Contracts: natural journeys** | nothing; in the runs a command moved the player | board to delivery between natural villages, on foot and driving: local, neighbor village and regional, and a supply expedition |
| **4c. Contracts: bounty** | the board offers one | taking, killing, counting, paying |
| **4d. Contracts: race and circuit** | the board offers a circuit | checkpoints, deadline, paying |
| **4e. Contracts: multiplayer** | nothing | two players on one server: separate jobs, no double pay, shared leaderboard |
| **5. Release safeguards** | an ordinary beta can't reach production; the one-time path is merged and tested in this repository (#163); a 0.74.2 world opens in the 0.75 pack (#162) | the receiver on the host is still the older one; no permit; that path has never run against the real host; the 0.74.2 upgrade check on the candidate's exact files |
| **6. World data** | what the leaving packs do to a world, above | step 1's look at staging's world |

Gates 1, 2, 4b and the driving feel in 3 need people. The accounting parts of 4c, 4d and 4e
can be shown by automated runs first.

## Later and separate: Dynamic Foliage for Passable Foliage

Dynamic Foliage is meant to be in the final roster. It is not one of the gates above and
doesn't hold them up. **Nothing is pinned now:** it has no release, and Passable Foliage stays
until it has an exact, reviewed one. Then it gets its own staging pull request, not combined
with the two-pack change, and never reaches production before phase 1 is signed off.

**Kiwi can leave with Passable Foliage.** All jars of beta.17 were opened, nested ones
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
