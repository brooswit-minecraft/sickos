# Sickos server deployment (provider-neutral)

This is the only authorized hosted write path. The retired Modrinth hosting,
SFTP, RCON, and world-reset workflows remain removed. The normal GitHub
Release and pack exports are unchanged; no third-party JARs or server bundle
are published or uploaded as Actions artifacts.

## Entry points

- Staging: successful **CI** workflow from a push to this repository's main
  branch only. The checkout is the exact successful CI SHA, not a mutable
  checkout. A fresh main-ref check before and after materialization excludes
  stale runs; the host also remembers the last accepted CI run number. A
  docs-only change with identical pack and index does not restart the server.
- Production: the existing Release workflow's **verified** published
  stable-version outcome, explicitly dispatching `verified-server-deploy.yml`
  on main because releases created with GITHUB_TOKEN do not wake a release
  event (workflow_dispatch is the documented exception). This avoids holding
  the existing release queue during a large deployment. A manually published
  stable release also invokes the same receiver after the existing packaging
  job. No dry run, draft, prerelease, or older stable version may deploy.
  The only exception is started by hand and refused by default: see
  "One-time release candidate" below.
  The deployment tooling is checked out from the trusted main workflow SHA;
  pack inputs come from the separate exact release checkout, so a historical
  stable tag lacking deployment code can still be deliberately deployed.
  The actual tag is peeled to the exact source commit, not inferred from
  target_commitish. The stable release inventory, release id, asset id,
  canonical asset SHA-256, manifest and exact server JAR hashes are checked.
- A terminal `Release-Hold` trailer or `Release-Only: true` blocks either
  hosting target. Invalid or stranded trailers fail closed. Deployment does
  not affect whether GitHub publishes a release or categorizes it as beta.
- A read-only preflight filters stale/held events before entering the
  environment queue, so late obsolete CI events do not replace a pending
  current deploy. Jobs and host operations serialize per environment. Replays are safe skips;
  stale staging CI sequences and lower production versions are skipped.
  Reused version/sequence with different content is refused. A newer commit
  arriving while a prior job builds cannot make the prior run eligible after
  the final fresh gate; the receiver additionally rejects stale sequences.
- No deployment runs on a PR, fork, failed CI run, dry run, or unset enable
  flag. The latest tool/CI code must be on main before enabling the host.
- Both entry points reach the same direct environment-bound job; no reusable
  workflow secret inheritance is needed. The job validates the named protected
  credentials without printing their contents before spending time on a bundle.
  If GitHub reports a credential is missing after configuration has been
  corrected, trigger a **fresh** CI push or authorized stable-release dispatch
  rather than replaying an earlier workflow run's credential snapshot.

## Host provisioning (owner operation, not CI)

Create two isolated runtime users/groups, `sickos-staging` and
`sickos-production`, without login or sudo. Separate roots are mandatory:

```
/srv/sickos/staging/      # root-owned non-writable by group/other
  releases/             # root-owned directory
  shared/               # root-owned directory
    world/              # actual directory, owned by sickos-staging
  backups/              # root-owned, mode 0700 recommended
/srv/sickos/production/  # same structure, own world and runtime UID
/etc/sickos/staging/    # root-owned, owner-supplied config
  server.properties
  user_jvm_args.txt
  eula.txt
/etc/sickos/production/ # same config shape, different port/limits
```

First deployment requires an empty `shared/world`, no `current` symlink,
and no `state.json`. Do not point this receiver at an existing legacy world
without a deliberate migration and backup. Never share staging/production
worlds. The receiver installs the real FreeTerraForged default preset in
`shared/world/datapacks/freeterraforged-preset.zip` **before the first real
boot**. Production rejects existing worlds missing the verified preset and
changes to the preset until an owner-approved world migration. Staging is
deliberately disposable: every actual changed-pack deployment generates a
fresh world with the incoming verified preset after a stopped snapshot.
Player administration files remain; failed or unchanged deployments preserve
the previous staging world. No separate reset command exists.

Install the reviewed `deploy/server_host.py` as
`/usr/local/sbin/sickos-deploy`, owned by root and mode 0755, with Python 3.11+
and Java 21 installed. It has no shell eval and never runs received files as
root. It accepts only the single fixed `staging` or `production` argument;
the archive is its stdin. The root-owned deployment identity should have a
separate SSH key/account for each environment, a forced command exactly
`sudo -n /usr/local/sbin/sickos-deploy staging` (or `production`), and
`restrict` (no TTY, forwarding, user RC or agent). Sudoers permits ONLY that
exact command and argument; never general sudo. Disable password login for
these accounts. The runtime accounts have no deployment privileges.

Install the separate reviewed `deploy/server_console.py` as
`/usr/local/libexec/sickos-console`, root-owned mode 0755. It runs only as the
unprivileged runtime user, not as root. It requires Linux pidfd support and
Python 3.11+. The private runtime directory and FIFO do not expose a network
console; the only written command is the normal Minecraft `stop`, and the
stop helper waits for the service main process to finish before systemd can
signal its cgroup. Do not use a bare SIGTERM: some mod shutdown hooks can exit
without Minecraft's clean-save report.

Example systemd unit for staging (production changes the two `sickos-staging`
user/directory/argument names to `sickos-production`/`production`, and uses its
own paths and limits):

```ini
[Unit]
Description=Sickos staging Minecraft
After=network-online.target

[Service]
Type=simple
User=sickos-staging
Group=sickos-staging
WorkingDirectory=/srv/sickos/staging/current
RuntimeDirectory=sickos-staging-console
RuntimeDirectoryMode=0700
ExecStart=/usr/local/libexec/sickos-console start staging
ExecStop=/usr/local/libexec/sickos-console stop staging $MAINPID
StandardOutput=journal
StandardError=journal
KillSignal=SIGTERM
TimeoutStopSec=300
Restart=no
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/srv/sickos/staging
MemoryMax=6G
UMask=0027

[Install]
WantedBy=multi-user.target
```

The initial unit need not be started until the first bundle. Production
`MemoryMax=14G` (or up to 16G only with measured OS/staging headroom). Example
owner-managed JVM args: staging `-Xms1G -Xmx4G`, production
`-Xms2G -Xmx12G`. Memory limits are cgroup limits, not the heap setting.
Only open the two selected game TCP ports; SSH key access is restricted.
No public RCON or query port. The local readiness check tests the game port
and the specific systemd invocation's real Minecraft "Done" message.

The root-owned `server.properties` must include explicit

```properties
server-ip=
server-port=25566
level-name=world
online-mode=true
enable-rcon=false
enable-query=false
enable-status=true
max-players=4
```

Production uses 25565 and its owner-chosen player limit. Other reviewed
properties are allowed, provided the syntax is simple `key=value` with no
duplicate keys or escaping. Set whitelist/security policy deliberately,
especially on staging. EULA must be accepted explicitly by the owner, and
only as the host file `eula.txt` containing `eula=true`; it is never carried
by a published pack or received bundle. The temporary local preset writer
uses an isolated test-world EULA file, which is not part of the bundle.

## GitHub environments

Configure `sickos-staging` and `sickos-production` independently after the
host receiver is installed. Environment variables:

- `SICKOS_DEPLOY_ENABLED`: exactly `true` is the explicit enable switch;
  absent/false leaves both the host and credentials untouched.
- `SICKOS_DEPLOY_HOST`, `SICKOS_DEPLOY_PORT` (default 22),
  `SICKOS_DEPLOY_USER`: the environment-specific restricted deploy account.
- Environment-scoped secrets `SICKOS_DEPLOY_SSH_KEY` and
  `SICKOS_DEPLOY_KNOWN_HOSTS`: private key and pinned known_hosts entry
  obtained out-of-band from the real host. Never use ssh-keyscan as trust.

Keep the key scope and environment branch protection limited to trusted
repository workflows. The job streams its private runtime bundle over SSH to
the fixed receiver, with a fixed harmless marker command (the forced receiver ignores it), never writes a public artifact,
uses strict host key checking and deletes the local bundle/key afterward.
No credential is read during the build/test steps.

## One-time release candidate

Normally production takes stable versions only. This path lets the owner put
**one exact** release candidate (`vX.Y.Z-rc.N`, N from 1) into production for
a final playtest. It is separate from the stable path, no automation starts
it, and it stays refused until the owner puts a permit on the host. Alpha,
beta and every other prerelease form are always refused.

Three things must agree, each refusing on its own:

1. **The run.** `verified-server-deploy.yml` started by hand on main with
   `candidate` ticked and the exact commit, tag, release ID, asset ID and asset
   SHA-256 typed in. GitHub must show that same published prerelease, not a
   draft, not on hold, its commit part of main, and no stable release of the
   same or a newer version, nor a newer candidate. This is checked before the
   production environment, inside it, and again after the build.
2. **The environment.** The same `sickos-production` environment, queue,
   credentials, backup and rollback as a stable release, with whatever rules it
   has. On December 25, 2026 it was reported to have a branch policy only: no
   required reviewer and no wait timer. So do not count on GitHub pausing the
   run for an approval; it goes on by itself once started.
3. **The permit.** One root-owned file on the host that names the same values
   and the staging state in which the candidate was tested. This, and the
   owner's decision to write it, is the real gate.

### What "tested on staging" means here

The receiver reads staging on the same host, without changing it, and requires
all of this:

- Staging has no unfinished deployment, and its recorded commit, CI run number
  and running release folder are exactly those in the permit.
- Its version, pack digest (`pack.toml` and `index.toml`), NeoForge and
  Minecraft versions equal the candidate's.
- **Staging really started this commit and these files.** When staging starts a
  build, the receiver writes `started` into its `state.json`: the commit, the
  release folder and `payload_digest`, one SHA-256 over the sorted list of every
  file in the bundle with its size and SHA-256. That covers the mod JARs,
  NeoForge and its libraries, the start script and the world preset. The
  candidate's own digest is worked out again from the files received, and must
  equal both staging's and the permit's.
- The mod JARs now in staging's release folder are still byte for byte the ones
  about to go to production.

Left out on purpose are the files that belong to one server and are never in a
bundle: `server.properties`, `eula.txt`, `user_jvm_args.txt`, the player lists
and the world. The `config/` files in the player pack are not installed on the
server either; the pack digest covers them.

A commit that keeps the same pack moves staging's record but starts nothing, so
`started` keeps naming the commit and files that really run. A candidate from
the newer commit is then refused. A record without `started`, from the receiver
before this section existed, is refused too.

The production bundle is built again rather than copied. If any file came out
different from the one staging started, the candidate is refused, its permit
unused. The receiver cannot know that anybody played: that judgement is the
owner's when writing the permit.

**Staging waits meanwhile.** From the comparison until the promotion has ended,
the rollback included, the receiver holds staging's deployment lock. A staging
deployment that arrives then waits, and goes on afterwards. If one is already
running, the candidate is refused, its permit unused.

Any later staging deployment, even one that only moves the recorded commit,
makes the permit stop matching. It is then refused unused, and the owner can
write a new one. If staging went past the candidate's commit before starting
it, that candidate cannot be promoted; make a new one. So hold merges to main
from the candidate's commit until its promotion is finished.

### The permit

`/etc/sickos/production/candidate-permit.json`, a plain file owned by root,
mode 0600 or 0400, with one name, at most 4096 bytes, and exactly these keys.
Every value below is a placeholder and would be refused:

```json
{
  "schema": 1,
  "permit": "<32 new random lowercase hex digits: openssl rand -hex 16>",
  "environment": "production",
  "tag": "vX.Y.Z-rc.N",
  "sha": "<40 hex digits, the tag's commit>",
  "release_id": 0,
  "asset_id": 0,
  "asset_digest": "<64 hex digits, SHA-256 of Sickos-X.Y.Z-rc.N.mrpack>",
  "pack_digest": "<pack_digest in /srv/sickos/staging/state.json>",
  "payload_digest": "<started.payload_digest in /srv/sickos/staging/state.json>",
  "staging": {
    "sha": "<sha in /srv/sickos/staging/state.json>",
    "sequence": 0,
    "release": "<folder name that /srv/sickos/staging/current points at>"
  }
}
```

It counts as used at one moment: when the receiver moves it to
`/etc/sickos/production/used-candidate-permits/<permit>.json`. That is after
every check, and before anything is installed, the recovery marker is written or
the service is stopped.

- Refused or failed before that moment: the permit is still there, unused, and
  nothing on the server has changed: no release or backup folder is left. Remove
  the permit if you no longer want it.
- Write, change or remove a permit only while no production deployment runs. To
  be sure, do it under the same lock the receiver takes, for example
  `flock /srv/sickos/production/deploy.lock rm /etc/sickos/production/candidate-permit.json`.
  If a permit disappears or changes during a run anyway, that run is refused and
  installs nothing.
- Anything after it, including a failed start, a rollback or a crash: the permit
  is used. Another attempt needs a new permit with a new number.
- A used number is refused for as long as its file is in that folder. Keep the
  folder; it is the record of what was allowed.
- Sending the candidate that production already runs is a replay. It restarts
  nothing, needs no permit, and leaves one alone if it is there.

### Order

A candidate goes only on top of a lower stable version or a lower candidate. It
never replaces a stable release of the same or a newer version. After
`X.Y.Z-rc.N`, the normal automatic path accepts stable `X.Y.Z` or newer as an
upgrade, and skips an older stable version as stale.

### Steps for the owner

1. While nothing is deploying, install the reviewed `deploy/server_host.py` as
   `/usr/local/sbin/sickos-deploy` (root, 0755). The version installed before
   this section existed refuses every candidate. Do not go back to it while a
   candidate is installed: it would refuse the next stable release too. Do this
   **before** staging starts the candidate. Staging does not start the same
   commit twice, so a candidate it started earlier has no `started` record and
   can never be promoted.
2. Check that staging and production are on this same host, and that the
   `sickos-production` environment allows main only. A required reviewer there is
   an extra stop if you want one; nothing here sets it up or relies on it.
3. Let staging start the candidate's exact commit and test it. Hold other
   merges to main.
4. Read `/srv/sickos/staging/state.json` and
   `readlink /srv/sickos/staging/current`, and the release ID, asset ID and
   asset digest from GitHub. Compare the commit with the tag.
5. Write the permit and check its owner and mode.
6. Start **Verified Sickos server deployment** on main with `candidate` ticked and the same
   values. Unless the environment has a reviewer, it runs through to production
   without stopping. `sequence` is only written to the record.
7. Check `/srv/sickos/production/state.json` and the used-permit folder. If you
   stop before it is used, remove the permit.

## Recovery and safety

The server-only runtime uses the real pinned Packwiz installer and NeoForge
installer, verifies all server-side JARs, generates the real FreeTerraForged
preset in an isolated server and excludes its test helper/world/config.
The receiver accepts regular files and strictly enumerated paths only; no
archive symlinks/hardlinks/devices, absolute paths or traversal. It enforces
size/count limits and SHA-256 for every file before stopping a service.

Under a per-environment lock the receiver saves and stops only the selected
service, requiring a successful normal process exit and the previously active invocation
to log a clean dimension save, then snapshots the entire shared directory (world and player lists).
For staging only, it checks the canonical world tree before and after the
clean stop (including same-device mount points and symlinks), replaces that
directory with an empty staging-owned world and installs the incoming preset.
The stopped snapshot remains available for rollback; it does not become the
next live world. Production keeps its existing world. The receiver then
atomically switches `current`. If candidate startup fails, it stops the
candidate, preserves rejected shared data in the backup directory, restores
the original shared snapshot and prior runtime, and waits for the old
service to reach readiness. First-boot failure leaves no active current.
Before a changed deployment mutates a running service, the receiver measures
available bytes and inodes on the shared runtime/backup filesystem **after**
validating and extracting the candidate. It conservatively budgets two full
copies of the existing shared tree (snapshot plus restored copy while the
failed shared tree is retained), counting sparse files at logical size and
allowing metadata, at least 2 GiB and 4096 additional inodes for save/start
writes or half the measured tree if larger. Cross-filesystem shared trees
and unmeasurable/special data are refused. This is a pre-stop guard, not a
reservation against other processes or unbounded world growth. Replay/stale
and same-pack advances do not take a snapshot or restart the service.

Backups and old releases are deliberately retained; there is no automatic
retention/deletion. Monitor bytes and inodes (`df -h` and `df -i` on the
runtime root) and archive or retire inactive content only after verifying
recoverability and the active `current`/`state.json` references. Do not remove
a backup until its world restoring value is understood; preserve anything
named by a recovery marker. A capacity refusal leaves the service, world and
current release untouched. Free space deliberately and use a fresh verified
deployment rather than forcing a restart.
A power loss or failed rollback leaves a root-owned `pending.json` and refuses
any further deployment. An operator must inspect the actual service, root
state, backup and old/new paths in that marker before resolving it. If the prior service could not shut down cleanly, its old current still
points at the old runtime; the receiver does not start the candidate or claim
it has a valid stopped snapshot. Preserve the actual shared world and current
runtime, inspect the service journal, repair the graceful console service, and
verify a clean save before any deliberate operator recovery. Never delete this
marker blindly. The receiver does not provide a reset command.

The service's game directory is the runtime's release folder; world and
player lists are shared symlinks and remain isolated per environment.
Each release installs the reviewed pack config, not a copy of the prior
candidate's generated config. Host properties and heap are owner files.
A successful host readiness check is not proof a real client joined.

## Local verification

```
python3 -m unittest discover -s tests -p 'test_verified_deployment.py'
python3 -m unittest discover -s tests -p 'test_no_server_deploy.py'
python3 -m unittest discover -s tests -p 'test_candidate_promotion.py'
```

The fixtures exercise archive validation, first-install preset, held/stale/
replay rules, malformed metadata, backup and rollback using a fake systemd
adapter. CI also runs the existing pack/runtime checks. Deployment to a live
host is never a test. To independently materialize the exact server bundle
without connecting anywhere except official dependency sources, use
`deploy/build_bundle.py` with the pinned installer files shown in the reusable
workflow, a real checkout SHA, `--environment staging --sequence 1`, and an
output file in a disposable directory. Never publish that private tarball.
