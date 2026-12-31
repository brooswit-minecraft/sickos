"""Local-only fixture tests: no network, no systemd, no live host."""
import copy
import dataclasses
import hashlib
import io
import json
import os
import pwd
import grp
import sys
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy"))
from server_host import (Config, Systemd, deployment_decision, deploy, unpack, validate_manifest, PRESET,
                         shared_usage, MIN_FREE_GROWTH_BYTES, MIN_FREE_GROWTH_INODES, mount_points)
from server_console import stop_console
from server_gate import verify_candidate
from build_bundle import package, deterministic_preset

SHA = "a" * 40
SHA2 = "b" * 40
DIGEST = "c" * 64
DIGEST2 = "d" * 64


def manifest(env="staging", version="0.75.0-beta.1", sha=SHA, sequence=5, digest=DIGEST):
    return dict(schema=1, environment=env, version=version, sha=sha, sequence=sequence, pack_digest=digest,
                neoforge="21.1.268", minecraft="1.21.1", tag="v" + version if env == "production" else None,
                release_id=1 if env == "production" else None)


def release(version="0.75.0"):
    return {"id": 1, "tag_name": "v" + version, "draft": False, "prerelease": False, "published_at": "2026-12-24",
            "assets": [{"name": f"Sickos-{version}.mrpack", "id": 2, "state": "uploaded",
                        "size": 10, "digest": "sha256:" + DIGEST}]}


def fixture_bundle(directory, candidate=None):
    runtime = directory / "fixture"
    runtime.mkdir()
    (runtime / "run.sh").write_text("#!/bin/sh\n")
    lib = runtime / "libraries/net/neoforged/neoforge/21.1.268"
    lib.mkdir(parents=True)
    (lib / "neoforge-21.1.268-server.jar").write_bytes(b"loader")
    (lib / "unix_args.txt").write_text("fixture")
    (runtime / "mods").mkdir()
    (runtime / "mods/example.jar").write_bytes(b"mod")
    (runtime / "config").mkdir()
    (runtime / "config/settings.toml").write_text("fixture=true")
    # Never ship local QA world/properties or helper file.
    (runtime / "world").mkdir()
    (runtime / "world/level.dat").write_bytes(b"test")
    (runtime / "server.properties").write_text("test")
    (runtime / "eula.txt").write_text("eula=true")
    source = directory / "source"
    source.mkdir()
    (source / "pack.mcmeta").write_text("{}")
    preset = directory / "preset.zip"
    deterministic_preset(source, preset)
    bundle = directory / "bundle.tar.gz"
    result = package(runtime, preset, bundle, candidate or manifest())
    return bundle, result


class GateTest(unittest.TestCase):
    def test_staging_holds_and_stale(self):
        for msg, expected in (("normal", "eligible"), ("change\n\nRelease-Hold: true\n", "held"),
                              ("change\n\nRelease-Only: true\n", "held")):
            self.assertEqual(expected, verify_candidate("staging", SHA, "0.75.0-beta.1", msg, current_main=SHA))
        self.assertEqual("stale", verify_candidate("staging", SHA, "0.75.0-beta.1", "ok", current_main=SHA2))
        with self.assertRaises(ValueError):
            verify_candidate("staging", SHA, "0.75.0-beta.1", "x\n\nRelease-Only: maybe\n", current_main=SHA)

    def test_production_stable_published_exact_and_latest(self):
        r = release()
        kwargs = dict(tag="v0.75.0", resolved_sha=SHA, release=r, releases=[r, release("0.74.1")])
        self.assertEqual("eligible", verify_candidate("production", SHA, "0.75.0", "normal", **kwargs))
        self.assertEqual("held", verify_candidate("production", SHA, "0.75.0", "x\n\nRelease-Only: true", **kwargs))
        self.assertEqual("prerelease", verify_candidate("production", SHA, "0.75.0-beta.1", "normal",
                                                       tag="v0.75.0-beta.1"))
        self.assertEqual("stale", verify_candidate("production", SHA, "0.75.0", "normal",
                                                  **dict(kwargs, releases=[r, release("0.76.0")])))
        for change in ({"resolved_sha": SHA2}, {"release": dict(r, draft=True)}, {"release": dict(r, prerelease=True)},
                       {"release": dict(r, assets=[])}, {"release": dict(r, published_at="")},
                       {"release": dict(r, assets=[dict(r["assets"][0], digest=None)])}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                verify_candidate("production", SHA, "0.75.0", "normal", **dict(kwargs, **change))


class BundleTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.root = Path(self.d.name)
        self.bundle, self.m = fixture_bundle(self.root)

    def unpack_bytes(self, b, env="staging"):
        path = self.root / ("extract-" + os.urandom(4).hex())
        path.mkdir()
        return unpack(io.BytesIO(b), path, env)

    def mutate(self, name, *, typ=tarfile.REGTYPE, body=b"x", manifest_first=True, m=None):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as t:
            if manifest_first:
                data = json.dumps(m or self.m).encode()
                info = tarfile.TarInfo("manifest.json")
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
            info = tarfile.TarInfo(name)
            info.type = typ
            if typ in (tarfile.SYMTYPE, tarfile.LNKTYPE):
                info.linkname = "/etc/passwd"
            else:
                info.size = len(body)
            t.addfile(info, io.BytesIO(body))
        return out.getvalue()

    def test_round_trip_and_no_world_or_test_settings(self):
        parsed = self.unpack_bytes(self.bundle.read_bytes())
        self.assertEqual(self.m, parsed)
        self.assertNotIn("runtime/world/level.dat", parsed["files"])
        self.assertNotIn("runtime/server.properties", parsed["files"])
        self.assertNotIn("runtime/eula.txt", parsed["files"])

    def test_rejects_traversal_absolute_backslash_and_links(self):
        for name, kind in (("../escape", tarfile.REGTYPE), ("/etc/passwd", tarfile.REGTYPE),
                           ("runtime/mods/../../escape", tarfile.REGTYPE), ("runtime/mods/a\\b", tarfile.REGTYPE),
                           ("runtime/mods/example.jar", tarfile.SYMTYPE), ("runtime/mods/example.jar", tarfile.LNKTYPE),
                           ("runtime/mods/example.jar", tarfile.CHRTYPE)):
            with self.subTest(name=name, kind=kind), self.assertRaises(ValueError):
                self.unpack_bytes(self.mutate(name, typ=kind))

    def test_rejects_incomplete_invalid_hash_and_wrong_environment(self):
        for body in (b"x", b"bad"):
            with self.assertRaises(ValueError):
                self.unpack_bytes(self.mutate("runtime/mods/example.jar", body=body))
        with self.assertRaises(ValueError):
            self.unpack_bytes(self.bundle.read_bytes(), "production")
        for change in ({"version": "0.75.0;rm"}, {"sequence": True}, {"sha": "x"}, {"schema": 2}, {"extra": True}):
            with self.assertRaises(ValueError):
                validate_manifest(dict(self.m, **change), "staging")
        malformed = copy.deepcopy(self.m)
        malformed["files"]["runtime/mods/example.jar"]["size"] = 2**40
        with self.assertRaises(ValueError):
            validate_manifest(malformed, "staging")

    def test_replay_stale_advance_conflict_and_production_no_prerelease(self):
        self.assertEqual("replay", deployment_decision(self.m, self.m))
        self.assertEqual("stale", deployment_decision(dict(self.m, sequence=4), self.m))
        self.assertEqual("advance", deployment_decision(dict(self.m, sequence=6, sha=SHA2), self.m))
        self.assertEqual("deploy", deployment_decision(dict(self.m, sequence=6, sha=SHA2, pack_digest=DIGEST2), self.m))
        with self.assertRaises(ValueError):
            deployment_decision(dict(self.m, sha=SHA2), self.m)
        p = dict(self.m, **manifest("production", "0.75.0"))
        self.assertEqual("replay", deployment_decision(p, p))
        self.assertEqual("stale", deployment_decision(dict(p, version="0.74.1"), p))
        with self.assertRaises(ValueError):
            validate_manifest(dict(self.m, **manifest("production")), "production")


class FakeSystem:
    def __init__(self, root):
        self.root = root
        self.calls = []
        self.fail = False
        self.fail_stop = False

    def stop(self, require_saved=False):
        self.calls.append("stop")
        if self.fail_stop:
            raise ValueError("prior server did not report clean world save")

    def start_and_wait(self):
        self.calls.append("start")
        if self.fail:
            self.fail = False
            (self.root / "shared/world/level.dat").write_text("new runtime corrupted")
            raise RuntimeError("failed candidate readiness")


class HostTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        d = Path(self.d.name)
        self.root = d / "staging"
        self.root.mkdir(mode=0o700)
        for name in ("releases", "shared", "backups"):
            (self.root / name).mkdir(mode=0o700)
        (self.root / "shared/world").mkdir()
        properties = d / "server.properties"
        properties.write_text("server-port=25566\nserver-ip=\nlevel-name=world\nonline-mode=true\n"
                              "enable-rcon=false\nenable-query=false\nenable-status=true\nmax-players=4\n")
        properties.chmod(0o600)
        eula = d / "eula.txt"
        eula.write_text("eula=true\n")
        eula.chmod(0o600)
        jvm = d / "jvm.txt"
        jvm.write_text("-Xmx4G\n")
        jvm.chmod(0o600)
        self.config = Config(self.root, "staging", pwd.getpwuid(os.getuid()).pw_name,
                             grp.getgrgid(os.getgid()).gr_name, 25566, properties, eula, jvm)
        self.system = FakeSystem(self.root)
        self.dpath = d

    def candidate(self, value):
        path = self.dpath / ("candidate-" + os.urandom(4).hex())
        path.mkdir()
        bundle, _ = fixture_bundle(path, value)
        with bundle.open("rb") as stream:
            return deploy(self.config, stream, self.system)

    def test_first_boot_preset_replay_advance_and_failed_rollback(self):
        value = manifest()
        self.assertEqual("deployed", self.candidate(value))
        self.assertEqual(["stop", "start"], self.system.calls)
        prior = (self.root / "current").resolve()
        self.assertTrue((self.root / "shared/world/datapacks" / PRESET).is_file())
        (self.root / "shared/world/level.dat").write_text("existing world")
        self.assertEqual("replay", self.candidate(value))
        self.assertEqual(2, len(self.system.calls))
        self.assertEqual("advance", self.candidate(dict(value, sequence=6, sha=SHA2)))
        self.assertEqual(2, len(self.system.calls))
        self.system.fail = True
        with self.assertRaises(RuntimeError):
            self.candidate(dict(value, sequence=7, sha="e" * 40, pack_digest=DIGEST2))
        self.assertEqual(prior, (self.root / "current").resolve())
        self.assertEqual("existing world", (self.root / "shared/world/level.dat").read_text())
        self.assertEqual(["stop", "start", "stop", "start", "stop", "start"], self.system.calls)
        self.assertFalse((self.root / "pending.json").exists())
        self.assertEqual(6, json.loads((self.root / "state.json").read_text())["sequence"])

    def test_changed_staging_pack_regenerates_world_and_preserves_player_lists(self):
        value = manifest()
        self.assertEqual("deployed", self.candidate(value))
        world = self.root / "shared/world"
        (world / "level.dat").write_text("old world")
        (world / "region").mkdir()
        (world / "region/r.0.0.mca").write_bytes(b"old chunks")
        old_preset = world / "datapacks" / PRESET
        old_preset.write_bytes(b"old terrain preset")
        (self.root / "shared/ops.json").write_text('[{"name":"owner"}]')
        (self.root / "shared/whitelist.json").write_text('[{"name":"friend"}]')
        self.assertEqual("deployed", self.candidate(dict(value, sequence=6, sha=SHA2, pack_digest=DIGEST2)))
        self.assertEqual(["datapacks"], sorted(p.name for p in world.iterdir()))
        self.assertNotEqual(b"old terrain preset", old_preset.read_bytes())
        with zipfile.ZipFile(old_preset) as preset:
            self.assertIn("pack.mcmeta", preset.namelist())
        self.assertEqual('[{"name":"owner"}]', (self.root / "shared/ops.json").read_text())
        self.assertEqual('[{"name":"friend"}]', (self.root / "shared/whitelist.json").read_text())
        self.assertEqual(["stop", "start", "stop", "start"], self.system.calls)
        snapshots = [p / "shared/world/level.dat" for p in (self.root / "backups").iterdir()]
        self.assertEqual(["old world"], [p.read_text() for p in snapshots if p.exists()])
        self.assertFalse(any((p / "retired-world").exists() for p in (self.root / "backups").iterdir()))

    def test_changed_production_pack_preserves_world(self):
        self.root.rename(self.root.parent / "production")
        self.root = self.root.parent / "production"
        self.config = dataclasses.replace(self.config, root=self.root, environment="production", port=25565)
        self.config.properties.write_text(self.config.properties.read_text().replace("25566","25565"))
        self.system = FakeSystem(self.root)
        value = manifest("production", "0.75.0")
        self.assertEqual("deployed", self.candidate(value))
        world = self.root / "shared/world"
        (world / "level.dat").write_text("production world")
        (world / "region").mkdir()
        (world / "region/r.0.0.mca").write_bytes(b"production chunks")
        self.assertEqual("deployed", self.candidate(manifest("production", "0.75.1", SHA2, 6, DIGEST2)))
        self.assertEqual("production world", (world / "level.dat").read_text())
        self.assertEqual(b"production chunks", (world / "region/r.0.0.mca").read_bytes())

    def test_staging_hostile_world_refused_no_service_mutation(self):
        value = manifest()
        self.assertEqual("deployed", self.candidate(value))
        world = self.root / "shared/world"
        outside = self.dpath / "outside"
        outside.mkdir()
        (outside / "keep").write_text("must survive")
        changed = dict(value, sequence=6, sha=SHA2, pack_digest=DIGEST2)
        (world / "link").symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "link or special file"):
            self.candidate(changed)
        (world / "link").unlink()
        os.mkfifo(world / "pipe")
        with self.assertRaisesRegex(ValueError, "link or special file"):
            self.candidate(changed)
        (world / "pipe").unlink()
        with patch("server_host.mount_points", return_value={world / "bind"}):
            with self.assertRaisesRegex(ValueError, "contains a mount"):
                self.candidate(changed)
        world.rename(world.with_name("actual-world"))
        world.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.candidate(changed)
        self.assertEqual("must survive", (outside / "keep").read_text())
        self.assertEqual(["stop", "start"], self.system.calls)
        self.assertFalse((self.root / "pending.json").exists())

    def test_staging_mountinfo_decodes_escaped_bind_paths(self):
        table = "36 25 8:1 / / rw - ext4 /dev/sda1 rw\n" + (
            "37 36 8:1 /source /srv/sickos/staging/shared/world/a\\040b rw - ext4 /dev/sda1 rw\n")
        with patch("server_host.Path.read_text", return_value=table):
            self.assertIn(Path("/srv/sickos/staging/shared/world/a b"), mount_points())

    def test_staging_preset_install_failure_recovers_old_world_and_admin_files(self):
        value = manifest()
        self.assertEqual("deployed", self.candidate(value))
        world = self.root / "shared/world"
        (world / "level.dat").write_text("old world")
        (self.root / "shared/ops.json").write_text("old ops")
        prior = (self.root / "current").resolve()
        state = (self.root / "state.json").read_bytes()

        def fail_after_reset(shared, incoming, uid, gid):
            self.assertEqual([], list((shared / "world").iterdir()))
            raise RuntimeError("preset failure")

        with patch("server_host.install_preset", side_effect=fail_after_reset):
            with self.assertRaisesRegex(RuntimeError, "preset failure"):
                self.candidate(dict(value, sequence=6, sha=SHA2, pack_digest=DIGEST2))
        self.assertEqual("old world", (world / "level.dat").read_text())
        self.assertEqual("old ops", (self.root / "shared/ops.json").read_text())
        self.assertEqual(prior, (self.root / "current").resolve())
        self.assertEqual(state, (self.root / "state.json").read_bytes())
        self.assertFalse((self.root / "pending.json").exists())

    def test_low_capacity_keeps_running_world_and_releases_untouched(self):
        value = manifest()
        self.assertEqual("deployed", self.candidate(value))
        shared = self.root / "shared"
        # A sparse file counts by logical size, even when reflinks/cp might
        # need much less. This ensures two copies are budgeted, not one.
        world_file = shared / "world/region.mca"
        with world_file.open("wb") as f:
            f.truncate(64 * 1024**2)
        block = 4096
        size, entries = shared_usage(shared, self.root.stat().st_dev, block)
        self.assertGreaterEqual(size, 64 * 1024**2)
        margin = max(MIN_FREE_GROWTH_BYTES, size // 2)
        inode_margin = max(MIN_FREE_GROWTH_INODES, entries // 2)
        prior = (self.root / "current").resolve()
        state = (self.root / "state.json").read_bytes()
        releases = set((self.root / "releases").iterdir())
        backups = set((self.root / "backups").iterdir())
        before = ["stop", "start"]
        changed = dict(value, sequence=6, sha=SHA2, pack_digest=DIGEST2)
        for available, inodes, message in (
                ((size + margin) // block, entries * 2 + inode_margin, "disk headroom"),
                ((2 * size + margin + block - 1) // block, entries + inode_margin, "inode headroom")):
            fs = SimpleNamespace(f_frsize=block, f_bsize=block, f_bavail=available, f_favail=inodes)
            with self.subTest(message=message), patch("server_host.os.statvfs", return_value=fs):
                with self.assertRaisesRegex(ValueError, message):
                    self.candidate(changed)
            self.assertEqual(before, self.system.calls)
            self.assertEqual(prior, (self.root / "current").resolve())
            self.assertEqual(state, (self.root / "state.json").read_bytes())
            self.assertFalse((self.root / "pending.json").exists())
            self.assertEqual(releases, set((self.root / "releases").iterdir()))
            self.assertEqual(backups, set((self.root / "backups").iterdir()))
            self.assertEqual(64 * 1024**2, world_file.stat().st_size)
        # At the full two-copy-plus-margin threshold, a changed release can
        # proceed. The old world is snapshotted and retained on failure.
        enough = SimpleNamespace(f_frsize=block, f_bsize=block,
                                 f_bavail=(2 * size + margin + block - 1) // block,
                                 f_favail=2 * entries + inode_margin)
        self.system.fail = True
        with patch("server_host.os.statvfs", return_value=enough):
            with self.assertRaisesRegex(RuntimeError, "failed candidate readiness"):
                self.candidate(changed)
        self.assertEqual(prior, (self.root / "current").resolve())
        self.assertEqual(64 * 1024**2, world_file.stat().st_size)
        self.assertEqual(state, (self.root / "state.json").read_bytes())
        self.assertEqual(["stop", "start", "stop", "start", "stop", "start"], self.system.calls)
        new_backup = (set((self.root / "backups").iterdir()) - backups).pop()
        self.assertTrue((new_backup / "shared/world/region.mca").exists())
        self.assertTrue((new_backup / "failed-shared/world/level.dat").exists())

    def test_first_boot_low_space_and_replay_advance_do_not_restart(self):
        value = manifest()
        low = SimpleNamespace(f_frsize=4096, f_bsize=4096, f_bavail=1, f_favail=1)
        with patch("server_host.os.statvfs", return_value=low):
            with self.assertRaisesRegex(ValueError, "disk headroom"):
                self.candidate(value)
        # Availability can drop while the running world's tree is scanned.
        high = SimpleNamespace(f_frsize=4096, f_bsize=4096, f_bavail=10**9, f_favail=10**9)
        with patch("server_host.os.statvfs", side_effect=[high, low]):
            with self.assertRaisesRegex(ValueError, "disk headroom"):
                self.candidate(value)
        self.assertEqual([], self.system.calls)
        self.assertEqual([], list((self.root / "releases").iterdir()))
        self.assertEqual([], list((self.root / "backups").iterdir()))
        self.assertEqual(["world"], sorted(p.name for p in (self.root / "shared").iterdir()))
        self.assertFalse((self.root / "pending.json").exists())
        self.assertEqual("deployed", self.candidate(value))
        with patch("server_host.require_snapshot_headroom", side_effect=AssertionError("no snapshot expected")):
            self.assertEqual("replay", self.candidate(value))
            self.assertEqual("advance", self.candidate(dict(value, sequence=6, sha=SHA2)))
            self.assertEqual("stale", self.candidate(value))
        self.assertEqual(["stop", "start"], self.system.calls)
        self.assertEqual(6, json.loads((self.root / "state.json").read_text())["sequence"])

    def test_shared_usage_never_follows_links(self):
        external = self.dpath / "elsewhere"
        external.mkdir()
        huge = external / "not-in-shared"
        with huge.open("wb") as f:
            f.truncate(1024**3)
        shared = self.root / "shared"
        (shared / "world/link").symlink_to(huge)
        size, entries = shared_usage(shared, shared.stat().st_dev, 4096)
        self.assertEqual(3, entries)
        self.assertLess(size, 1024**2)
        with self.assertRaisesRegex(ValueError, "spans filesystems"):
            shared_usage(shared, shared.stat().st_dev + 1, 4096)
        os.mkfifo(shared / "world/special")
        with self.assertRaisesRegex(ValueError, "special file"):
            shared_usage(shared, shared.stat().st_dev, 4096)

    def test_failed_prior_stop_keeps_recovery_marker_old_current_and_world(self):
        value = manifest()
        self.assertEqual("deployed", self.candidate(value))
        prior = (self.root / "current").resolve()
        world = self.root / "shared/world/level.dat"
        world.write_text("old world")
        state = (self.root / "state.json").read_bytes()
        self.system.fail_stop = True
        with self.assertRaisesRegex(ValueError, "clean world save"):
            self.candidate(dict(value, sequence=6, sha=SHA2, pack_digest=DIGEST2))
        self.assertEqual(["stop", "start", "stop"], self.system.calls)
        self.assertEqual(prior, (self.root / "current").resolve())
        self.assertEqual(state, (self.root / "state.json").read_bytes())
        self.assertEqual("old world", world.read_text())
        marker = json.loads((self.root / "pending.json").read_text())
        self.assertEqual(str(prior), marker["old_release"])
        self.assertFalse((Path(marker["backup"]) / "shared").exists())
        with self.assertRaisesRegex(ValueError, "unfinished deployment"):
            self.candidate(dict(value, sequence=7, sha="e" * 40, pack_digest=DIGEST2))
        self.assertEqual(["stop", "start", "stop"], self.system.calls)

    def test_systemd_signal_exit_is_not_a_clean_save(self):
        def command(*args, **kwargs):
            if "InvocationID" in args: text = "a" * 32
            elif "Result" in args: text = "success"
            elif "ExecMainStatus" in args: text = "15"
            elif "ExecMainCode" in args: text = "2"
            else: text = "All dimensions are saved"
            return subprocess.CompletedProcess(args, 0, stdout=text)
        with (patch("server_host.subprocess.run", side_effect=[subprocess.CompletedProcess([], 0),
                                                                subprocess.CompletedProcess([], 3)]),
              patch("server_host.run", side_effect=command)):
            with self.assertRaisesRegex(ValueError, "did not exit normally"):
                Systemd(self.config).stop(require_saved=True)

    def test_refuse_unsafe_properties_and_unfinished_transaction(self):
        value = manifest()
        self.config.properties.write_text(self.config.properties.read_text().replace("enable-rcon=false", "enable-rcon=true"))
        with self.assertRaises(ValueError):
            self.candidate(value)
        self.assertEqual([], self.system.calls)
        self.config.properties.write_text(self.config.properties.read_text().replace("enable-rcon=true", "enable-rcon=false"))
        (self.root / "pending.json").write_text("{}")
        with self.assertRaises(ValueError):
            self.candidate(value)
        self.assertEqual([], self.system.calls)


@unittest.skipUnless(os.geteuid() != 0 and hasattr(os, "pidfd_open"), "console requires unprivileged Linux pidfd")
class ConsoleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name) / "console"
        self.directory.mkdir(mode=0o700)

    def child(self, behavior):
        launch = "from pathlib import Path; import sys; sys.path.insert(0, sys.argv[1]); from server_console import start_console; start_console(Path(sys.argv[2]), (sys.executable, '-u', '-c', sys.argv[3]))"
        process = subprocess.Popen([sys.executable, "-c", launch, str(ROOT / "deploy"), str(self.directory), behavior],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        def cleanup():
            if process.poll() is None:
                process.terminate()
                try: process.wait(timeout=3)
                except subprocess.TimeoutExpired: process.kill(); process.wait()
            process.stdout.close(); process.stderr.close()
        self.addCleanup(cleanup)
        return process

    def test_console_stop_waits_until_normal_save_exit(self):
        p = self.child("import sys,time; print('ready',flush=True); line=sys.stdin.readline(); assert line == 'stop\\n'; time.sleep(.1); print('All dimensions are saved',flush=True)")
        self.assertEqual("ready", p.stdout.readline().strip())
        self.assertEqual(0o600, (self.directory / "console.fifo").stat().st_mode & 0o777)
        stop_console(self.directory, p.pid, wait_seconds=3)
        self.assertEqual(0, p.wait(timeout=1))
        self.assertEqual("All dimensions are saved", p.stdout.readline().strip())

    def test_no_reader_or_symlink_fails_without_writing(self):
        p = subprocess.Popen(["sleep", "30"])
        self.addCleanup(lambda: (p.terminate(), p.wait()) if p.poll() is None else None)
        fifo = self.directory / "console.fifo"
        os.mkfifo(fifo, 0o600)
        with self.assertRaises(OSError):
            stop_console(self.directory, p.pid, wait_seconds=1)
        fifo.unlink()
        target = Path(self.tmp.name) / "outside"
        target.write_text("untouched")
        fifo.symlink_to(target)
        with self.assertRaises(OSError):
            stop_console(self.directory, p.pid, wait_seconds=1)
        self.assertEqual("untouched", target.read_text())
        self.assertIsNone(p.poll())

    def test_stop_timeout_does_not_claim_success_or_kill(self):
        p = self.child("import sys,time; print('ready',flush=True); assert sys.stdin.readline() == 'stop\\n'; time.sleep(30)")
        self.assertEqual("ready", p.stdout.readline().strip())
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            stop_console(self.directory, p.pid, wait_seconds=.05)
        self.assertIsNone(p.poll())


if __name__ == "__main__":
    unittest.main()
