"""Offline, deliberately invented two-artifact fixture. Never access the optional repo."""
import contextlib
import copy
import hashlib
import io
import json
import sys
import tempfile
import tomllib
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sickos_pack as sp
import curseforge_pack as cf


class SplitTest(unittest.TestCase):
    def setUp(self):
        self.roster = sp.load_roster()
        # The dummy pair exercises schema rules independently of any approved actual pair.
        self.roster["github"] = [e for e in self.roster["github"] if e["id"] not in {sp.SPLIT_ID, sp.OPTIMIZER_ID}]
        self.base = copy.deepcopy(self.roster)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bytes = {}
        for side in sp.SIDES:
            data = f"invented {side} bytes; not a released jar".encode()
            entry = dict(id=sp.SPLIT_ID, name="Example Side Split", side=side,
                         repository=sp.SPLIT_REPOSITORY, tag="v0.0.0-test", commit="0"*40,
                         prerelease=True, filename=f"dummy-{side}.jar", sha256=hashlib.sha256(data).hexdigest(),
                         mods=["example_side_split"], bundled=[])
            self.roster["github"].append(entry)
            self.bytes[sp.artifact_key(entry)] = data
        self.client, self.server = self.roster["github"][-2:]

    def refused(self, reason):
        with self.assertRaisesRegex(sp.SuiteError, reason):
            sp.validate(self.roster)

    def test_existing_roster_preserved_and_pair_one_logical_id(self):
        sp.validate(self.base)
        sp.validate(self.roster)
        self.assertEqual(len(sp.entries(self.base, "client")), 36)
        self.assertEqual(len(sp.entries(self.base, "server")), 30)
        all_pins = sp.expected_files(self.roster, ROOT)
        before = sp.expected_files(self.base, ROOT)
        for path, text in before.items():
            if path.startswith("mods/"):
                self.assertEqual(all_pins[path], text)
        for side, expected_count, other in (("client", 37, "server"), ("server", 31, "client")):
            key = f"mods/{sp.SPLIT_ID}-{side}.pw.toml"
            pin = tomllib.loads(all_pins[key])
            self.assertEqual(pin["side"], side)
            self.assertEqual(pin["filename"], f"dummy-{side}.jar")
            self.assertEqual(pin["download"]["hash"], hashlib.sha256(self.bytes[f"{sp.SPLIT_ID}-{side}"]).hexdigest())
            manifest = json.loads(all_pins[f"pack/{side}-manifest.json"])["mods"]
            self.assertEqual(len(manifest), expected_count)
            self.assertEqual([x["file"] for x in manifest if x["id"] == sp.SPLIT_ID], [f"mods/dummy-{side}.jar"])
            self.assertNotIn(f"dummy-{other}.jar", json.dumps(manifest))
        self.assertNotIn(f"mods/{sp.SPLIT_ID}.pw.toml", all_pins)

    def test_pair_must_be_complete_disjoint_and_same_release(self):
        self.roster["github"].pop()
        self.refused("exactly one client and one server")
        self.roster["github"].append(self.server)
        for key, value, reason in (("side", "client", "exactly one client and one server"),
                                    ("side", "both", "exactly one client and one server"),
                                    ("tag", "v0.0.1-test", "same project, release"),
                                    ("commit", "1"*40, "same project, release"),
                                    ("mods", ["different_mod"], "same project, release"),
                                    ("repository", "brooswit-minecraft/unrelated", "repository is not permitted"),
                                    ("filename", self.client["filename"], "repeated filename"),
                                    ("sha256", self.client["sha256"], "distinct bytes")):
            with self.subTest(key=key, value=value):
                old = self.server[key]
                self.server[key] = value
                self.refused(reason)
                self.server[key] = old
        self.roster["github"].append(copy.deepcopy(self.server))
        self.refused("exactly one client and one server")

    def test_unrelated_repository_mod_or_side_stays_forbidden(self):
        original = self.roster["github"][0]
        old = original["repository"]
        original["repository"] = sp.SPLIT_REPOSITORY
        self.refused("repository is not permitted")
        original["repository"] = old
        original["side"] = "server"
        self.refused("are client-only")
        original["side"] = "both"
        original["mods"] = list(self.client["mods"])
        self.refused("repeated mod id on client")
        original["mods"] = self.base["github"][0]["mods"]
        original["bundled"] = sorted(set(original["bundled"]) | set(self.client["mods"]))
        self.refused("must not be bundled")

    def test_verifier_keeps_download_and_dependency_inputs_separate(self):
        # All other pins are also synthetic for this test; no live fetch or metadata calls.
        all_entries = sp.entries(self.roster)
        payloads = {e["filename"]: b"fixture:" + e["filename"].encode() for e in all_entries}
        by_name = {e["filename"]: e for e in all_entries}
        checker = mock.Mock()
        def load(name, data):
            self.assertEqual(data, payloads[name])
            return name
        checker.load_jar.side_effect = load
        checker.analyze.return_value = ([], [])
        def ids(_checker, name):
            return by_name[name]["mods"], by_name[name]["bundled"]
        # Library ownership claims are unrelated to this test; satisfy their existing rules
        # with synthetic required rows, using the actual side-specific list handed to analyze.
        def analyze(jars, versions):
            mods = {m for name in jars for m in by_name[name]["mods"]}
            rows = []
            for lib in self.roster["library"]:
                for other in all_entries:
                    if other["id"] in lib["needed-by"]:
                        rows += [dict(owner=m, dep=lib["mods"][0], status="satisfied", side="BOTH")
                                 for m in other["mods"] if m in mods]
            return rows, []
        checker.analyze.side_effect = analyze
        with mock.patch.object(sp, "fetch_entry", side_effect=lambda entry, mc: payloads[entry["filename"]]), \
             mock.patch.object(sp.suite_tool, "dependency_checker", return_value=checker), \
             mock.patch.object(sp, "jar_ids", side_effect=ids), \
             mock.patch.object(sp, "check_split_artifact"), \
             mock.patch.object(sp.suite_tool, "fetch", return_value=b""), contextlib.redirect_stdout(io.StringIO()):
            sp.verify(self.roster, self.root)
        self.assertEqual((self.root/"client"/"dummy-client.jar").read_bytes(), payloads["dummy-client.jar"])
        self.assertEqual((self.root/"server"/"dummy-server.jar").read_bytes(), payloads["dummy-server.jar"])
        for side, calls in zip(sp.SIDES, checker.analyze.call_args_list):
            names = calls.args[0]
            self.assertIn(f"dummy-{side}.jar", names)
            self.assertNotIn(f"dummy-{'server' if side == 'client' else 'client'}.jar", names)

    def test_exact_experimental_plain_tag_cannot_be_marked_stable(self):
        for e in (self.client, self.server):
            e["tag"] = "v0.1.0"
            e["prerelease"] = True
        sp.validate(self.roster)
        self.client["prerelease"] = False
        self.refused("prerelease must say")
        self.client["prerelease"] = True
        self.client["tag"] = "v0.1.1"
        self.refused("prerelease must say")

    def test_side_implementation_and_sdk_are_checked_from_bytes(self):
        prefix = "io/github/brooswitminecraft/observability/"
        client = [prefix + "client/ClientStart.class"]
        server = [prefix + "DedicatedServerObservability.class", prefix + "TelemetryRuntime.class",
                  "META-INF/jarjar/launchdarkly-java-server-sdk-7.17.3.jar"]
        def jar(names):
            data = io.BytesIO()
            with zipfile.ZipFile(data, "w") as archive:
                for name in names:
                    archive.writestr(name, b"dummy")
            return data.getvalue()
        sp.check_split_artifact(self.client, jar(client))
        sp.check_split_artifact(self.server, jar(server))
        for entry, names, reason in ((self.client, server, "client artifact"), (self.server, client, "server artifact"),
                                     (self.client, client + [server[0]], "opposite-side"),
                                     (self.client, client + [server[2]], "nested SDK"),
                                     (self.client, client + ["com/launchdarkly/sdk/server/LDClient.class"], "client artifact"),
                                     (self.server, server + client, "server artifact"),
                                     (self.server, server[:2], "server artifact")):
            with self.subTest(side=entry["side"], names=names), self.assertRaisesRegex(sp.SuiteError, reason):
                sp.check_split_artifact(entry, jar(names))

    def test_mrpack_env_and_hashes_fail_closed(self):
        # Render all fake bytes/hashes locally, no fake real pins written into the repo.
        files = []
        for entry in sp.entries(self.roster):
            data = f"fixture {entry['filename']}".encode()
            fmt, _ = sp.pinned_hash(entry)
            entry[fmt] = hashlib.new(fmt, data).hexdigest()
            folder = self.root / entry["side"]
            folder.mkdir(exist_ok=True)
            (folder / entry["filename"]).write_bytes(data)
            files.append({"path": f"mods/{entry['filename']}", "downloads": [sp.file_url(entry)],
                          "hashes": {"sha512": hashlib.sha512(data).hexdigest()},
                          "env": {s: "required" if s in sp.entry_sides(entry) else "unsupported" for s in sp.SIDES}})
        index = {"formatVersion": 1, "game": "minecraft", "name": self.roster["pack"]["name"],
                 "versionId": self.roster["pack"]["version"], "dependencies": self.roster["pack"]["versions"], "files": files}
        mrpack = self.root / "fixture.mrpack"
        def run():
            with zipfile.ZipFile(mrpack, "w") as z:
                z.writestr("modrinth.index.json", json.dumps(index))
                for name in sp.CONFIG_FILES:
                    z.write(ROOT/name, f"overrides/{name}")
            sp.check_mrpack(self.roster, mrpack, self.root, ROOT)
        run()
        server = next(f for f in files if f["path"] == "mods/dummy-server.jar")
        server["env"]["client"] = "required"
        with self.assertRaisesRegex(sp.SuiteError, "files differ.*dummy-server"):
            run()
        server["env"]["client"] = "unsupported"
        server["hashes"]["sha512"] = "0"*128
        with self.assertRaisesRegex(sp.SuiteError, "files differ.*dummy-server"):
            run()

    def test_curseforge_client_export_never_contains_server_jar(self):
        # Invented IDs for missing entries; no storefront access, no actual listing change.
        (self.root/"pack").mkdir()
        rows = []
        for i, entry in enumerate(sp.entries(self.roster), 100000):
            project = entry["project"] if sp.is_curseforge(entry) else (i if entry["id"] != sp.SPLIT_ID else 900001)
            file = entry["file"] if sp.is_curseforge(entry) else i
            rows.append(dict(id=sp.artifact_key(entry), project=project, file=file, filename=entry["filename"]))
        def listing():
            (self.root/cf.LISTING).write_text("\n".join("[[file]]\n"+"\n".join(f"{k} = {json.dumps(v)}" for k,v in row.items()) for row in rows))
            return cf.load_listing(self.roster, self.root)
        found, missing = listing()
        self.assertFalse(missing)
        manifest = cf.manifest(self.roster, found)
        self.assertEqual(len(manifest["files"]), 37)
        client, server = [found[f"{sp.SPLIT_ID}-{side}"] for side in sp.SIDES]
        self.assertEqual([x["fileID"] for x in manifest["files"] if x["projectID"] == client["project"]], [client["file"]])
        with mock.patch.object(cf, "verify") as verify:
            output = self.root/"fixture.zip"
            cf.export(self.roster, found, {server["id"]: "server only"}, output, ROOT)
            self.assertNotIn(server["id"], verify.call_args.args[1])
            with zipfile.ZipFile(output) as z:
                self.assertEqual(json.loads(z.read("manifest.json")), manifest)
                self.assertTrue(all(not x.endswith(".jar") for x in z.namelist()))
            with self.assertRaisesRegex(sp.SuiteError, "dummy-client.jar"):
                cf.export(self.roster, found, {client["id"]: "client missing"}, output, ROOT)
        # listing rows are source objects, not the reloaded copies.
        server_row = next(x for x in rows if x["id"] == server["id"])
        server_row["file"] = client["file"]
        with self.assertRaisesRegex(sp.SuiteError, "share a file"):
            listing()
        server_row["file"] = 900002
        server_row["project"] = 900003
        with self.assertRaisesRegex(sp.SuiteError, "share one project"):
            listing()
        server_row["project"] = client["project"]
        unrelated = next(x for x in rows if x["id"] == "create")
        unrelated["project"] = client["project"]
        with self.assertRaisesRegex(sp.SuiteError, "share a project"):
            listing()


if __name__ == "__main__":
    unittest.main()
