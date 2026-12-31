# Sickos agent instructions

Read CONTRIBUTING.md before changing pack content or selecting a release version.
The user explicitly wants meaningful semantic versions, not automatic patch bumps.
During 0.x: fixes bump patch; features and breaking changes bump minor, with breaking
changes explicitly labeled and migration documented. After 1.0, breaking changes
bump major. Documentation/listing/CI-only edits need no pack release.

Preserve published versions. Use pack.toml and the existing CI release
chain. John authorized the separate provider-neutral staging/production deployment
workflow documented in docs/server-deployment.md. All retired Modrinth/SFTP/RCON
write paths remain prohibited; tests/test_no_server_deploy.py protects that scope. Check client/server dependency sides and report only verification actually
performed; server readiness alone does not prove the client can launch or join.

The root pack is a closed list. Edit only pack/roster.toml, then run `make pack`; don't use
packwiz add/remove/update. The roster is John's choice (including the native Eminus/Sodium staging trial): adding or removing
one needs their word. [[library]] entries are only for what a listed mod requires, and no
dependency may bring back a mod they left out. Pin exact files: our own mods from their
GitHub releases, others from the authors' own Modrinth files, native NeoForge 1.21.1 builds
only, no Fabric compatibility bridges. MTS Official Content Pack is the one CurseForge file,
as John approved: link to it, never commit it or let an export contain it.
The separate pack in active-suite/ has its own list; edit only its suite.toml and see
active-suite/README.md.
