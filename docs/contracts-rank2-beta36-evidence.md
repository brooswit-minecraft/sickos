# Evidence: a rank 2 delivery and a restart on 0.75.0-beta.36

**For independent review. This accepts nothing and changes no gate.** It records one automated run,
on December 31, 2026, for row 4b2 of [the two-pack plan](two-pack-release-plan.md). That gate stays
open: it asks for the same on the release candidate's exact files, and beta.36 is not the candidate.

**In short:** on the released beta.36 pack, a real Minecraft client reached rank 2 through three local
deliveries. It then took the "Neighbor delivery" that opens at rank 2, walked it, handed the parcel to
a villager and was paid 33 emeralds with a score of 8,851, both as the mod's rule says. After a server
restart the four finished jobs, their scores and the emeralds were unchanged.

## Where it comes from

| | |
|---|---|
| Run | [53001627648](https://github.com/brooswit-minecraft/sickos/actions/runs/53001627648), 16:41:35 to 17:05:59 UTC, conclusion success |
| Test code | commit [`266f55dcd866440767f0388c7a3e9ceb03e49dd2`](https://github.com/brooswit-minecraft/sickos/tree/266f55dcd866440767f0388c7a3e9ceb03e49dd2) on the throwaway branch `claude/contracts-check`, which is never merged; the walk is `scripts/walk_contracts.py` |
| Its pack files | the same as beta.36's: against `acb6c95` that commit changes only workflows, scripts and test fixtures |
| What was kept | the job's log only. The run uploaded no artifacts. The log holds the test's results, the client's chat, the last 1,500 server lines and four screenshots as text. The world, its saved contract file and the full logs were not kept |

GitHub deletes logs after a while, so the lines this record rests on are copied at the end.
Times below are UTC.

## Exact files

| | |
|---|---|
| Sickos | 0.75.0-beta.36, tag `v0.75.0-beta.36` = `acb6c952190bb65639d7f25e9b0690500bd9b0fb` |
| `Sickos-0.75.0-beta.36.mrpack` | SHA-256 `b9d57e4ca18c485d5eab7a786716ee0c293efd2fd0b9b48c33797244605d54e8` (the release's file; the run installed from the same pins with packwiz, not from this file) |
| `pack/client-manifest.json` | 38 files, SHA-256 `6bc91728595faa230e44311b0a2599d9b73a2d21575b8ffba20465a28acffb3a` |
| `pack/server-manifest.json` | 31 files, SHA-256 `26a893db16576130c7cd3192e59557f827e9c4d3decf810e424923182782064a` |
| Minecraft, NeoForge, Java | 1.21.1, 21.1.268, Temurin 21.0.13.1 |
| Dynamic Contracts | 0.1.0-beta.5, `dynamiccontracts-0.1.0-beta.5.jar`, SHA-256 `07f9450797bd968906894c60a730b159d4e8af5f463d78b4bee7f1fe1d49aeda`; the run checked that client and server had this same file |

The two manifests name and hash every other file. Those that shape the land and the walk:
FreeTerraForged 1.0.0, Layered Block Generation 0.10.0, Layered Blocks 0.14.4, Layered Block
Slopes 0.1.0, Layered Block Vanilla Immersion 0.8.0, Layered Blocks Flowing Fluids Immersion 0.3.0,
Flowing Fluids 1.0.8, Dynamic Atmosphere 1.20.0-alpha.1, Dynamic Despawn 0.4.0, Dynamic
Foliage 0.1.1, Nether Depths 0.5.1, Dynamic Immersive Vehicles 0.1.0-experimental.10, Sable 2.0.7.
The five trial vehicle packs were still in.

## Conditions

- **World:** new and disposable, level seed `sickos`, FreeTerraForged's default preset, on a GitHub
  runner. The server loaded exactly the 47 expected mod ids.
- **Player:** one real client moved by key presses and mouse movement, in survival. It is a program,
  not a person playing. The test's own client mod reports where the player is and which way is open.
- **Set by command before the first job:** the player was put in the start village, a Dispatch Board
  was placed there at -1628 105 32, and the player got iron armor, an iron sword and 32 steaks.
- **Set by command between jobs:** the time went back to morning before each job. After the third job,
  daylight and weather were stopped, so the long walk was by day and in clear weather.
- **During a job:** the test sends the server only questions and saves, and it fails if a job needs
  anything else.
- **Difficulty:** easy, monsters on. None came near.
- **Route:** the start village was chosen. Of 20 natural villages it had the shortest way to its
  ring 2 place, without sea in between.

## The four jobs

| Job | Rank when taken | Planned / walked, blocks | Contract time | Score | Emeralds |
|---|---|---|---|---|---|
| Local delivery | 1 | 36 / 56 | 48 of 1,200 s | 2,409 | 3 |
| Local delivery | 1 | 35 / 44 | 21 of 1,200 s | 2,465 | 3 |
| Local delivery | 1 | 34 / 75 | 49 of 1,200 s | 2,408 | 3 |
| **Neighbor delivery** | **2** | **922 / 1,578** | **529 of 4,800 s** | **8,851** | **33** |

For each job the test worked out score and pay from the numbers in the mod's own data files and
compared them with the saved score, the chat and the emeralds in the bag. All were equal. For the
neighbor delivery: score 100 base + 184 for distance + 25 for rank + 8,542 for 4,271 seconds left;
pay (6 + 922 × 0.025) × 1.15, rounded, is 33.

**Rank:** the game's own message says rank 1 after the second job and rank 2 after the third.
The neighbor delivery, which needs rank 2, was not on the board for the first three jobs and was there
at the next opening. The saved job says it was accepted at rank 2.

**Destination:** -2072 -776, two village regions away. It is number 1 of ring 2's 16 places in the
rule's fixed order, 544 blocks from the nearest sea, so no place was passed over. The survey before
the run found no natural village there.

**Walk:** 537 seconds. The longest single step was 0.48 blocks, health ended at 20, and the
only teleport in the kept server log is the setup one at 16:50:18, before the first job. The server
stalled twice and put the player back ("moved too quickly", 16:55:20 and 16:57:47).

**Handover:** one parcel was in the bag from the pickup to the handover, and none after it. The villager
who took it had the dispatcher's job. That fits the board, bell and villager that contracts
0.1.0-beta.4 and later put at village places without a village, but the run did not record the
blocks there.

## Save and restart

| Time | What the log shows |
|---|---|
| 17:03:38 to 17:03:39 | job paid, 42 emeralds in the bag, game saved; the saved contract file is read: 4 finished jobs, 4 scores, none open |
| 17:03:41 to 17:03:43 | the server stops and saves all dimensions |
| 17:04:16 | a new server process is ready with the same world |
| 17:05:12 | the same player joins at the delivery's end point |
| 17:05:52 | the game is saved and the contract file is read again: 4 finished jobs, the same 4 job ids with the same scores, none open, 42 emeralds |

42 is 3 + 3 + 3 + 33, so nothing was lost or paid twice.

## What this does not show

- **The candidate.** The files will differ: no trial packs, the Sickos car pack, newer pins.
- **An open rank 2 job over a restart.** The restart came after the pay. No parcel was on its way.
- **Night, bad weather, or a monster that attacks.** Nor any difficulty above easy.
- **An ordinary route.** This one was picked because it can be walked, and it was one route, once.
- **Cars, two players, or a person playing.** None of these took part.
- **The regional delivery.** It opens at rank 3 and has its own line, 4b.
- **An old world.** Boards at empty village places exist only in land made with the mod installed.
- **John's sign-off.** This doesn't replace it.

Seen on the way, cosmetic: the screen shows the raw text `gauge.dynamicvehicles.danger.low`, because
Dynamic Contracts 0.1.0-beta.5 has no wording for it.

## Lines from the log

Copied unchanged, except that the date is dropped and "…" marks a cut.

```text
16:46:20 RESULT Sickos 0.75.0-beta.36 as released, with its own pinned Dynamic Contracts: {'07f9450797bd968906894c60a730b159d4e8af5f463d78b4bee7f1fe1d49aeda': 'dynamiccontracts-0.1.0-beta.5.jar'}
16:51:56 RESULT Local delivery finished on foot at rank 1: score 2409 (by the rule 2409), received 3 (by the rule 3), 36 blocks planned, 48s of 1200s
16:52:37 RESULT Local delivery finished on foot at rank 1: score 2465 (by the rule 2465), received 3 (by the rule 3), 35 blocks planned, 21s of 1200s
16:53:44 RESULT Local delivery finished on foot at rank 1: score 2408 (by the rule 2408), received 3 (by the rule 3), 34 blocks planned, 49s of 1200s
16:54:38 RESULT the board offers: [('Monster bounty', 196, 11), ('Local circuit', 623, 21), ('Local delivery', 32, 3), ('Neighbor delivery', 922, 33), ('Found a trading post', 545, 32)]
16:54:40 RESULT the delivery: 922 blocks, to -2072 -776 (no village known); number 1 of the ring's 16, passed over in the sea: {}
16:54:52 RESULT the parcel is in the bag
17:03:37 RESULT Neighbor delivery: the server stalled and set the player back 2 times: […]
17:03:37 RESULT Neighbor delivery: 1578 blocks on foot in 537s, longest single step 0.48, health 20, no command moved anybody
17:03:38 RESULT Neighbor delivery finished on foot at rank 2: score 8851 (by the rule 8851), received 33 (by the rule 33), 922 blocks planned, 529s of 4800s
17:03:39 RESULT 4 jobs from the board to the pay, all on foot, one score and one pay each; the long one monsters-on, 0 monsters met
17:05:52 RESULT after a restart: 4 jobs, 4 scores, none open, 42 emeralds as before
17:05:55 RESULT walked contracts: everything above held
```

The client's chat and the server at the end of the delivery:

```text
[17:02:41] [CHAT] Deliver parcel to a local villager
[17:02:49] entity.minecraft.villager.dynamicvehicles.dispatcher has the following entity data: [-2073.4715620841453d, 95.0d, -784.3143073170859d]
[17:03:37] [CHAT] Contract complete: Neighbor delivery — score 8851
[17:03:37] [CHAT] Reward: 33 emeralds. Rank 2
[17:03:38] Found 42 matching item(s) on player Courier
```
