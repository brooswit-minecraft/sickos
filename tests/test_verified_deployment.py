"""Local-only fixture tests: no network, no systemd, no live host."""
import copy
import hashlib
import io
import json
import os
import pwd
import grp
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy"))
from server_host import (Config, deployment_decision, deploy, unpack, validate_manifest, PRESET)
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

    def stop(self, require_saved=False):
        self.calls.append("stop")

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
        self.root = d / "host"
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


if __name__ == "__main__":
    unittest.main()
