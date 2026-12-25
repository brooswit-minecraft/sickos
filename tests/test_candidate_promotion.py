"""One-time release-candidate promotion: refused unless one exact permit says yes.

Local fixtures only: no network, no systemd, no live host. Every refusal is
checked by its own message, so none passes because of some other fault.
The stable path keeps its own, unchanged tests in test_verified_deployment.py.
"""
import copy
import dataclasses
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import test_verified_deployment as base
import build_bundle
import server_gate
import server_host
import sickos_pack
from server_gate import verify_candidate, verify_release_candidate
from server_host import candidate_decision, deploy, deployment_decision, production_order, validate_bundle

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/verified-server-deploy.yml"
SHA, SHA2, DIGEST, DIGEST2 = base.SHA, base.SHA2, base.DIGEST, base.DIGEST2
ASSET = "e" * 64
PERMIT = "1" * 32
RC = "0.75.0-rc.1"

# Every tag that looks like a candidate or prerelease and must not count as one.
NOT_CANDIDATES = ("v0.75.0", "v0.75.0-alpha.1", "v0.75.0-beta.1", "v0.75.0-rc", "v0.75.0-rc.", "v0.75.0-rc.0",
                  "v0.75.0-rc.01", "v0.75.0-rc1", "v0.75.0-RC.1", "v0.75.0-rc.1.1", "v0.75.0-rc.1+build.5",
                  "v0.75.0-rc.1-hotfix", "v0.75.0-rc.-1", "v0.75-rc.1", "v00.75.0-rc.1", "0.75.0-rc.1",
                  "V0.75.0-rc.1", " v0.75.0-rc.1", "v0.75.0-rc.1\n", "v0.75.0-rc.\u0661", "refs/tags/v0.75.0-rc.1", "")


def candidate(version=RC, **changes):
    value = base.manifest("production", version)
    value.update(release_id=11, asset_id=22, asset_digest=ASSET)
    value.update(changes)
    return value


def record(value):
    """What the receiver keeps of a manifest in state.json."""
    return dict(value, schema=2, payload_digest="9" * 64) if "asset_id" in value else dict(value, schema=1)


def other_files(name):
    """Bundles built in this block differ from the usual fixture in one file only."""
    real = base.package

    def package(runtime, preset, output, metadata):
        if name == "preset.zip":
            (preset.parent / "source/extra.json").write_text("{}")
            base.deterministic_preset(preset.parent / "source", preset)
        else:
            (runtime / name).parent.mkdir(parents=True, exist_ok=True)
            (runtime / name).write_text("different")
        return real(runtime, preset, output, metadata)
    return patch.object(base, "package", package)


# One file of every kind that a bundle carries.
PAYLOAD = ("run.sh", "mods/example.jar", "mods/nested/data.bin", "config/settings.toml", "defaultconfigs/new.toml",
           "resourcepacks/new.zip", "libraries/net/neoforged/neoforge/21.1.268/unix_args.txt",
           "libraries/net/neoforged/neoforge/21.1.268/neoforge-21.1.268-server.jar", "libraries/new.jar", "preset.zip")


def rc_release(version=RC, ident=11):
    return {"id": ident, "tag_name": "v" + version, "draft": False, "prerelease": True, "published_at": "2026-12-25",
            "assets": [{"name": f"Sickos-{version}.mrpack", "id": 22, "state": "uploaded", "size": 10,
                        "digest": "sha256:" + ASSET}]}


class CandidateGateTest(unittest.TestCase):
    def check(self, sha=SHA, version=RC, message="normal", **changes):
        kwargs = dict(tag="v" + RC, release_id=11, asset_id=22, asset_digest=ASSET, resolved_sha=SHA, on_main=True,
                      release=rc_release(), releases=[rc_release(), base.release("0.74.1")])
        return verify_release_candidate(sha, version, message, **dict(kwargs, **changes))

    def test_exact_candidate_is_eligible(self):
        self.assertEqual("eligible", self.check())

    def test_each_wrong_value_is_refused_for_its_own_reason(self):
        r = rc_release()
        asset = r["assets"][0]
        for reason, changes in (
                ("does not match pack version", {"version": "0.75.0-rc.2"}),
                ("on hold", {"message": "x\n\nRelease-Hold: true\n"}),
                ("on hold", {"message": "x\n\nRelease-Only: true\n"}),
                ("does not resolve", {"resolved_sha": SHA2}),
                ("does not resolve", {"sha": SHA2}),
                ("not part of main", {"on_main": False}),
                ("another tag", {"release": dict(r, tag_name="v0.75.0-rc.2")}),
                ("draft or not published", {"release": dict(r, draft=True)}),
                ("draft or not published", {"release": dict(r, published_at=None)}),
                ("not marked as a prerelease", {"release": dict(r, prerelease=False)}),
                ("release ID differs", {"release_id": 12}),
                ("release ID differs", {"release": dict(r, id=12)}),
                ("canonical candidate asset", {"release": dict(r, assets=[])}),
                ("canonical candidate asset", {"release": dict(r, assets=[asset, asset])}),
                ("canonical candidate asset", {"release": dict(r, assets=[dict(asset, state="starter")])}),
                ("asset ID differs", {"asset_id": 23}),
                ("asset digest differs", {"asset_digest": DIGEST}),
                ("asset digest differs", {"asset_digest": "sha256:" + ASSET}),
                ("asset digest differs", {"release": dict(r, assets=[dict(asset, digest=None)])}),
                ("missing from the release inventory", {"releases": [base.release("0.74.1")]}),
                ("missing from the release inventory", {"releases": [dict(r, draft=True)]})):
            with self.subTest(reason=reason, changes=changes), self.assertRaisesRegex(ValueError, reason):
                self.check(**changes)
        with self.assertRaisesRegex(ValueError, "must be true or false"):
            self.check(message="x\n\nRelease-Only: maybe\n")

    def test_only_the_canonical_candidate_form(self):
        for tag in NOT_CANDIDATES:
            with self.subTest(tag=tag), self.assertRaisesRegex(ValueError, "not an exact release candidate tag"):
                self.check(tag=tag, version=tag[1:])

    def test_order_against_published_releases(self):
        for version in ("0.75.0", "0.75.1", "1.0.0"):
            with self.subTest(stable=version), self.assertRaisesRegex(ValueError, "stable release of the same or a newer"):
                self.check(releases=[rc_release(), base.release(version)])
        for version in ("0.75.0-rc.2", "0.75.0-rc.10", "0.76.0-rc.1"):
            with self.subTest(rc=version), self.assertRaisesRegex(ValueError, "newer release candidate exists"):
                self.check(releases=[rc_release(), rc_release(version, 12)])
        # Drafts and other prereleases do not decide the order.
        self.assertEqual("eligible", self.check(releases=[
            rc_release(), dict(base.release("0.75.0"), draft=True), rc_release("0.76.0-beta.1", 13)]))

    def test_automatic_gate_still_refuses_every_prerelease(self):
        for tag in ("v" + RC, "v0.75.0-beta.1", "v0.75.0-alpha.1"):
            with self.subTest(tag=tag):
                self.assertEqual("prerelease", verify_candidate(
                    "production", SHA, tag[1:], "normal", tag=tag, resolved_sha=SHA, release=rc_release(tag[1:]),
                    releases=[rc_release(tag[1:])]))
        # Even mislabelled on GitHub as a normal release.
        self.assertEqual("prerelease", verify_candidate(
            "production", SHA, RC, "normal", tag="v" + RC, resolved_sha=SHA,
            release=dict(rc_release(), prerelease=False), releases=[dict(rc_release(), prerelease=False)]))

    def run_main(self, *extra, compare="ahead", tag="v" + RC, environment="production", head=SHA,
                 repository="brooswit-minecraft/sickos"):
        calls = []

        def gh(repo, endpoint, *args):
            calls.append(endpoint)
            if endpoint.startswith("compare/"): return {"status": compare}
            if endpoint.startswith("releases?"): return [[rc_release()], [base.release("0.74.1")]]
            if endpoint == "releases/11": return rc_release()
            raise AssertionError(endpoint)
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "pack.toml").write_text(f'version = "{RC}"\n')
            output = Path(d) / "output"
            argv = ["server_gate.py", "--environment", environment, "--sha", SHA, "--tag", tag, "--output", str(output), *extra]
            with (patch.object(sys, "argv", argv), patch.object(server_gate, "ROOT", Path(d)),
                  patch.object(server_gate, "gh", gh), patch.object(server_gate, "resolve_tag", return_value=SHA),
                  patch.object(server_gate.subprocess, "check_output",
                               side_effect=lambda cmd, **k: head + "\n" if "rev-parse" in cmd else "normal"),
                  patch.dict(os.environ, GITHUB_REPOSITORY=repository), patch("builtins.print")):
                server_gate.main()
            return output.read_text(), calls

    def test_command_line_wires_exact_values_and_never_mixes_the_paths(self):
        exact = ("--release-id", "11", "--asset-id", "22", "--asset-digest", ASSET)
        text, calls = self.run_main("--candidate", *exact)
        self.assertEqual(f"decision=eligible\nversion={RC}\n", text)
        self.assertIn(f"compare/{SHA}...main", calls)
        for compare in ("behind", "diverged"):
            with self.subTest(compare=compare), self.assertRaisesRegex(ValueError, "not part of main"):
                self.run_main("--candidate", *exact, compare=compare)
        with self.assertRaisesRegex(ValueError, "wrong repository"):
            self.run_main("--candidate", *exact, repository="someone/sickos")
        with self.assertRaisesRegex(ValueError, "checkout is not exact"):
            self.run_main("--candidate", *exact, head=SHA2)
        for args, environment in ((("--candidate",), "production"), (("--candidate", *exact[:4]), "production"),
                                  (("--candidate", *exact), "staging"), (exact, "production"), (exact[:2], "staging")):
            with self.subTest(args=args, environment=environment), self.assertRaisesRegex(ValueError, "only with one"):
                self.run_main(*args, environment=environment)
        text, calls = self.run_main()  # the same tag without --candidate
        self.assertTrue(text.startswith("decision=prerelease\n"))
        self.assertEqual([], calls)


class CandidateManifestTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        _, self.m = base.fixture_bundle(Path(self.d.name), candidate())

    def test_candidate_form_is_separate_and_strict(self):
        self.assertEqual(2, self.m["schema"])
        self.assertIs(self.m, validate_bundle(self.m, "production"))
        for reason, changes in (
                ("production only", {"environment": "staging"}), ("unknown schema", {"schema": 2.0}),
                ("invalid SHA", {"sha": "A" * 40}), ("invalid sequence", {"sequence": 0}),
                ("invalid pack digest", {"pack_digest": "x"}), ("unexpected Minecraft", {"neoforge": "22.1.1"}),
                ("missing runtime", {"files": {"runtime/mods/a.jar": {"size": 1, "sha256": DIGEST}}}),
                ("exact release candidate tag", {"tag": "v0.75.0-rc.2"}), ("exact release candidate tag", {"tag": None}),
                ("invalid release_id", {"release_id": 0}), ("invalid release_id", {"release_id": True}),
                ("invalid asset_id", {"asset_id": "22"}), ("invalid asset digest", {"asset_digest": "sha256:" + ASSET}),
                ("payload digest is not", {"payload_digest": DIGEST}), ("payload digest is not", {"payload_digest": None}),
                ("unexpected metadata", {"extra": 1})):
            with self.subTest(reason=reason, changes=changes), self.assertRaisesRegex(ValueError, reason):
                validate_bundle(dict(self.m, **changes), "production")
        with self.assertRaisesRegex(ValueError, "production only"):
            validate_bundle(self.m, "staging")
        for key in self.m:
            if key != "schema":
                with self.subTest(missing=key), self.assertRaisesRegex(ValueError, "unexpected metadata"):
                    validate_bundle({k: v for k, v in self.m.items() if k != key}, "production")

    def test_payload_digest_covers_each_file_and_nothing_else(self):
        files = self.m["files"]
        digest = server_host.payload_digest(files)
        self.assertEqual(digest, self.m["payload_digest"])
        # Written out by hand once, so the format cannot drift between two receivers.
        self.assertEqual(server_host.hashlib.sha256(b'[["a",1,"x"],["b/c",2,"y"]]').hexdigest(),
                         server_host.payload_digest({"b/c": {"sha256": "y", "size": 2}, "a": {"size": 1, "sha256": "x"}}))
        self.assertEqual(digest, server_host.payload_digest(dict(reversed(files.items()))))
        for name in files:
            info, rest = files[name], {k: v for k, v in files.items() if k != name}
            for changed in (rest, dict(rest, **{name + "x": info}), dict(rest, **{name: dict(info, size=info["size"] + 1)}),
                            dict(rest, **{name: dict(info, sha256=DIGEST)})):
                self.assertNotEqual(digest, server_host.payload_digest(changed))
        # The same build gives staging and production the same digest.
        with tempfile.TemporaryDirectory() as d:
            _, staging = base.fixture_bundle(Path(d), base.manifest("staging", RC, sequence=77))
        self.assertNotIn("payload_digest", staging)
        self.assertEqual(digest, server_host.payload_digest(staging["files"]))

    def test_no_other_version_form(self):
        for tag in NOT_CANDIDATES:
            if tag == "0.75.0-rc.1":
                continue  # right version, wrong tag: covered above
            with self.subTest(tag=tag), self.assertRaisesRegex(ValueError, "exact release candidate|invalid version"):
                validate_bundle(dict(self.m, tag=tag, version=tag[1:]), "production")

    def test_the_stable_form_never_carries_a_candidate(self):
        plain = {k: v for k, v in self.m.items() if k not in ("asset_id", "asset_digest", "payload_digest")}
        with self.assertRaisesRegex(ValueError, "prerelease or wrong tag"):
            validate_bundle(dict(plain, schema=1), "production")
        with self.assertRaisesRegex(ValueError, "unexpected metadata"):
            validate_bundle(dict(self.m, schema=1), "production")

    def test_builder_checks_the_published_file_again(self):
        with tempfile.TemporaryDirectory() as d:
            pack = Path(d) / "published.mrpack"
            pack.write_bytes(b"not the approved file")
            for environment in ("production", "staging"):
                argv = ["build_bundle.py", "--environment", environment, "--sha", SHA, "--sequence", "1", "--tag", "v" + RC,
                        "--release-id", "11", "--mrpack", str(pack), "--candidate-asset-id", "22",
                        "--candidate-asset-digest", ASSET if environment == "production" else build_bundle.hash_file(pack),
                        "--bootstrap", "x", "--installer", "x", "--output", "x"]
                with (self.subTest(environment=environment), patch.object(sys, "argv", argv),
                      patch.object(build_bundle.subprocess, "check_output", return_value=SHA),
                      self.assertRaisesRegex(ValueError, "differs from the approved digest")):
                    build_bundle.main()


class ReleasedPackTest(unittest.TestCase):
    """The committed roster, its client-only and server-only files included."""

    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.dir = Path(self.d.name)
        self.roster = sickos_pack.load_roster()
        self.runtime = self.dir / "runtime"
        (self.runtime / "mods").mkdir(parents=True)
        self.files = []
        for entry in sickos_pack.entries(self.roster):
            data = f"{entry['filename']} {entry['side']}".encode()
            (self.dir / entry["side"]).mkdir(exist_ok=True)
            (self.dir / entry["side"] / entry["filename"]).write_bytes(data)
            if entry["side"] != "client":
                (self.runtime / "mods" / entry["filename"]).write_bytes(data)
            # As packwiz exports it: a file for one side is unsupported on the other.
            self.files.append({"path": f"mods/{entry['filename']}", "downloads": [sickos_pack.file_url(entry)],
                               "hashes": {name: hashlib.new(name, data).hexdigest() for name in ("sha1", "sha512")},
                               "env": {"client": "unsupported" if entry["side"] == "server" else "required",
                                       "server": "unsupported" if entry["side"] == "client" else "required"}})

    def verify(self, files):
        """The check at the release, then the one at the deployment, on the same file."""
        pack, errors = self.dir / "Sickos.mrpack", []
        with zipfile.ZipFile(pack, "w") as archive:
            archive.writestr("modrinth.index.json", json.dumps({
                "formatVersion": 1, "game": "minecraft", "name": self.roster["pack"]["name"],
                "versionId": self.roster["pack"]["version"], "dependencies": self.roster["pack"]["versions"], "files": files}))
            for name in sickos_pack.CONFIG_FILES:
                archive.write(ROOT / name, f"overrides/{name}")
        with patch.object(sickos_pack.suite_tool, "check_file"):  # these are not the real JARs
            for check in (lambda: sickos_pack.check_mrpack(self.roster, pack, self.dir),
                          lambda: build_bundle.verify_release_pack(pack, self.roster, self.runtime)):
                try:
                    check()
                    errors.append(None)
                except (ValueError, sickos_pack.SuiteError) as error:
                    errors.append(str(error))
        return errors

    def side(self, wanted):
        return next(e["filename"] for e in sickos_pack.entries(self.roster)
                    if e["side"] == wanted and (e["id"] == sickos_pack.SPLIT_ID or wanted == "both"))

    def test_the_whole_roster_goes_from_release_to_candidate_bundle(self):
        self.assertEqual([None, None], self.verify(self.files))
        neo = self.runtime / "libraries/net/neoforged/neoforge/21.1.268"
        neo.mkdir(parents=True)
        (self.runtime / "run.sh").write_text("#!/bin/sh")
        (neo / "neoforge-21.1.268-server.jar").write_bytes(b"loader")
        (neo / "unix_args.txt").write_text("fixture")
        preset, bundle = self.dir / "preset.zip", self.dir / "bundle.tar.gz"
        with zipfile.ZipFile(preset, "w") as archive:
            archive.writestr("pack.mcmeta", "{}")
        build_bundle.package(self.runtime, preset, bundle, candidate())
        out = self.dir / "out"
        out.mkdir()
        with bundle.open("rb") as stream:
            manifest = server_host.unpack(stream, out, "production")
        self.assertEqual({e["filename"] for e in sickos_pack.entries(self.roster, "server")},
                         {name.rpartition("/")[2] for name in manifest["files"] if name.startswith("runtime/mods/")})
        self.assertIn(f"runtime/mods/{self.side('server')}", manifest["files"])
        self.assertNotIn(f"runtime/mods/{self.side('client')}", manifest["files"])

    def test_each_side_has_exactly_one_right_environment(self):
        states = ("required", "optional", "unsupported")
        right = {"both": ("required", "required"), "client": ("required", "unsupported"), "server": ("unsupported", "required")}
        for side, good in right.items():
            path = f"mods/{self.side(side)}"
            for env in [None, {}, {"server": good[1]}, {"client": good[0]},
                        *({"client": c, "server": s} for c in states for s in states if (c, s) != good)]:
                with self.subTest(side=side, env=env):
                    release, deployment = self.verify([dict(f, env=env) if f["path"] == path else f for f in self.files])
                    self.assertIn("files differ from the roster", release)
                    self.assertEqual(f"released side differs: {path}", deployment)

    def test_server_files_must_be_the_released_bytes(self):
        for side in ("both", "server"):
            jar = self.runtime / "mods" / self.side(side)
            data = jar.read_bytes()
            with self.subTest(side=side):
                jar.write_bytes(b"other")
                self.assertEqual([None, f"released server hash differs: mods/{jar.name}"], self.verify(self.files))
            jar.write_bytes(data)
        for side in ("client", "server"):
            with self.subTest(missing=side):
                self.assertEqual("released pack roster differs",
                                 self.verify([f for f in self.files if f["path"] != f"mods/{self.side(side)}"])[1])


class OrderTest(unittest.TestCase):
    def stable(self, version, **changes):
        return record(dict(base.manifest("production", version), **changes))

    def test_candidate_after_what_production_runs(self):
        new = record(candidate())
        self.assertEqual("deploy", candidate_decision(new, None))
        for old in (self.stable("0.74.9"), record(candidate("0.74.0-rc.9"))):
            self.assertEqual("deploy", candidate_decision(new, old))
        self.assertEqual("deploy", candidate_decision(record(candidate("0.75.0-rc.10")), record(candidate("0.75.0-rc.9"))))
        for version in ("0.75.0", "0.75.1", "0.76.0", "1.0.0"):
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, "stable release of the same or a newer"):
                candidate_decision(new, self.stable(version))
        for version in ("0.75.0-rc.2", "0.75.0-rc.10", "0.75.1-rc.1", "1.0.0-rc.1"):
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, "newer candidate is already"):
                candidate_decision(new, record(candidate(version)))
        with self.assertRaisesRegex(ValueError, "unknown prerelease"):
            candidate_decision(new, self.stable("0.74.0-beta.1"))
        with self.assertRaisesRegex(ValueError, "not a production record"):
            candidate_decision(new, record(base.manifest("staging", RC)))

    def test_replay_and_conflict(self):
        new = record(candidate())
        self.assertEqual("replay", candidate_decision(dict(new, sequence=99), new))
        for change in ({"sha": SHA2}, {"pack_digest": DIGEST2}, {"release_id": 12}, {"asset_id": 23}, {"asset_digest": DIGEST},
                       {"payload_digest": DIGEST}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "reused or changed"):
                candidate_decision(dict(new, **change), new)

    def test_stable_after_a_candidate(self):
        old = record(candidate("0.75.0-rc.3"))
        for version, expected in (("0.75.0", "deploy"), ("0.75.1", "deploy"), ("1.0.0", "deploy"),
                                  ("0.74.9", "stale"), ("0.74.10", "stale")):
            with self.subTest(version=version):
                self.assertEqual(expected, production_order(self.stable(version), old))

    def test_everything_else_still_uses_the_existing_rule(self):
        stable, staging = self.stable("0.75.0"), record(base.manifest("staging", RC))
        cases = [(stable, None), (stable, self.stable("0.74.1")), (stable, self.stable("0.76.0")), (stable, stable),
                 (staging, None), (staging, staging), (staging, dict(staging, sequence=9)),
                 (staging, dict(staging, sequence=1, sha=SHA2)), (staging, dict(staging, sequence=1, sha=SHA2, pack_digest=DIGEST2))]
        for new, old in cases:
            with self.subTest(new=new, old=old):
                self.assertEqual(deployment_decision(new, old), production_order(new, old))
        with self.assertRaisesRegex(ValueError, "released version reused"):
            production_order(dict(stable, release_id=9), stable)


class CandidateHostTest(unittest.TestCase):
    """The real receiver code on two fixture environments of one host."""

    def setUp(self):
        self.host = {}
        for name in ("staging", "production"):
            fixture = base.HostTest("test_first_boot_preset_replay_advance_and_failed_rollback")
            fixture.setUp()
            self.addCleanup(fixture.doCleanups)
            self.host[name] = fixture
        self.staging, self.production = self.host["staging"], self.host["production"]
        etc = self.production.dpath / "etc"
        etc.mkdir(mode=0o700)
        self.permit_path = etc / "candidate-permit.json"
        self.used = etc / "used-candidate-permits"
        properties = self.production.config.properties
        properties.write_text(properties.read_text().replace("25566", "25565"))
        self.production.config = dataclasses.replace(
            self.production.config, environment="production", port=25565, permit=self.permit_path,
            staging=self.staging.root)
        self.root = self.production.root
        self.calls = self.production.system.calls
        quiet = patch("builtins.print")
        quiet.start()
        self.addCleanup(quiet.stop)
        self.assertEqual("deployed", self.stage())

    def stage(self, version=RC, **changes):
        return self.staging.candidate(base.manifest("staging", version, **changes))

    def permit(self, value=None, *, write=True, staging=None, **changes):
        value = value or candidate()
        state = json.loads((self.staging.root / "state.json").read_text())
        permit = {"schema": 1, "permit": PERMIT, "environment": "production",
                  "payload_digest": state.get("started", {}).get("payload_digest"),
                  **{k: value[k] for k in ("tag", "sha", "release_id", "asset_id", "asset_digest", "pack_digest")},
                  "staging": {"sha": state["sha"], "sequence": state["sequence"],
                              "release": (self.staging.root / "current").resolve().name, **(staging or {})}, **changes}
        if write:
            self.write(json.dumps(permit))
        return permit

    def write(self, text):
        self.permit_path.unlink(missing_ok=True)
        self.permit_path.write_text(text)
        self.permit_path.chmod(0o600)

    def promote(self, value=None):
        return self.production.candidate(value or candidate())

    def snapshot(self):
        """All that a refusal must leave as it was."""
        read = lambda p: p.read_bytes() if p.is_file() else None
        return (list(self.calls), read(self.root / "state.json"), os.path.realpath(self.root / "current"),
                sorted(p.name for p in (self.root / "releases").iterdir()),
                sorted(p.name for p in (self.root / "backups").iterdir()),
                sorted(p.relative_to(self.root).as_posix() for p in (self.root / "shared").rglob("*")), (self.root / "pending.json").exists(),
                read(self.permit_path), sorted(p.name for p in self.used.iterdir()) if self.used.exists() else [],
                read(self.staging.root / "state.json"), os.path.realpath(self.staging.root / "current"),
                list(self.staging.system.calls))

    def refused(self, reason, value=None):
        before = self.snapshot()
        with self.assertRaisesRegex((ValueError, OSError), reason):
            self.promote(value)
        self.assertEqual(before, self.snapshot())

    def state(self):
        return json.loads((self.root / "state.json").read_text())

    def test_exact_permit_promotes_once_and_leaves_a_record(self):
        permit = self.permit()
        self.assertEqual("deployed", self.promote())
        self.assertEqual(["stop", "start"], self.calls)
        self.assertFalse(self.permit_path.exists())
        self.assertEqual(permit, json.loads((self.used / (PERMIT + ".json")).read_text()))
        self.assertEqual(0o700, self.used.stat().st_mode & 0o777)
        state = self.state()
        self.assertEqual((2, "v" + RC, 22, ASSET, PERMIT),
                         tuple(state[k] for k in ("schema", "tag", "asset_id", "asset_digest", "permit")))
        self.assertFalse((self.root / "pending.json").exists())
        # Staging was read, never changed.
        self.assertEqual(["stop", "start"], self.staging.system.calls)

    def test_no_permit_is_the_default(self):
        self.refused("no candidate permit on this host")
        self.production.config = dataclasses.replace(self.production.config, permit=None)
        self.permit()
        self.refused("no candidate path")

    def test_fixed_paths_are_production_only(self):
        for environment, permit in (("staging", None), ("production", Path("/etc/sickos/production/candidate-permit.json"))):
            with (self.subTest(environment=environment), patch.object(sys, "argv", ["sickos-deploy", environment]),
                  patch.object(server_host.os, "geteuid", return_value=0), patch.object(server_host, "deploy") as run,
                  patch.object(sys, "stdin", SimpleNamespace(buffer=None))):
                server_host.main()
                config = run.call_args.args[0]
                self.assertEqual(permit, config.permit)
                self.assertEqual(Path("/srv/sickos/staging") if permit else None, config.staging)

    def test_every_permit_field_is_exact(self):
        wrong = {"tag": "v0.75.0-rc.2", "sha": SHA2, "release_id": 12, "asset_id": 23, "asset_digest": DIGEST, "pack_digest": DIGEST2,
                 "payload_digest": DIGEST}
        for key, value in wrong.items():
            with self.subTest(permit=key):
                self.permit(**{key: value})
                self.refused(f"permit is for a different candidate: {key}$")
        self.permit()
        del wrong["payload_digest"]  # follows from the files: next test
        for key, value in wrong.items():
            with self.subTest(bundle=key):
                changes = {key: value}
                if key == "tag":
                    changes["version"] = value[1:]
                self.refused(f"permit is for a different candidate: {key}$", candidate(**changes))
        for key in ("release_id", "asset_id"):
            for value in (True, str(candidate()[key]), float(candidate()[key]), None, "*"):
                with self.subTest(key=key, value=value):
                    self.permit(**{key: value})
                    self.refused(f"permit is for a different candidate: {key}$")

    def test_every_file_of_the_bundle_must_be_the_one_staging_started(self):
        started = json.loads((self.staging.root / "state.json").read_text())["started"]
        self.assertEqual({"sha": SHA, "release": (self.staging.root / "current").resolve().name,
                          "payload_digest": started["payload_digest"]}, started)
        for name in PAYLOAD:
            with self.subTest(name=name), other_files(name):
                self.permit()  # says what staging started; the bundle differs
                self.refused("permit is for a different candidate: payload_digest$")
                # A permit written for the bundle instead does not match staging.
                with tempfile.TemporaryDirectory() as d:
                    _, bundle = base.fixture_bundle(Path(d), candidate())
                self.permit(payload_digest=bundle["payload_digest"])
                self.refused("staging started different files")
        self.permit()
        self.assertEqual("deployed", self.promote())
        self.assertEqual(started["payload_digest"], self.state()["payload_digest"])

    def test_files_that_staging_only_received_are_never_recorded_as_started(self):
        state = self.staging.root / "state.json"
        started = json.loads(state.read_text())["started"]
        name = "libraries/new.jar"
        with other_files(name):
            self.assertEqual("advance", self.stage(sequence=6, sha=SHA2))  # same pack: received, not started
        after = json.loads(state.read_text())
        self.assertEqual((SHA2, 6, started), (after["sha"], after["sequence"], after["started"]))
        with tempfile.TemporaryDirectory() as d, other_files(name):
            _, bundle = base.fixture_bundle(Path(d), candidate(sha=SHA2))
        self.permit(candidate(sha=SHA2), payload_digest=bundle["payload_digest"])
        with other_files(name):
            self.refused("staging did not start this candidate's own commit", candidate(sha=SHA2))
        # A failed start keeps the old record too; the next good start replaces it.
        with other_files(name):
            self.staging.system.fail = True
            with self.assertRaisesRegex(RuntimeError, "failed candidate readiness"):
                self.stage("0.75.0-rc.2", sequence=7, sha="e" * 40, digest=DIGEST2)
            self.assertEqual(after, json.loads(state.read_text()))
            self.assertEqual("deployed", self.stage("0.75.0-rc.2", sequence=8, sha="e" * 40, digest=DIGEST2))
        now = json.loads(state.read_text())["started"]
        self.assertEqual(("e" * 40, (self.staging.root / "current").resolve().name, bundle["payload_digest"]),
                         (now["sha"], now["release"], now["payload_digest"]))

    def test_staging_without_a_trustworthy_started_record(self):
        state = self.staging.root / "state.json"
        good = json.loads(state.read_text())
        self.permit()

        def write(**started):
            state.write_text(json.dumps(dict(good, started=dict(good["started"], **started))))
        for reason, changes in (("another release folder", {"release": SHA + "-" + "0" * 12}),
                                ("candidate's own commit", {"sha": SHA2}), ("different files", {"payload_digest": DIGEST}),
                                ("different files", {"payload_digest": None}), ("unexpected metadata", {"extra": 1})):
            with self.subTest(reason=reason, changes=changes):
                write(**changes)
                self.refused(reason)
        state.write_text(json.dumps(dict(good, started=[])))
        self.refused("unexpected metadata")
        # As the receiver before this one left it; a commit that starts nothing adds nothing.
        state.write_text(json.dumps({k: v for k, v in good.items() if k != "started"}))
        self.refused("no record of the files it started")
        self.assertEqual("advance", self.stage(sequence=6, sha=SHA2))
        self.assertNotIn("started", json.loads(state.read_text()))
        self.permit(payload_digest=good["started"]["payload_digest"])
        self.refused("no record of the files it started")

    def test_stable_production_keeps_its_old_record(self):
        value = base.manifest("production", "0.74.1")
        self.assertEqual("deployed", self.promote(value))
        self.assertEqual(record(value), self.state())

    def test_malformed_permits(self):
        good = self.permit(write=False)
        for reason, text in (
                ("unexpected metadata", json.dumps(dict(good, extra=1))),
                ("unexpected metadata", json.dumps({k: v for k, v in good.items() if k != "asset_digest"})),
                ("unexpected metadata", json.dumps(dict(good, staging=dict(good["staging"], extra=1)))),
                ("unexpected metadata", json.dumps(dict(good, staging=None))),
                ("unexpected metadata", json.dumps([good, good])),
                ("duplicate JSON key", json.dumps(good)[:-1] + ', "tag": "v0.75.0-rc.1"}'),
                ("Expecting", "yes"), ("Extra data", json.dumps(good) * 2),
                ("wrong size", ""), ("wrong size", json.dumps(good) + " " * 4096),
                ("unknown permit schema", json.dumps(dict(good, schema=True))),
                ("unknown permit schema", json.dumps(dict(good, schema=2))),
                ("not for production", json.dumps(dict(good, environment="staging"))),
                ("invalid permit number", json.dumps(dict(good, permit="../../x"))),
                ("invalid permit number", json.dumps(dict(good, permit=1)))):
            with self.subTest(reason=reason, text=text[-60:]):
                self.write(text)
                self.refused(reason)

    def test_unsafe_permit_files(self):
        self.permit()
        for mode in (0o640, 0o604, 0o660, 0o666, 0o700, 0o4600):
            with self.subTest(mode=oct(mode)):
                self.permit_path.chmod(mode)
                self.refused("wrong mode")
        self.permit_path.chmod(0o600)
        self.permit_path.parent.chmod(0o777)
        self.refused("unsafe owner/mode")
        self.permit_path.parent.chmod(0o700)
        other = self.permit_path.with_name("other")
        os.link(self.permit_path, other)
        self.refused("second name")
        self.permit_path.unlink()
        self.permit_path.symlink_to(other)
        self.refused("not a plain file")
        self.permit_path.unlink()
        os.mkfifo(self.permit_path, 0o600)
        self.refused("not a plain file")
        self.permit_path.unlink()
        self.permit_path.mkdir()
        self.refused("not a plain file")
        self.permit_path.rmdir()
        # Another owner: only the owner check is made to see a different user.
        self.permit()
        real = os.fstat

        def fstat(fd):
            info = real(fd)
            if os.path.samestat(info, os.stat(self.permit_path)):
                return SimpleNamespace(st_mode=info.st_mode, st_uid=os.geteuid() + 1, st_nlink=1, st_size=info.st_size)
            return info
        with patch.object(server_host.os, "fstat", fstat):
            self.refused("wrong owner")
        self.assertEqual("deployed", self.promote())  # the very same file, unpatched

    def test_staging_must_still_be_what_the_permit_describes(self):
        for key, value in (("sha", SHA2), ("sequence", 6), ("sequence", 5.0), ("release", SHA + "-" + "0" * 12)):
            with self.subTest(key=key, value=value):
                self.permit(staging={key: value})
                self.refused(f"staging changed since the permit: {key}$")
        self.permit()
        self.assertEqual("advance", self.stage(sequence=6, sha=SHA2))  # docs-only commit after the permit
        self.refused("staging changed since the permit: sha$")
        # A permit written for that newer record is fine: the server process
        # that staging runs is still the one built from the candidate commit.
        self.permit()
        self.assertEqual("deployed", self.promote())

    def test_staging_must_have_started_this_exact_candidate(self):
        self.assertEqual("deployed", self.stage("0.75.0-rc.2", sequence=6, sha=SHA2, digest=DIGEST2))
        self.permit()
        self.refused("staging did not test this candidate: version$")
        same_version = dict(sequence=7, sha="e" * 40)
        self.assertEqual("deployed", self.stage(**same_version, digest=DIGEST))
        self.permit()
        self.refused("staging did not start this candidate's own commit")
        self.assertEqual("deployed", self.stage(sequence=8, digest="f" * 64))
        self.permit()
        self.refused("staging did not test this candidate: pack_digest$")

    def test_staging_loader_and_mod_files_must_match(self):
        state = self.staging.root / "state.json"
        original = json.loads(state.read_text())
        for key, value in (("neoforge", "21.1.1"), ("minecraft", "1.21"), ("environment", "production")):
            with self.subTest(key=key):
                state.write_text(json.dumps(dict(original, **{key: value})))
                self.permit()
                self.refused("staging did not test this candidate")
        state.write_text(json.dumps(original))
        mods = (self.staging.root / "current").resolve() / "mods"
        self.permit()
        jar = mods / "example.jar"
        jar.write_bytes(b"swapped")
        self.refused("staging runs different mod files")
        jar.write_bytes(b"mod")
        (mods / "extra.jar").write_bytes(b"extra")
        self.refused("staging runs different mod files")
        (mods / "extra.jar").unlink()
        jar.unlink()
        self.refused("staging runs different mod files")
        outside = self.staging.dpath / "outside.jar"
        outside.write_bytes(b"mod")
        jar.symlink_to(outside)
        self.refused("symbolic links")
        jar.unlink()
        os.mkfifo(jar)
        self.refused("staging mod is not a plain file")
        jar.unlink()
        mods.rename(mods.with_name("mods.away"))
        mods.symlink_to("mods.away")
        (mods / "example.jar").write_bytes(b"mod")
        self.refused("staging runs different mod files")

    def test_unfinished_missing_or_busy_staging(self):
        import fcntl
        self.permit()
        pending = self.staging.root / "pending.json"
        pending.write_text("{}")
        self.refused("staging has an unfinished deployment")
        pending.unlink()
        with (self.staging.root / "deploy.lock").open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.refused("being deployed right now")
        self.staging.root.chmod(0o777)
        self.refused("unsafe owner/mode")
        self.staging.root.chmod(0o700)
        releases, current = self.staging.root / "releases", self.staging.root / "current"
        releases.chmod(0o777)
        self.refused("unsafe owner/mode")
        releases.chmod(0o755)
        target = current.resolve()
        elsewhere = self.staging.dpath / target.name
        server_host.shutil.copytree(target, elsewhere, symlinks=True)
        current.unlink()
        current.symlink_to(elsewhere)
        self.refused("unsafe staging current symlink")
        current.unlink()
        current.symlink_to(target)
        state = self.staging.root / "state.json"
        saved = state.read_bytes()
        state.unlink()
        self.refused("staging has no finished deployment")
        state.write_bytes(saved)
        (self.staging.root / "deploy.lock").unlink()
        self.refused("no staging deployment on this host")

    def staging_process(self, newer):
        """A real second process that will deploy to staging when told to.

        Started before the promotion, as on the host: a process forked in the
        middle of one would inherit the very lock it has to wait for.
        """
        ready, at_lock = os.pipe()
        go, tell = os.pipe()
        pid = os.fork()
        if not pid:
            code = 99
            try:
                real = server_host.fcntl.flock

                def flock(*args):
                    os.write(at_lock, b"x")  # at the lock, before asking for it
                    real(*args)
                server_host.fcntl.flock = flock
                os.read(go, 1)
                code = {"advance": 20, "deployed": 21}[self.stage(**newer)]
            finally:
                os._exit(code)
        for fd in (at_lock, go):
            os.close(fd)
        for fd in (ready, tell):
            self.addCleanup(os.close, fd)
        return pid, ready, tell

    def staging_tries_now(self, process):
        """Tell it to deploy; it must arrive at the lock, wait there and change nothing."""
        pid, ready, tell = process
        state = (self.staging.root / "state.json").read_bytes()
        os.write(tell, b"x")
        self.assertEqual(b"x", os.read(ready, 1))
        time.sleep(0.3)
        self.assertEqual((0, 0), os.waitpid(pid, os.WNOHANG), "staging moved on during the production deployment")
        self.assertEqual(state, (self.staging.root / "state.json").read_bytes())

    def exit_code(self, process):
        for _ in range(1000):
            done, status = os.waitpid(process[0], os.WNOHANG)
            if done:
                return os.waitstatus_to_exitcode(status)
            time.sleep(0.01)
        os.kill(process[0], signal.SIGKILL)
        os.waitpid(process[0], 0)
        self.fail("staging is still locked")

    def race(self, name, newer, code, target=server_host):
        """Staging tries to move on just before one step of a promotion."""
        self.permit()
        process, tried, real = self.staging_process(newer), [], getattr(target, name)

        def step(*args, **kwargs):
            if not tried:
                tried.append(True)
                self.staging_tries_now(process)
            return real(*args, **kwargs)
        with patch.object(target, name, step):
            self.assertEqual("deployed", self.promote())
        self.assertEqual([True], tried)
        # Production is finished, so the same waiting process now goes through.
        self.assertEqual(code, self.exit_code(process))
        self.assertEqual(newer["sha"], json.loads((self.staging.root / "state.json").read_text())["sha"])

    ADVANCE = {"sequence": 6, "sha": SHA2}
    DEPLOY = {"sequence": 6, "sha": SHA2, "digest": DIGEST2}
    NEWER = dict(DEPLOY, version="0.75.0-rc.2")

    def test_staging_waits_after_validation_before_the_permit(self):
        self.race("require_snapshot_headroom", self.NEWER, 21)  # the interleaving found in review: rc.1 to rc.2
        self.assertEqual("0.75.0-rc.1", self.state()["version"])

    def test_staging_waits_while_the_permit_is_used(self):
        self.race("use_permit", self.DEPLOY, 21)

    def test_staging_waits_while_production_stops(self):
        self.race("stop", self.ADVANCE, 20, target=self.production.system)

    def test_staging_waits_while_production_switches(self):
        self.race("atomic_current", self.DEPLOY, 21)

    def test_staging_waits_until_production_is_ready(self):
        self.race("start_and_wait", self.DEPLOY, 21, target=self.production.system)

    def test_staging_waits_through_a_rollback(self):
        self.assertEqual("deployed", self.promote(base.manifest("production", "0.74.1", sha=SHA2, digest=DIGEST2)))
        self.permit()
        process, real = self.staging_process(self.ADVANCE), self.production.system.start_and_wait

        def start():
            if self.state()["version"] == "0.74.1" and not (self.root / "current").resolve().name.startswith(SHA):
                self.staging_tries_now(process)  # the old server is on its way back
            real()
        self.production.system.fail = True
        with (patch.object(self.production.system, "start_and_wait", start),
              self.assertRaisesRegex(RuntimeError, "failed candidate readiness")):
            self.promote()
        self.assertEqual(20, self.exit_code(process))

    def test_a_refusal_or_a_stable_release_leaves_staging_free(self):
        self.permit()
        low = SimpleNamespace(f_frsize=4096, f_bsize=4096, f_bavail=1, f_favail=1)
        with patch("server_host.os.statvfs", return_value=low):
            self.refused("disk headroom")
        self.assertEqual("advance", self.stage(**self.ADVANCE))
        process, real = self.staging_process({"sequence": 7, "sha": "e" * 40}), self.production.system.start_and_wait

        def start():
            os.write(process[2], b"x")
            self.assertEqual(20, self.exit_code(process))
            real()
        with patch.object(self.production.system, "start_and_wait", start):
            self.assertEqual("deployed", self.promote(base.manifest("production", "0.74.1")))

    def test_used_permit_and_its_number_never_work_again(self):
        self.permit()
        self.assertEqual("deployed", self.promote())
        self.assertEqual("replay", self.promote())  # already there: nothing restarts
        self.assertEqual(["stop", "start"], self.calls)
        # The next candidate with a permit carrying the old number.
        self.assertEqual("deployed", self.stage("0.75.0-rc.2", sequence=6, sha=SHA2, digest=DIGEST2))
        second = candidate("0.75.0-rc.2", sha=SHA2, pack_digest=DIGEST2)
        self.refused("no candidate permit", second)
        self.permit(second)
        self.refused("number was already used", second)
        self.permit(second, permit="2" * 32)
        self.assertEqual("deployed", self.promote(second))
        self.assertEqual(2, len(list(self.used.iterdir())))
        # Back to rc.1, even with a fresh permit.
        self.permit(permit="3" * 32)
        self.refused("newer candidate is already in production")

    def test_failed_start_rolls_back_and_the_permit_stays_used(self):
        old = base.manifest("production", "0.74.1", sha=SHA2, digest=DIGEST2)
        self.assertEqual("deployed", self.promote(old))
        prior, state = (self.root / "current").resolve(), self.state()
        world = self.root / "shared/world/level.dat"
        world.write_text("old world")
        self.permit()
        self.production.system.fail = True
        with self.assertRaisesRegex(RuntimeError, "failed candidate readiness"):
            self.promote()
        self.assertEqual(["stop", "start"] * 3, self.calls)
        self.assertEqual((prior, state, "old world"), ((self.root / "current").resolve(), self.state(), world.read_text()))
        self.assertFalse((self.root / "pending.json").exists())
        self.assertTrue((self.used / (PERMIT + ".json")).is_file())
        self.refused("no candidate permit")
        self.permit()
        self.refused("number was already used")
        self.permit(permit="2" * 32)
        self.assertEqual("deployed", self.promote())

    def test_failed_clean_stop_keeps_the_marker_and_the_permit_used(self):
        self.permit()
        self.production.system.fail_stop = True
        with self.assertRaisesRegex(ValueError, "clean world save"):
            self.promote()
        self.assertTrue((self.root / "pending.json").exists())
        self.assertFalse(self.permit_path.exists())
        self.refused("unfinished deployment")

    def test_a_refusal_before_the_service_is_touched_keeps_the_permit(self):
        self.permit()
        low = SimpleNamespace(f_frsize=4096, f_bsize=4096, f_bavail=1, f_favail=1)
        with patch("server_host.os.statvfs", return_value=low):
            self.refused("disk headroom")
        self.assertEqual("deployed", self.promote())

    def test_unsafe_used_folder_stops_before_the_service(self):
        self.permit()
        for make in (lambda: (self.used.mkdir(), self.used.chmod(0o777)), lambda: self.used.symlink_to(self.root)):
            make()
            with self.assertRaisesRegex((ValueError, OSError), "unsafe|expected real directory"):
                self.promote()
            self.assertEqual([], self.calls)
            self.assertTrue(self.permit_path.is_file())
            self.used.unlink() if self.used.is_symlink() else self.used.rmdir()

    def test_permit_removed_or_changed_midway(self):
        def during(action):
            real = server_host.require_snapshot_headroom
            return patch.object(server_host, "require_snapshot_headroom", lambda root: (real(root), action()))
        for reason, action in (("no candidate permit", self.permit_path.unlink),
                               ("changed during the deployment", lambda: self.permit(permit="2" * 32))):
            self.permit()
            before = self.snapshot()
            with self.subTest(reason=reason), during(action), self.assertRaisesRegex(ValueError, reason):
                self.promote()
            after = self.snapshot()
            self.assertEqual(before[:7] + before[8:], after[:7] + after[8:])  # all but the permit: no leftovers
        self.assertTrue(self.permit_path.exists())

    def test_permit_replaced_in_the_very_moment_of_use(self):
        self.permit()
        real = os.rename

        def rename(source, target):
            if source == self.permit_path:
                self.permit(tag="v0.75.0-rc.2")
            real(source, target)
        before = self.snapshot()
        with patch.object(server_host.os, "rename", rename), self.assertRaisesRegex(ValueError, "replaced while"):
            self.promote()
        after = self.snapshot()
        self.assertEqual((before[:7], before[9:]), (after[:7], after[9:]))
        self.refused("no candidate permit")  # neither of the two is left to use

    def fork(self, prepare=lambda: None):
        """Run one promotion in its own process and return its pid."""
        pid = os.fork()
        if pid:
            return pid
        code = 99
        try:
            prepare()
            code = {"deployed": 10, "replay": 11}[self.promote()]
        except ValueError as error:
            code = 12 if "no candidate permit" in str(error) else 98
        except RuntimeError:
            code = 13
        finally:
            os._exit(code)

    def test_killed_right_after_the_permit_is_used(self):
        self.permit()
        use = server_host.use_permit
        kill = lambda *a, **k: (use(*a, **k), os.kill(os.getpid(), signal.SIGKILL))
        pid = self.fork(lambda: setattr(server_host, "use_permit", kill))
        self.assertEqual(signal.SIGKILL, os.WTERMSIG(os.waitpid(pid, 0)[1]))
        # Used and on record, nothing else changed, later deployments not blocked.
        self.assertFalse(self.permit_path.exists())
        self.assertTrue((self.used / (PERMIT + ".json")).is_file())
        self.assertFalse((self.root / "pending.json").exists())
        self.assertEqual([[], []], [list((self.root / name).iterdir()) for name in ("releases", "backups")])
        self.refused("no candidate permit")
        self.assertEqual("deployed", self.promote(base.manifest("production", "0.74.1")))

    def test_killed_while_the_service_is_changing(self):
        self.permit()
        kill = lambda *a, **k: os.kill(os.getpid(), signal.SIGKILL)
        pid = self.fork(lambda: setattr(self.production.system, "start_and_wait", kill))
        self.assertEqual(signal.SIGKILL, os.WTERMSIG(os.waitpid(pid, 0)[1]))
        self.assertTrue((self.used / (PERMIT + ".json")).is_file())
        self.assertTrue((self.root / "pending.json").exists())
        self.permit(permit="2" * 32)
        self.refused("unfinished deployment")

    def test_two_runs_at_once(self):
        self.permit()
        codes = sorted(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) for pid in [self.fork(), self.fork()])
        self.assertEqual([10, 11], codes)  # one deploys, the other finds it already there
        self.assertEqual(1, len(list(self.used.iterdir())))
        self.assertEqual(1, len(list((self.root / "backups").iterdir())))

    def test_two_runs_at_once_when_the_first_fails(self):
        self.permit()
        fail = lambda: setattr(self.production.system, "fail", True)
        codes = sorted(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) for pid in [self.fork(fail), self.fork(fail)])
        self.assertEqual([12, 13], codes)  # one uses the permit and fails, the other has none
        self.assertFalse((self.root / "current").exists())

    def test_stable_never_needs_or_touches_a_permit(self):
        self.permit()
        before = self.permit_path.read_bytes()
        self.assertEqual("deployed", self.promote(base.manifest("production", "0.74.1")))
        self.assertEqual("deployed", self.promote(base.manifest("production", "0.75.0", sha=SHA2)))
        self.assertEqual(before, self.permit_path.read_bytes())
        self.assertNotIn("permit", self.state())
        self.refused("stable release of the same or a newer version is already in production")

    def test_stable_of_the_same_version_follows_the_candidate(self):
        self.permit()
        self.assertEqual("deployed", self.promote())
        self.assertEqual("stale", self.promote(base.manifest("production", "0.74.2", sha=SHA2)))
        self.assertEqual("v" + RC, self.state()["tag"])
        stable = base.manifest("production", "0.75.0", sha=SHA2, digest=DIGEST2)
        self.production.system.fail = True
        with self.assertRaisesRegex(RuntimeError, "failed candidate readiness"):
            self.promote(stable)
        self.assertEqual("v" + RC, self.state()["tag"])  # rolled back to the candidate
        self.assertEqual("deployed", self.promote(stable))
        self.assertEqual((1, "v0.75.0"), (self.state()["schema"], self.state()["tag"]))
        self.assertEqual("replay", self.promote(stable))
        self.permit(permit="2" * 32)
        self.refused("stable release of the same or a newer version is already in production")

    def test_staging_receiver_refuses_a_candidate_bundle(self):
        self.permit()
        bundle, _ = base.fixture_bundle(Path(tempfile.mkdtemp(dir=self.staging.dpath)), candidate())
        with bundle.open("rb") as stream, self.assertRaisesRegex(ValueError, "production only"):
            deploy(self.staging.config, stream, self.staging.system)


class CandidateWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text()
        self.stable, rest = self.text.split("\n  candidate-preflight:\n")
        self.preflight, self.deploy = rest.split("\n  candidate-deploy:\n")

    def test_only_a_person_on_main_with_the_box_ticked(self):
        for name, job in (("preflight", self.preflight), ("deploy", self.deploy)):
            condition = re.search(r"    if: \|\n((?:      .*\n)+)", job).group(1)
            parts = [line.strip().removesuffix(" &&") for line in condition.splitlines()]
            with self.subTest(job=name):
                self.assertEqual(["github.repository == 'brooswit-minecraft/sickos'", "github.ref == 'refs/heads/main'",
                                  "github.event_name == 'workflow_dispatch'", "inputs.candidate == true"], parts[:4])
                self.assertEqual([] if name == "preflight" else
                                 ["needs.candidate-preflight.outputs.decision == 'eligible'"], parts[4:])
                self.assertNotIn("||", condition)
        self.assertRegex(self.text, r"      candidate:\n.*\n        required: false\n        default: false\n        type: boolean\n")
        self.assertIn("    if: |\n      inputs.candidate != true &&\n", self.stable)

    def test_no_automation_can_choose_a_candidate(self):
        for path in (ROOT / ".github/workflows").iterdir():
            if path != WORKFLOW:
                with self.subTest(workflow=path.name):
                    self.assertNotRegex(path.read_text(), r"candidate=|asset_digest=")

    def test_same_protection_as_a_stable_release(self):
        self.assertIn("\n    environment: sickos-production\n    concurrency:\n      group: sickos-server-production\n"
                      "      cancel-in-progress: false\n", self.deploy)
        self.assertIn("    environment: sickos-${{ needs.preflight.outputs.target }}\n", self.stable)
        self.assertIn("      group: sickos-server-${{ needs.preflight.outputs.target }}\n", self.stable)
        self.assertNotIn("secrets.", self.preflight)
        self.assertNotIn("\n    environment:", self.preflight)
        # Credentials, tools and transfer are the same commands word for word.
        def commands(text, name):
            step = text.split(f"      - name: {name}\n", 1)[1].split("\n      - ", 1)[0]
            return step.split("        run: ", 1)[1].split("\n\n  #", 1)[0].rstrip()
        for name in ("Check protected deployment credentials before building",
                     "Download the exact independently reviewed installer",
                     "Send verified bundle to the fixed receiver", "Remove private bundle"):
            with self.subTest(step=name):
                self.assertEqual(commands(self.stable, name), commands(self.deploy, name))
        self.assertEqual(1, self.preflight.count("server_gate.py\" --environment production --candidate"))
        self.assertEqual(2, self.deploy.count("server_gate.py\" --environment production --candidate"))
        self.assertLess(self.deploy.index("Recheck the exact candidate"), self.deploy.index("Send verified bundle"))
        # No step may be skipped or allowed to fail on the way to the host.
        self.assertEqual(["if: always()"], re.findall(r"^        (if: .*)$", self.deploy, re.MULTILINE))
        self.assertNotIn("continue-on-error", self.text)
        # Typed values reach a shell only as environment values.
        for job in (self.preflight, self.deploy):
            for script in re.findall(r"        run: \|\n((?:          .*\n|\n)+)", job):
                self.assertNotIn("${{", script)

    def test_typed_identity_is_checked_first(self):
        block = self.preflight.split("id: identify_candidate", 1)[1].split("        run: |\n", 1)[1].split("      - uses:", 1)[0]
        script = "\n".join(line[10:] for line in block.splitlines())
        good = {"SOURCE_SHA": SHA, "SEQUENCE": "41", "RELEASE_TAG": "v" + RC, "RELEASE_ID": "11", "ASSET_ID": "22",
                "ASSET_DIGEST": ASSET}
        with tempfile.TemporaryDirectory() as d:
            output = Path(d) / "output"

            def check(**changes):
                output.write_text("")
                result = subprocess.run(["bash", "-e", "-c", script], capture_output=True, text=True,
                                        env={**os.environ, **good, **changes, "GITHUB_OUTPUT": str(output)})
                return result, output.read_text()
            result, body = check()
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertEqual(f"sha={SHA}\nsequence=41\ntag=v{RC}\nrelease_id=11\nasset_id=22\nasset_digest={ASSET}\n", body)
            cases = [({"RELEASE_TAG": tag}, "exact vX.Y.Z-rc.N tag") for tag in NOT_CANDIDATES]
            cases += [({"SOURCE_SHA": v}, "Invalid source SHA") for v in ("", "abc", "main", SHA + "\nx=1")]
            cases += [({"SEQUENCE": v}, "Sequence must be") for v in ("", "0", "1.5")]
            cases += [({"RELEASE_ID": v}, "exact release ID") for v in ("", "0", "latest", "1 1")]
            cases += [({"ASSET_ID": v}, "exact asset ID") for v in ("", "0", "22x")]
            cases += [({"ASSET_DIGEST": v}, "exact asset SHA-256") for v in ("", "sha256:" + ASSET, ASSET[1:], ASSET.upper())]
            for changes, reason in cases:
                with self.subTest(changes=changes):
                    result, body = check(**changes)
                    self.assertNotEqual(0, result.returncode)
                    self.assertIn(reason, result.stdout)
                    self.assertEqual("", body)


@unittest.skipUnless(os.environ.get("SICKOS_LOADER_BUILD"), "needs the network and Java; CI runs it on pull requests")
class LoaderBuildTest(unittest.TestCase):
    """Staging and production are built separately, so two loader installs must be equal."""

    def install(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            build_bundle.install_verified_neoforge(root, tomllib.loads((ROOT / "pack.toml").read_text())["versions"]["neoforge"])
            files = [root / "run.sh", *(p for p in (root / "libraries").rglob("*") if p.is_file())]
            return {p.relative_to(root).as_posix(): (p.stat().st_size, build_bundle.hash_file(p)) for p in files}

    def test_two_installs_give_the_same_files(self):
        first = self.install()
        time.sleep(3)  # a stored build time would differ
        second = self.install()
        self.assertGreater(len(first), 50)
        self.assertEqual([], sorted(n for n in first.keys() | second.keys() if first.get(n) != second.get(n)))


if __name__ == "__main__":
    unittest.main()
