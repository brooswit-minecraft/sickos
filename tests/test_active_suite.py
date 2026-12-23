"""Tests for scripts/active_suite.py. No network and no packwiz needed."""

import copy
import hashlib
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

import active_suite as suite_tool  # noqa: E402
from active_suite import SuiteError  # noqa: E402

COMMITTED = suite_tool.load_manifest()


def entry_by_id(suite, entry_id):
    return next(item for kind in ("github", "modrinth") for item in suite[kind] if item["id"] == entry_id)


class CommittedSuite(unittest.TestCase):
    def test_every_pin_is_generated_from_the_manifest(self):
        for channel in suite_tool.CHANNELS:
            directory = suite_tool.SUITE_DIR / channel
            entries = suite_tool.entries_for(COMMITTED, channel)
            self.assertEqual({path.name for path in (directory / "mods").iterdir()},
                             {f"{entry['id']}.pw.toml" for entry in entries})
            for entry in entries:
                text = (directory / "mods" / f"{entry['id']}.pw.toml").read_text(encoding="utf-8")
                self.assertEqual(text, suite_tool.render_pin(entry))
                tomllib.loads(text)

    def test_readme_names_the_neoforge_version_to_choose(self):
        # packwiz users choose NeoForge by hand, so the guide must follow the manifest.
        guide = (suite_tool.SUITE_DIR / "README.md").read_text(encoding="utf-8")
        for channel in suite_tool.CHANNELS:
            version = COMMITTED["channels"][channel]["neoforge"]
            with self.subTest(channel=channel):
                self.assertRegex(guide, rf"\| \*\*{channel}\*\*[^|]*\| {version} \|")
                self.assertRegex(guide, rf"\*\*{version}\*\* for {channel}")

    def test_index_and_pack_hashes_match_the_files(self):
        for channel in suite_tool.CHANNELS:
            directory = suite_tool.SUITE_DIR / channel
            index_bytes = (directory / "index.toml").read_bytes()
            pack = tomllib.loads((directory / "pack.toml").read_text(encoding="utf-8"))
            self.assertEqual(pack["index"]["hash"], hashlib.sha256(index_bytes).hexdigest())
            files = tomllib.loads(index_bytes.decode())["files"]
            for item in files:
                self.assertTrue(item["metafile"], "a pack holds pin files only")
                self.assertEqual(item["hash"], hashlib.sha256((directory / item["file"]).read_bytes()).hexdigest())

    def test_packs_never_ship_player_files_or_jars(self):
        for channel in suite_tool.CHANNELS:
            names = suite_tool.relative_files(suite_tool.SUITE_DIR / channel)
            extra = {name for name in names if not name.startswith("mods/")} - {"pack.toml", "index.toml"}
            self.assertEqual(extra, set())
            self.assertTrue(all(name.endswith(".pw.toml") for name in names if name.startswith("mods/")))

    def test_channels_have_different_names_so_prism_keeps_them_apart(self):
        names = {suite_tool.pack_name(COMMITTED, channel) for channel in suite_tool.CHANNELS}
        self.assertEqual(len(names), 2)
        self.assertNotIn("sickos", " ".join(names).lower())

    def test_stable_has_no_prerelease(self):
        for entry in suite_tool.entries_for(COMMITTED, "stable"):
            if suite_tool.is_ours(entry):
                self.assertFalse(entry["prerelease"], entry["id"])
                self.assertNotIn("-", entry["tag"])

    def test_the_main_pack_does_not_index_the_suite(self):
        self.assertNotIn("active-suite", (ROOT / "index.toml").read_text(encoding="utf-8"))
        self.assertIn("active-suite/", (ROOT / ".packwizignore").read_text(encoding="utf-8").splitlines())


class ManifestRules(unittest.TestCase):
    def refused(self, message, change):
        suite = copy.deepcopy(COMMITTED)
        change(suite)
        with self.assertRaisesRegex(SuiteError, message):
            suite_tool.validate_manifest(suite)

    def test_prerelease_in_stable(self):
        self.refused("which stable never includes",
                     lambda s: entry_by_id(s, "dynamic-atmosphere").update(channels=["stable", "preview"]))

    def test_prerelease_tag_called_a_release(self):
        self.refused("prerelease must be true",
                     lambda s: entry_by_id(s, "dynamic-atmosphere").update(prerelease=False))

    def test_repository_outside_our_organization(self):
        self.refused("repository must be in",
                     lambda s: entry_by_id(s, "layered-blocks").update(repository="someone/layered-blocks"))

    def test_moving_tag(self):
        self.refused("bad tag", lambda s: entry_by_id(s, "layered-blocks").update(tag="latest"))

    def test_short_hash(self):
        self.refused("bad sha256", lambda s: entry_by_id(s, "layered-blocks").update(sha256="abc"))

    def test_filename_with_a_path(self):
        self.refused("plain .jar name",
                     lambda s: entry_by_id(s, "layered-blocks").update(filename="../saves/x.jar"))

    def test_third_party_file_from_another_address(self):
        self.refused("cdn.modrinth.com",
                     lambda s: entry_by_id(s, "flowing-fluids").update(url="https://example.com/a.jar"))

    def test_unknown_field(self):
        self.refused("unknown", lambda s: entry_by_id(s, "layered-blocks").update(note="x"))

    def test_same_mod_twice(self):
        self.refused("repeated id",
                     lambda s: s["github"].append(copy.deepcopy(entry_by_id(s, "layered-blocks"))))


class UpstreamRecords(unittest.TestCase):
    def setUp(self):
        self.entry = entry_by_id(COMMITTED, "layered-blocks")
        self.release = {
            "tag_name": self.entry["tag"], "draft": False, "prerelease": False,
            "assets": [{"name": self.entry["filename"], "digest": f"sha256:{self.entry['sha256']}",
                        "browser_download_url": suite_tool.github_url(self.entry)}]}
        self.third = entry_by_id(COMMITTED, "flowing-fluids")
        self.version = {
            "id": self.third["version"], "project_id": self.third["project"], "status": "listed",
            "loaders": ["neoforge"], "game_versions": ["1.21.1"], "version_type": "release",
            "files": [{"filename": self.third["filename"], "url": self.third["url"],
                       "hashes": {"sha512": self.third["sha512"]}}]}

    def test_matching_records_pass(self):
        suite_tool.check_github_record(self.entry, self.release, self.entry["commit"])
        suite_tool.check_modrinth_record(self.third, self.version, "1.21.1")

    def test_github_differences_fail(self):
        asset = self.release["assets"][0]
        for change in ({"draft": True}, {"prerelease": True}, {"tag_name": "v9.9.9"}, {"assets": []},
                       {"assets": [{**asset, "digest": "sha256:" + "0" * 64}]},
                       {"assets": [{**asset, "digest": None}]},
                       {"assets": [{**asset, "browser_download_url": "https://example.com/x.jar"}]}):
            with self.subTest(change=change), self.assertRaises(SuiteError):
                suite_tool.check_github_record(self.entry, {**self.release, **change}, self.entry["commit"])

    def test_moved_tag_fails(self):
        with self.assertRaisesRegex(SuiteError, "tag points at"):
            suite_tool.check_github_record(self.entry, self.release, "0" * 40)

    def test_modrinth_differences_fail(self):
        file = self.version["files"][0]
        for change in ({"version_type": "beta"}, {"status": "archived"}, {"loaders": ["fabric"]},
                       {"game_versions": ["1.21.4"]}, {"project_id": "other"}, {"files": []},
                       {"files": [{**file, "hashes": {"sha512": "0" * 128}}]}):
            with self.subTest(change=change), self.assertRaises(SuiteError):
                suite_tool.check_modrinth_record(self.third, {**self.version, **change}, "1.21.1")

    def test_downloaded_file_must_match_its_pin(self):
        with self.assertRaisesRegex(SuiteError, "downloaded file has sha256"):
            suite_tool.check_file(self.entry, b"something else")


class Dependencies(unittest.TestCase):
    def run_check(self, status, notes=()):
        checker = mock.Mock()
        checker.analyze.return_value = (
            [{"owner": "a", "dep": "b", "range": "[1,)", "status": status, "detail": "d"}], list(notes))
        files = {entry["id"]: b"" for entry in suite_tool.entries_for(COMMITTED, "stable")}
        return suite_tool.check_dependencies(COMMITTED, "stable", files, checker)

    def test_satisfied(self):
        self.assertEqual(len(self.run_check("satisfied")), 1)

    def test_anything_else_fails(self):
        for status in ("missing", "out-of-range", "platform-mismatch"):
            with self.subTest(status=status), self.assertRaisesRegex(SuiteError, "dependency problems"):
                self.run_check(status)

    def test_notes_fail(self):
        with self.assertRaises(SuiteError):
            self.run_check("satisfied", ["could not read a jar"])


class ExportedPack(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.suite = copy.deepcopy(COMMITTED)
        files = []
        for number, entry in enumerate(suite_tool.entries_for(self.suite, "stable")):
            data = f"jar {number}".encode()
            (self.directory / entry["filename"]).write_bytes(data)
            hash_format, _ = suite_tool.pinned_hash(entry)
            entry[hash_format] = hashlib.new(hash_format, data).hexdigest()
            files.append({"path": f"mods/{entry['filename']}", "downloads": [suite_tool.file_url(entry)],
                          "hashes": {"sha512": hashlib.sha512(data).hexdigest()}})
        self.index = {"formatVersion": 1, "game": "minecraft", "files": files,
                      "name": suite_tool.pack_name(self.suite, "stable"),
                      "versionId": suite_tool.pack_version(self.suite, "stable"),
                      "dependencies": {"minecraft": "1.21.1",
                                       "neoforge": self.suite["channels"]["stable"]["neoforge"]}}

    def check(self, extra=None):
        path = self.directory / "suite.mrpack"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("modrinth.index.json", json.dumps(self.index))
            for name in extra or ():
                archive.writestr(name, b"x")
        suite_tool.check_mrpack(self.suite, "stable", path, self.directory)

    def test_references_only(self):
        self.check()

    def test_bundled_jar_or_save_fails(self):
        for name in ("overrides/mods/other.jar", "overrides/saves/World/level.dat"):
            with self.subTest(name=name), self.assertRaisesRegex(SuiteError, "must hold only"):
                self.check([name])

    def test_changed_address_hash_or_mod_list_fails(self):
        original = copy.deepcopy(self.index)
        changes = (lambda i: i["files"][0].update(downloads=["https://example.com/a.jar"]),
                   lambda i: i["files"][0]["hashes"].update(sha512="0" * 128),
                   lambda i: i["files"].pop(),
                   lambda i: i["files"].append(i["files"][0]),
                   lambda i: i["dependencies"].update(neoforge="21.1.1"),
                   lambda i: i.update(name="Sickos"))
        for number, change in enumerate(changes):
            self.index = copy.deepcopy(original)
            change(self.index)
            with self.subTest(change=number), self.assertRaises(SuiteError):
                self.check()


if __name__ == "__main__":
    unittest.main()
