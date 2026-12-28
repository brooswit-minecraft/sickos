Test-only NeoForge mod and Gradle project, run in CI by
`scripts/prove_sickos_client.py` and never shipped. It starts a real client with
the pack's own files, joins the throwaway server, waits until terrain has been
drawn for a while, writes what it saw to `sickos-client.json` and quits.
