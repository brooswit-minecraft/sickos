# Sickos

A lean Minecraft **1.21.1 / NeoForge** modpack for a **new world**: Brooswit's layered
terrain, atmosphere, vehicles and Nether mods with FreeTerraForged, Create and a few
extras. See [CONTRIBUTING.md](CONTRIBUTING.md) for version categories and the automated
release process.

> **0.74.0 is a breaking release.** It is a different set of mods from 0.73.0. Do not
> open an older Sickos world with it: every block and item of a removed mod would be lost.
> Make a new instance and a new world, and keep the old instance for old worlds.

## The mods

34 logical mods, picked by John, and the 3 libraries they require. The new experimental
observability mod uses separate matching client and server artifacts (37 client files, 32 server). Exact versions, hashes and
sources are in [pack/roster.toml](pack/roster.toml); the generated
[client](pack/client-manifest.json) and [server](pack/server-manifest.json) manifests list
what each side gets.

| Group | Mods |
|---|---|
| Layers | Layered Blocks, Layered Block Slopes, Layered Block Generation, Layered Block Vanilla Immersion, Layered Blocks Flowing Fluids Immersion |
| World | FreeTerraForged, Nether Depths, Flowing Fluids, Dynamic Atmosphere (prerelease) |
| Vehicles | Immersive Vehicles, MTS Official Content Pack (its vehicles), Dynamic Immersive Vehicles (experimental), Sable, UNU Civilian, UNU Parts, Trin Civil, Trin Parts, Belroft Transport Empire (staging-only trial) |
| Create | Create, Create Diesel Generators, Create Power Grid |
| Food | Pam's HarvestCraft 2 Food Core, Crops, Trees, Food Extended |
| Play | Dynamic Backpacks, Dynamic Despawn, Dynamic Contracts (beta), Passable Foliage |
| Optional diagnostics | Sickos Observability (experimental; disabled by default) |
| Client only | Distant Horizons, Xaero's Minimap, Xaero's World Map, Default Options |
| Libraries | Architectury API (for Power Grid), Kiwi (for Passable Foliage), Balm (client only, for Default Options) |

New client profiles start with both vanilla and Distant Horizons clouds disabled, so Dynamic Atmosphere's clouds can be seen without overlapping layers. Default Options only seeds missing settings files, leaving existing profiles' chosen graphics settings intact. On an existing profile, turn vanilla Clouds off in Video Settings and disable cloud rendering in Distant Horizons' graphics settings.


Sable already contains its Companion library. Our own mods come from their GitHub
releases, the others from their authors' own Modrinth files, except MTS Official Content Pack and Belroft Transport Empire, downloaded from CurseForge.
The five newly added vehicle packs are experimental staging-only content; generic DIV settings are unchanged, and driving gameplay remains untested. Do not promote this beta to production until reviewed.

## Install

Use a new, empty instance, with Java 21.

- **Prism Launcher:** download `Sickos-<version>.mrpack` from the
  [release](https://github.com/brooswit-minecraft/sickos/releases), then **Add Instance >
  Import**.
- **packwiz:** point
  [packwiz-installer](https://packwiz.infra.link/tutorials/installing/packwiz-installer/)
  at this repository's `pack.toml` for the release's tag. Use `-s server` on a dedicated
  server; it leaves the client-only mods out.

### CurseForge

There is no CurseForge version yet. `make curseforge` exports one, naming every file by its
CurseForge number and holding no mods, but it refuses while any exact client file of the pack isn't
on CurseForge. `python3 scripts/curseforge_pack.py report` lists which are and which aren't,
from [pack/curseforge.toml](pack/curseforge.toml).

## Make a FreeTerraForged world

FreeTerraForged only shapes a world that has one of its presets. Without one you get
ordinary Minecraft terrain.

1. **Create New World**, then the **World** tab.
2. Keep **World Type: Default** and press **Customize**.
3. Pick a preset, press **Done** and create the world.

FreeTerraForged 1.0.0 has no such screen on a dedicated server. Make the world once in
singleplayer, then copy its `datapacks/freeterraforged-preset.zip` into the new server's
`world/datapacks/` **before the first start**.

The pack turns on Nether Depths' Nether floor in the bottom 64 blocks of the Overworld
(`config/netherdepths-overlay-server.toml`), because it is off by default. Change that file
before you make a world; chunks that already exist keep what they have.

---

Most of what follows is inherited from the
[schematic](https://github.com/brooswit-minecraft/schematic) template, kept so future
`git merge template/main` pulls stay cheap. Sickos removed `server-update.yml` and
`modrinth-sync.yml` on purpose, so keep them removed when you merge the template (see
[No hosted server](#no-hosted-server)).

## Modrinth listing (retired)

Sickos is no longer published on Modrinth, and nothing updates that listing
after a merge any more. `.modrinth/` keeps its last text. The third-party mods
this pack uses are still downloaded from their authors' own Modrinth pages.

---

# schematic

A [packwiz](https://packwiz.infra.link) modpack **template** for Minecraft **1.20.1 /
Forge** (both are defaults you can change) — clone it, edit a couple of fields, and you
have a modpack project that validates and builds itself on every push, with release and
server-update automation available too. CI, release, and server-update are provided as
**reusable GitHub Actions workflows**, called — from the thin stubs already sitting in
this repo — at their upstream location in this template, pinned `@v1`, so you get all
three without writing any workflow logic yourself.

[brooswit-factory/schematic-example](https://github.com/brooswit-factory/schematic-example)
is the living example built from this template: a real pack (starting from the [Create](https://modrinth.com/mod/create)
mod) that began life as a clone of this repo. Look there for what a filled-in version of
this template looks like.

## Getting started

```sh
git clone https://github.com/brooswit-minecraft/schematic.git <yours>
cd <yours>
git remote rename origin template
git remote add origin <your repo url>
git push -u origin main
```

`template` stays as the upstream you can pull future improvements from (see
[Updating from the template](#updating-from-the-template) below); `origin` becomes your
own repo.

## Rename checklist

Almost nothing to rename. Edit the pack identity in `pack.toml`:

```toml
name = "my-modpack"      # -> your pack's name
author = "your-name"     # -> you
```

and, if you want a Minecraft version or mod loader other than the defaults, the
`[versions]` block (`minecraft`, `forge`) too — the reusable workflows derive the
Modrinth game-versions/loaders from these.

Then regenerate the index and commit:

```sh
make refresh
git add pack.toml index.toml
git commit -m "Rename pack"
```

That's it. The build artifact name (`<name>-<version>.mrpack`) is derived from
`pack.toml` automatically, and so are the Modrinth game version and loader it publishes
under — nothing to rename in the Makefile or the workflows. (Sickos itself no longer
publishes to Modrinth; see [Releasing](#releasing).)

Nothing under `.github/workflows` needs editing or deleting — see
[Template-only files](#template-only-files) below for why.

Verify with `grep -ri schematic .`: the only remaining hits should be this README, the
`uses: brooswit-minecraft/schematic/.github/workflows/reusable-<name>.yml@v1` line in
each of `ci.yml`, `release.yml`, and `server-update.yml`, and the
`if: github.repository == 'brooswit-minecraft/schematic'` guard in `tag-v1.yml`. **Leave
all of those alone** — the `uses:` lines point at this project's upstream reusable
workflows, not at your own pack, and the `tag-v1.yml` guard is what keeps that
template-only file from creating a tag in your repo (see
[Template-only files](#template-only-files) below). Renaming any of them will break the
thing they exist to do.

Optionally, you can also replace the copyright holder in `LICENSE` with your own name —
that's not required for anything to work; it's your call whether the template's MIT
license and holder should carry over to your fork.

## Updating from the template

### Pulling template changes

This repo keeps evolving — Makefile fixes, README clarifications, improvements to the
reusable workflows. Pull those into your own pack with:

```sh
git fetch template
git merge template/main                                  # expect conflicts
git checkout ORIG_HEAD -- pack.toml index.toml mods      # your pack content wins, conflicted or not
git checkout --theirs -- <other conflicted files you have not customised>
make refresh
git add -A
git commit
```

`ORIG_HEAD` is your branch tip as it was immediately before the merge — checking out
`pack.toml`, `index.toml`, and `mods/` from it restores **your own content** there no
matter what happened during the merge.

That last point matters: git only reports a conflict on a file **both sides changed**.
If the template deletes or changes a file you never touched — most importantly a mod
file in `mods/`, or `index.toml` — there's no conflict, and the merge silently applies
the template's version, which for a deleted mod means it's just gone with nothing to
resolve. That's the intended behaviour for tooling files (`Makefile`, workflow stubs)
that should track the template automatically, but it's exactly why the
`git checkout ORIG_HEAD -- pack.toml index.toml mods` step above is unconditional
rather than only for conflicted paths — it protects your pack content whether or not git
flagged a conflict on it.

One caveat: `git checkout ORIG_HEAD -- ...` only restores paths that existed on your
branch; it never deletes, so a file the template adds under `mods/` (such as its
placeholder `mods/.gitkeep`) is kept — harmless, because `.packwizignore` keeps it out
of the exported pack.

For the `--theirs` line, "other conflicted files you have not customised" typically
means `Makefile` — take the template's version of it unless you've made local edits
worth preserving. `README.md` is the
one file you have almost certainly customised — reconcile it by hand: keep your
pack-specific prose and fold in template improvements where they still apply. If you
previously deleted `.github/workflows/tag-v1.yml` locally and the template has since
changed it, you'll see it as a delete/modify conflict instead of a clean merge; per
[Template-only files](#template-only-files) above, you don't need to delete it in
the first place, so the simplest fix is to keep the template's version
(`git checkout --theirs -- .github/workflows/tag-v1.yml`) rather than re-deleting it.

### The pinned workflow stubs

`ci.yml`, `release.yml`, and `server-update.yml` each pin their `uses:` line to `@v1` —
a moving tag kept pointed at this repo's `main`. Fixes and improvements to the reusable
workflows they call reach your repo automatically, with **zero merge effort** on your
part.

`v1` promises backwards-compatible inputs, secrets, and variable names; anything that
would break your workflow ships as a `v2` instead. If you'd rather not receive moving
updates, pin a specific tag or commit SHA in place of `@v1` in your stub's `uses:` line.

## Template-only files

One file under `.github/workflows` is template-only, and safe to leave in place:

`tag-v1.yml` keeps the `v1` tag on **this** repo pointed at its own `main`. It is
guarded by a `github.repository` check, so it is inert in any repo cloned from this
template — the job is skipped entirely, so it creates no tag in your repo.

This repo does **not** keep local `reusable-ci.yml`, `reusable-release.yml`, or
`reusable-server-update.yml` copies. Your stubs (`ci.yml`, `release.yml`,
`server-update.yml`) call those `workflow_call` definitions **upstream**, at
`brooswit-minecraft/schematic/.github/workflows/reusable-<name>.yml@v1` — a local copy
would never run, so none is kept. Unlike `tag-v1.yml` above, these three have no guard
that makes them harmless to leave in place, so if a future `git merge template/main`
re-adds one as a delete/modify conflict (the template's own history predates this
cleanup), resolve it by deleting the file again rather than keeping the template's
version — a one-time conflict per file, not a recurring one.

`ci.yml`, `release.yml`, and `server-update.yml` are the three stubs you, as a consumer
of this template, need to care about — `tag-v1.yml` above needs no attention at all.

## Secrets & variables

Everything below is optional. With none of them set, `ci.yml` still builds and uploads
the `.mrpack` as a workflow artifact, `release.yml` still builds and attaches it to the
GitHub Release, and any workflow step that needs a secret **skips cleanly** (the run
still finishes green) when it isn't configured.

| Name | Kind | Used by | Purpose |
|---|---|---|---|
| `MODRINTH_TOKEN` | secret | `da-auto-bump.yml`, `mod-auto-bump-poll.yml` | Auth token for resolving Modrinth projects during an automated mod bump. Configured today -- rotating or revoking it stops both auto-bump mechanisms from resolving anything, surfacing as `resolution_failed`/`integrity_failure`. |
| `SICKOS_DISPATCH_APP_ID` | variable | `da-auto-bump.yml`, `mod-auto-bump-poll.yml` | GitHub App ID used to mint the push token for an automated mod bump (DA's own dispatch, or the generalized poll). Not set today. |
| `SICKOS_DISPATCH_APP_PRIVATE_KEY` | secret | `da-auto-bump.yml`, `mod-auto-bump-poll.yml` | Private key for the App above. Not set today. |
| `SICKOS_DISPATCH_TOKEN` | secret | `da-auto-bump.yml`, `mod-auto-bump-poll.yml` | Fine-grained PAT fallback push credential, used only if the App pair above is not configured. Not set today. |
| `SICKOS_AUTOBUMP_PAUSED` | variable | `da-auto-bump.yml` | Pause switch for Dynamic Atmosphere's own DISPATCH-driven bump ONLY. Does **not** pause the generalized poll below, which can also bump Dynamic Atmosphere's pin -- see `SICKOS_MODBUMP_PAUSED`. Unset today (automation runs). |
| `SICKOS_MODBUMP_PAUSED` | variable | `mod-auto-bump-poll.yml` | Pause switch for the generalized scheduled poll, covering every enrolled mod including Dynamic Atmosphere's own pin. A separate switch from `SICKOS_AUTOBUMP_PAUSED` above -- to stop ALL automated Dynamic Atmosphere bumps, both must be set. Unset today (automation runs). |

None of the three `SICKOS_DISPATCH_*` credential entries above exists in
this repository yet, so every DA dispatch today takes the fail-closed
no-credential path described in
[Automated Dynamic Atmosphere bumps](#automated-dynamic-atmosphere-bumps)
below, and the generalized poll (same credentials) takes the identical
fail-closed path described in
[Generalized mod auto-bump poll](#generalized-mod-auto-bump-poll) further
down. `SICKOS_AUTOBUMP_PAUSED` and `SICKOS_MODBUMP_PAUSED` are separate
switches, unrelated to credentials and to EACH OTHER: unset (as both are
today) or any value other than exactly `true` means that mechanism runs.
Pausing one does not pause the other -- see the dedicated sections below
for why that matters specifically for Dynamic Atmosphere, which both
mechanisms can bump.

## Releasing

`.github/workflows/release.yml` cuts a release. To publish a new version:

1. Choose the bump using [CONTRIBUTING.md](CONTRIBUTING.md), update `pack.toml`,
   refresh and validate the pack, then push the change to `main`.
2. On the pack-changing push, the workflow:
   - reads the version from `pack.toml`,
   - builds `build/<name>-<version>.mrpack` with the same `make` targets used locally
     and in CI,
   - creates the GitHub Release and version tag, attaching the `.mrpack`,
   - reads that release back to confirm it is public, complete and built from the
     pushed commit.

GitHub Releases are the only place a release goes. The workflow needs no secrets and does
not publish to Modrinth.

You can also dry-run the whole build-and-package path without creating a Release, via
`workflow_dispatch`:

```sh
gh workflow run release.yml --ref <branch> -f version=0.0.1-test
```

This builds and uploads the `.mrpack` as a workflow artifact but skips the
Release-asset step (there is no Release object to attach to).

For a release whose commit has `docs/releases/<version>.md` (e.g. an
auto-bump push, but any commit at that version qualifies), `release.yml`
passes that file to `reusable-release.yml@v1` as `notes-file` -- its
content fills the GitHub release body. A release with no such file gets
generated notes.

The accepted-change release policy -- eligibility, the durable hold
mechanism, version-concurrency and retry/idempotency handling, the
machine-readable outcome-state contract, source-revision/artifact identity,
and recovery after a partial failure -- is documented in
[docs/release-policy.md](docs/release-policy.md).

### Automated Dynamic Atmosphere bumps

This is the first (and so far only live) instance of a generalized
"a managed mod's verified release updates the pack" automation; see
[docs/mod-auto-bump.md](docs/mod-auto-bump.md) for the design shared
across any enrolled mod and an honest list of what is and is not
implemented yet.

`.github/workflows/da-auto-bump.yml` triggers on a `repository_dispatch`
sent by Dynamic Atmosphere's own release workflow
(`event_type: dynamic-atmosphere-released`), runs
`scripts/bump-dynamic-atmosphere.py`
(see [docs/da-auto-bump.md](docs/da-auto-bump.md)), and, when it prepares a
real bump, commits and pushes it to `main` -- which triggers the ordinary
`release.yml` chain above, exactly as a hand-pushed version bump would.
Full contract, exit-code mapping, and the CI wiring: see
[docs/da-auto-bump.md](docs/da-auto-bump.md)'s "CI wiring" section. Logic
lives in `scripts/da-auto-bump-dispatch.py`
(`tests/test_da_auto_bump_dispatch.py`); the workflow YAML only wires
triggers, permissions, and step outputs.

**Pause switch.** The Actions repository variable `SICKOS_AUTOBUMP_PAUSED`
is checked before anything else -- before a token is minted or anything is
checked out. Exactly `true` pauses; unset or any other value runs. This
pauses ONLY this dispatch-driven path -- it does **not** pause the
generalized scheduled poll below
([Generalized mod auto-bump poll](#generalized-mod-auto-bump-poll)),
which covers Dynamic Atmosphere's own pin too and has its own,
independent pause switch (`SICKOS_MODBUMP_PAUSED`). To stop every
automated path that could bump Dynamic Atmosphere, set both.

```sh
# Pause: decline every dispatch until unpaused.
gh variable set SICKOS_AUTOBUMP_PAUSED --repo brooswit-minecraft/sickos --body true

# Resume:
gh variable delete SICKOS_AUTOBUMP_PAUSED --repo brooswit-minecraft/sickos
```

A paused run exits successfully and does nothing else, but a paused
dispatch is **not queued** -- Dynamic Atmosphere fires this dispatch once
per version. To catch up once unpaused: use "Re-run all jobs" on the
skipped run (it re-evaluates the pause variable and reuses that dispatch's
original payload), wait for a re-delivered dispatch, or rely on the
story-3 scheduled Modrinth poll backstop. Disabling the workflow itself in
the Actions UI is a harder stop than the pause variable: it silently
**drops** dispatches sent while disabled, with nothing to re-run and
nothing queued, so prefer the pause variable.

Note: if the poll backstop (not this dispatch path) is what ends up
pinning a Dynamic Atmosphere release, it goes through the generalized
engine (`scripts/bump_mod.py`), not this one -- the README-sentence
rewrite and Migration-section extraction below are specific to this
dispatch path and do not happen on that recovery route; the generic
engine instead always flags `listing_review_required`, and a breaking
change on that route is refused outright rather than auto-published with
a placeholder (see [docs/mod-auto-bump.md](docs/mod-auto-bump.md)).

**Credentials.** A commit pushed with the default `GITHUB_TOKEN` does not
trigger `release.yml`'s push trigger, so this workflow mints its own push
token: a GitHub App token (`SICKOS_DISPATCH_APP_ID` +
`SICKOS_DISPATCH_APP_PRIVATE_KEY`, restricted to `contents: write`),
falling back to a fine-grained PAT (`SICKOS_DISPATCH_TOKEN`) if the App is
not configured. If exactly one half of the App pair is set, the run warns
loudly naming the missing half and falls back to the PAT if there is one.

**Fail-closed.** If the engine prepares a real bump and neither credential
is configured, the run fails with an error naming the exact missing
variable/secret(s), and uploads a workflow artifact holding the staged
patch, the notes file, and the summary JSON for inspection -- nothing is
pushed, and the artifact never contains a token. This is the path every
real DA release takes today, since none of the three credential names is
configured yet.

**Idempotency and concurrency.** A dispatch for an already-pinned version
exits successfully with no commit and no push. All dispatches share one
`concurrency` group with `cancel-in-progress: false`, so two dispatches
can never interleave into competing pushes -- but with
`cancel-in-progress: false`, only one *pending* run per group is kept: a
third dispatch arriving while one run is in progress and one is already
queued **replaces** the queued one. The guard prevents interleaving, not
loss; the story-3 poll backstop and Dynamic Atmosphere's own re-delivery
are the mitigation for a dropped dispatch.

**Evidence.** Every run (paused, no-op, bumped and pushed, bumped with no
credential, or failed) writes a job summary: the DA version, the Modrinth
version id, whether both hashes were verified, the category received and
which mapping rule fired, the previous and new pack version, the Modrinth
vouch-check result, the notes file path, whether `listing_review_required`
fired, and the pushed commit sha (or why there isn't one).

**Commit trailer.** A pushed bump's commit message ends with a
`DA-Auto-Bump: <da_version> <modrinth_version_id>` trailer, alone in its
own final paragraph (a blank line before it) -- this exact shape is what
`release.yml`'s `check-hold` job's trailer parser (and
`da-auto-bump-dispatch.py build-commit-message`'s own self-check) key on;
see [docs/da-auto-bump.md](docs/da-auto-bump.md)'s "Trailer format" section
for why the shape matters.

**Listing review issue.** When the engine sets `listing_review_required`
(non-mechanical listing text may now be stale -- see
[docs/da-auto-bump.md](docs/da-auto-bump.md)), the push still happens
exactly as normal; `listing_review_required` never holds or fails a push.
After a successful push, the workflow additionally opens one GitHub issue
listing the exact flagged lines so a human sees it without opening
Actions. A failure to open that issue only warns; it never fails the run.

### Generalized mod auto-bump poll

The companion to the dispatch-driven path above:
`.github/workflows/mod-auto-bump-poll.yml` runs only when started by hand
(`workflow_dispatch`). Its 20-minute schedule was removed in 0.74.0, because no
pin has an `[update]` table to follow any more. It works by asking Modrinth directly, for EVERY
enrolled pin -- Dynamic Atmosphere's own included, not only "every other
mod" -- whether a newer, compatible release exists. It exists so a mod with no
dispatch integration at all is still covered, and so a Dynamic Atmosphere
dispatch that gets dropped (replaced in the shared `mod-auto-bump`
concurrency group by a poll run -- see
[docs/mod-auto-bump.md](docs/mod-auto-bump.md)) is still recovered here
rather than lost. Logic lives in `scripts/poll-mod-updates.py` (engine:
`scripts/bump_mod.py`); the workflow YAML only wires the schedule, the
pause switch, credential selection, and the push. Full design, the
per-outcome gap classification, and an honest "what is and is not
covered" accounting: see [docs/mod-auto-bump.md](docs/mod-auto-bump.md).

**Pause switch.** The Actions repository variable `SICKOS_MODBUMP_PAUSED`
is checked before anything else, same convention as
`SICKOS_AUTOBUMP_PAUSED` above: exactly `true` pauses; unset or any other
value runs. This is a SEPARATE switch from `SICKOS_AUTOBUMP_PAUSED` --
pausing one does not pause the other, and this is the one that matters
for stopping an automated bump of Dynamic Atmosphere's own pin via this
path specifically.

```sh
# Pause: skip every scheduled run until unpaused.
gh variable set SICKOS_MODBUMP_PAUSED --repo brooswit-minecraft/sickos --body true

# Resume:
gh variable delete SICKOS_MODBUMP_PAUSED --repo brooswit-minecraft/sickos
```

A paused run is skipped entirely (nothing checked out, nothing
resolved); the next unpaused scheduled run (or a manual
`workflow_dispatch`) reconciles from scratch -- there is no dispatch
payload to lose here, unlike the DA path above, since this mechanism
polls rather than reacting to an event.

**Credentials.** Shares the exact same three credential names as the DA
dispatch path above (`SICKOS_DISPATCH_APP_ID` +
`SICKOS_DISPATCH_APP_PRIVATE_KEY`, falling back to
`SICKOS_DISPATCH_TOKEN`), with the same fail-closed behaviour: if a run
produces a real bump and no credential is configured, the job fails with
an error naming the exact missing variable/secret(s) and nothing is
pushed.

**One bump per run.** Unlike the DA dispatch path, a single poll run
makes AT MOST ONE real bump commit, then stops -- see
[docs/mod-auto-bump.md](docs/mod-auto-bump.md) for why (racing
`release.yml`'s own concurrency group). Every pin examined before that
point is still reported in the run's summary; pins after it are picked
up by the next scheduled run, not reported as any kind of failure.

## No hosted server

Nothing in this repository deploys to, restarts, configures or resets a server. The
workflows that once did (server update, tuning, world reset, save-on, demo car) were
removed with 0.74.0, because that pack must never land on an older world.
`tests/test_no_server_deploy.py` runs in CI and fails if a workflow gets a server secret, a
server tool or an unlisted shared workflow back. A server owner installs a release by hand,
with a new world.

## Active Mod Suite

[`active-suite/`](active-suite/README.md) is a separate, disposable try-out pack of the
Brooswit mods in active development, with a stable and an opt-in preview version for
Prism Launcher and packwiz. It is not part of the Sickos pack or its releases.

## Working on the pack

The mods are listed once, by hand, in [`pack/roster.toml`](pack/roster.toml). Edit it, then:

```sh
make pack        # rewrites mods/, both manifests, index.toml and pack.toml's index hash
make pack-check  # fails if anything committed differs from the roster (offline)
make pack-verify # compares every pin with its official source, the ids and dependencies
                 # inside the jars, and the exported .mrpack
```

The optional experimental `sickos-observability` release is pinned as two `[[github]]` entries with the same logical `id`, one
`side = "client"` and one `side = "server"`, from `brooswit-minecraft/sickos-observability`.
They must share tag, commit, name and one mod id, but use distinct artifact filenames and SHA-256
hashes. Packwiz pins and CurseForge listing keys use `sickos-observability-client` and
`sickos-observability-server`; each per-side manifest retains the same logical id. CurseForge's
client import names only the client file, and the two files must have distinct file IDs on the same
project. A missing server-only CurseForge file does not block the client import. The normal
published-release, exact hash and per-side dependency checks still apply. This schema change does not enable telemetry or certify absence of arbitrary embedded credentials. The client artifact
has no nested JARs or server implementation; the dedicated server artifact contains the SDK.
Telemetry is OFF by default. No credentials or telemetry endpoint are supplied by this pack.

Do not use `packwiz add`, `remove` or `update` here: the checks refuse a mod that is not on
the roster. The pins have no `[update]` table, so the automatic updaters below can't move
them. CI also installs the pack with packwiz and Prism Launcher and starts a fresh
FreeTerraForged world on a throwaway server (`.github/workflows/sickos-pack.yml`). A second
throwaway server opens a world made by the last stable release, to show that worlds carry over.

```sh
make check     # fails if the committed index.toml is stale
make refresh   # rewrite index.toml after changing files by hand
make build     # -> build/<name>-<version>.mrpack
make clean     # remove build/ and bin/
```

### Prerequisites

- [packwiz](https://packwiz.infra.link) — the pack manager. It publishes no tagged
  releases, so this repo pins a commit SHA (`PACKWIZ_REF` in the `Makefile`).
- [Go](https://go.dev) 1.23+, only if you want `make tools` to install that pinned
  packwiz for you. If you already have a packwiz on your `PATH`, it is used instead.

```sh
make tools     # installs the pinned packwiz into ./bin (needs Go)
```

### What is in the repo

```
pack.toml                           pack metadata — name, version, Minecraft and NeoForge versions
index.toml                          generated file list with hashes; do not edit by hand
mods/                                generated: one *.pw.toml file per mod, pinning a file and its hash
pack/roster.toml                    the hand-edited list of mods; the manifests beside it are generated
config/                             the pack's own settings
.packwizignore                      repo files (docs, CI, Makefile) kept out of the pack
.github/workflows/ci.yml            validates the index and builds the .mrpack on every push
.github/workflows/release.yml       cuts a release (see Releasing above)
.github/workflows/sickos-pack.yml   checks the pins, real installs and a fresh world
.github/workflows/tag-v1.yml        template-only (see Template-only files above)
Makefile                            the build entry point, shared by humans and CI
```

No jars are committed — `.pw.toml` files reference downloads by URL and hash, and
packwiz fetches them at export time.

### CI

`.github/workflows/ci.yml` runs on every push to `main` and on every pull request. It
installs the pinned packwiz, fails if `packwiz refresh` produces a diff, builds the
pack, and uploads the resulting `.mrpack` as a workflow artifact.

## Removing a path you don't need

- No releases? Delete `.github/workflows/release.yml` and the [Releasing](#releasing)
  section above.
