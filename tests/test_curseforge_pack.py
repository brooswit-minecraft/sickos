"""The CurseForge export is the exact roster or nothing."""

import json
import re
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import curseforge_pack  # noqa: E402
import sickos_pack  # noqa: E402
from active_suite import SuiteError  # noqa: E402


class CommittedListingTest(unittest.TestCase):
    def test_every_file_in_the_pack_is_accounted_for(self):
        roster = sickos_pack.load_roster()
        found, missing = curseforge_pack.load_listing(roster)
        self.assertEqual(set(found) | set(missing), {sickos_pack.artifact_key(entry) for entry in sickos_pack.entries(roster)})
        self.assertFalse(set(found) & set(missing))


class ExportTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        shutil.copytree(ROOT / "pack", self.root / "pack")
        shutil.copytree(ROOT / "config", self.root / "config")
        shutil.copy(ROOT / "pack.toml", self.root / "pack.toml")
        self.zip = self.root / "build/pack.zip"

    def edit(self, name, old, new):
        text = (self.root / name).read_text(encoding="utf-8")
        self.assertIn(old, text)
        (self.root / name).write_text(text.replace(old, new, 1), encoding="utf-8")

    def load(self):
        roster = sickos_pack.load_roster(self.root)
        return roster, *curseforge_pack.load_listing(roster, self.root)

    def complete_the_listing(self):
        """Pretend CurseForge has every file, with invented numbers for the missing ones."""
        text = (self.root / "pack/curseforge.toml").read_text(encoding="utf-8")
        roster = sickos_pack.load_roster(self.root)
        found, _ = curseforge_pack.load_listing(roster, self.root)
        split_project = next((v["project"] for k, v in found.items() if k.startswith(sickos_pack.SPLIT_ID + "-")), 999998)
        for number, entry in enumerate(sickos_pack.entries(roster), 1):
            key = sickos_pack.artifact_key(entry)
            project = split_project if entry["id"] == sickos_pack.SPLIT_ID else number
            text = re.sub(rf'\[\[missing\]\]\nid = "{key}"\nreason = ".*"',
                          f'[[file]]\nid = "{key}"\nproject = {project}\nfile = {number}\n'
                          f'filename = "{entry["filename"]}"', text)
        self.assertNotIn("\n[[missing]]", text)
        (self.root / "pack/curseforge.toml").write_text(text, encoding="utf-8")

    def refused(self, reason, action):
        with self.assertRaisesRegex(SuiteError, reason):
            action()

    def test_a_complete_pack_names_every_file_and_holds_no_mod(self):
        self.complete_the_listing()
        roster, found, missing = self.load()
        with mock.patch.object(curseforge_pack, "verify") as verify:
            curseforge_pack.export(roster, found, missing, self.zip, self.root)
        client_keys = {sickos_pack.artifact_key(entry) for entry in sickos_pack.entries(roster, "client")}
        verify.assert_called_once_with(roster, {k: v for k, v in found.items() if k in client_keys})
        with zipfile.ZipFile(self.zip) as archive:
            self.assertEqual(sorted(archive.namelist()), sorted([
                "manifest.json", "modlist.html", *[f"overrides/{name}" for name in sickos_pack.CONFIG_FILES]]))
            for name in sickos_pack.CONFIG_FILES:
                self.assertEqual(archive.read(f"overrides/{name}"), (ROOT / name).read_bytes())
            manifest = json.loads(archive.read("manifest.json"))
        files = manifest.pop("files")
        versions = roster["pack"]["versions"]
        self.assertEqual(manifest, {
            "minecraft": {"version": versions["minecraft"],
                          "modLoaders": [{"id": f"neoforge-{versions['neoforge']}", "primary": True}]},
            "manifestType": "minecraftModpack", "manifestVersion": 1, "name": "Sickos",
            "version": roster["pack"]["version"], "author": "brooswit", "overrides": "overrides"})
        self.assertEqual(len(files), 36 + sum(any(e["id"] == optional for e in sickos_pack.entries(roster, "client")) for optional in (sickos_pack.SPLIT_ID, sickos_pack.OPTIMIZER_ID)))
        self.assertEqual({(item["projectID"], item["fileID"]) for item in files},
                         {(item["project"], item["file"]) for key, item in found.items() if key in client_keys})
        self.assertTrue(all(item["required"] is True for item in files))

    def test_a_missing_file_stops_the_export_and_is_named(self):
        self.complete_the_listing()
        self.edit("pack/curseforge.toml", 'filename = "create-1.21.1', 'filename = "create-1.20.1')
        self.zip.parent.mkdir()
        self.zip.write_bytes(b"an older export")
        roster, found, missing = self.load()
        self.refused(r"1 of its files aren't on CurseForge:\n  Create: create-1\.21\.1.*looked up for create-1\.20\.1",
                     lambda: curseforge_pack.export(roster, found, missing, self.zip, self.root))
        self.assertFalse(self.zip.exists())

    def test_a_new_pin_needs_no_edit_here_and_is_missing_until_looked_up(self):
        for complete in (False, True):
            if complete:
                self.complete_the_listing()
            entry = next(entry for entry in sickos_pack.load_roster(self.root)["github"]
                         if entry["id"] == "dynamic-immersive-vehicles")
            self.edit("pack/roster.toml", entry["filename"], f"vehicles-{complete}.jar")
            roster, _found, missing = self.load()
            self.assertIn(f"vehicles-{complete}.jar: ", curseforge_pack.missing_lines(roster, missing))

    def test_wrong_bytes_or_another_file_stop_the_export(self):
        self.complete_the_listing()
        roster, found, missing = self.load()
        export = lambda: curseforge_pack.export(roster, found, missing, self.zip, self.root)  # noqa: E731
        with mock.patch.object(sickos_pack, "curseforge_file", sickos_pack.curseforge_url), \
                mock.patch.object(curseforge_pack, "fetch", return_value=b"another file"):
            self.refused("create: downloaded file has sha512", export)
        with mock.patch.object(sickos_pack, "curseforge_file", return_value="https://example.com/other.jar"):
            self.refused("create: CurseForge gives https://example.com/other.jar", export)
        self.assertFalse(self.zip.exists())

    def test_verified_store_basename_alias_does_not_change_canonical_identity(self):
        roster, found, missing = self.load()
        entry = next(e for e in sickos_pack.entries(roster) if e["id"] == "eminus")
        item = found["eminus"]
        self.assertEqual(item["filename"], entry["filename"])
        address = sickos_pack.curseforge_url({**item, "filename": item["download-filename"]})
        with mock.patch.object(sickos_pack, "curseforge_file", return_value=address), \
                mock.patch.object(curseforge_pack, "fetch", return_value=b"wrong bytes"), \
                mock.patch.object(curseforge_pack, "check_file", wraps=curseforge_pack.check_file) as check:
            self.refused("eminus: downloaded file has sha512", lambda: curseforge_pack.verify_file(entry, item))
            check.assert_called_once_with(entry, b"wrong bytes")
        with mock.patch.object(sickos_pack, "curseforge_file", return_value="https://example.com/other.jar"):
            self.refused("CurseForge gives", lambda: curseforge_pack.verify_file(entry, item))
        self.edit("pack/curseforge.toml", 'download-filename = "eminus-0.12.1-mc1.21.1.jar"',
                  'download-filename = "../unrelated.jar"')
        self.refused("invalid CurseForge-only download basename", self.load)

    def test_the_listing_must_match_the_roster(self):
        with self.subTest("a mod left out"):
            self.edit("pack/curseforge.toml", 'id = "sable"', 'id = "quark"')
            self.refused(r"differ: \['quark', 'sable'\]", self.load)
            self.edit("pack/curseforge.toml", 'id = "quark"', 'id = "sable"')
        with self.subTest("a mod listed twice"):
            self.edit("pack/curseforge.toml", 'id = "sable"', 'id = "create"')
            self.refused("listed twice", self.load)
            self.edit("pack/curseforge.toml", 'id = "create"\nproject = 1312371', 'id = "sable"\nproject = 1312371')
        with self.subTest("another file than the roster's own CurseForge pin"):
            self.edit("pack/curseforge.toml", "file = 7933734", "file = 7933735")
            self.refused("roster.toml has another file", self.load)


if __name__ == "__main__":
    unittest.main()
