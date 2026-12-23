# Active Mod Suite

A disposable try-out pack of the Brooswit mods that are being worked on now, for
Minecraft 1.21.1 on NeoForge. It is separate from the Sickos pack in the root of this
repository: nothing here changes Sickos, its releases or its server.

| Pack | NeoForge | What is in it |
| --- | --- | --- |
| **stable** | 21.1.252 | Published releases only: Layered Blocks, Layered Block Slopes, Layered Block Generation, Vanilla Immersion, Flowing Fluids Immersion, Nether Depths, and Flowing Fluids |
| **preview** (you choose it) | 21.1.265 | Everything in stable, plus the prereleases of Dynamic Atmosphere and Dynamic Immersive Vehicles, and the Sable and Immersive Vehicles mods they need |

The two packs have different names and addresses. Stable never turns into preview, and
a GitHub prerelease cannot get into stable: the generator refuses it.

**Make a new instance and a new world for this.** Do not put either pack on an instance
you care about. Dynamic Immersive Vehicles in particular is not meant for existing
worlds.

## Install with Prism Launcher

1. Get `active-suite-stable.mrpack` or `active-suite-preview.mrpack`: open the latest
   green [Active Mod Suite run](https://github.com/brooswit-minecraft/sickos/actions/workflows/active-suite.yml),
   download `active-suite-prism-import` (GitHub asks you to be signed in) and unzip it once.
   Or build both yourself with `make tools active-suite-mrpack`; they land in `build/`.
2. In Prism choose **Add Instance**, then **Import**, pick the `.mrpack` and press **OK**.
3. Prism lists our mods as "not hosted on Modrinth or CurseForge", because they come from
   our GitHub releases. Tick **I trust this modpack** and press **OK**.

To update, import the newer file the same way. Prism says a similar modpack was found:
**Update existing instance** swaps the mods and keeps your worlds, options, screenshots
and mods you added; **Create new instance** leaves the old one alone.

## Install with packwiz

This keeps an instance up to date by itself, each time it starts.

1. In Prism make a new, empty Minecraft 1.21.1 instance with NeoForge.
2. Put [`packwiz-installer-bootstrap.jar`](https://github.com/packwiz/packwiz-installer-bootstrap/releases)
   in the instance's `minecraft` folder (**Folder** in the instance's menu, then `minecraft`).
3. In **Edit**, **Settings**, **Custom commands**, set the pre-launch command:

   ```
   "$INST_JAVA" -jar packwiz-installer-bootstrap.jar https://raw.githubusercontent.com/brooswit-minecraft/sickos/main/active-suite/stable/pack.toml
   ```

   For the preview pack, use this address instead:

   ```
   https://raw.githubusercontent.com/brooswit-minecraft/sickos/main/active-suite/preview/pack.toml
   ```

It downloads and checks each mod, sets the NeoForge version, and removes only mods that
it installed itself. Pick one way per instance: on an instance that you imported, empty
its `mods` folder before you add the command, or you get every mod twice.

Neither way contains or touches `saves`. Still copy a world you want to keep before you
update, since the mods themselves change what is in it.

## Where the files come from

- **Our mods:** the exact file on the official GitHub release, pinned by tag, commit and
  SHA-256.
- **Other people's mods:** only a link and SHA-512 for the author's own Modrinth file.
  Their jars are never copied into this repository, a `.mrpack` or a workflow artifact.

## Change what is in it

`suite.toml` is the only file to edit. `stable/` and `preview/` are generated from it.

1. Change the entry in `suite.toml`. For a new release take the tag, commit, filename and
   SHA-256 from the GitHub release, and set `prerelease` to what GitHub shows. Raise
   `version` when the mod list or a pin changes.
2. Run `make tools` once, then `make active-suite` and `make active-suite-verify`.
3. Commit `suite.toml` with both generated folders and open a pull request.

The [Active Mod Suite workflow](../.github/workflows/active-suite.yml) then checks that:

- the packs match `suite.toml`, and every pin matches GitHub's or Modrinth's own record
  and the downloaded file;
- each mod's declared dependencies are met inside its own pack;
- each `.mrpack` holds only links and hashes;
- the real packwiz installer and the real Prism Launcher can install, repeat and update
  the packs with a made-up world, options and extra mod left byte for byte the same.

It does not start Minecraft, so it cannot show that a world loads or plays well.
Merging a change here publishes nothing and starts no release or server update.
