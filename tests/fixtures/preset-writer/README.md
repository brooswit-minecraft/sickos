Test-only NeoForge mod, compiled in CI by `scripts/prove_sickos_world.py` and
never shipped. FreeTerraForged 1.0.0 has no way to choose its terrain on a
dedicated server; a player gets it from the **Customize** screen, which writes
`freeterraforged-preset.zip`. This mod calls the same FreeTerraForged code with
the same default preset, so CI can make that file without a screen.
