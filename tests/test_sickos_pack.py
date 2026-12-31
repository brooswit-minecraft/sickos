"""The root pack is exactly John's list, and the checks notice when it isn't."""

import contextlib
import hashlib
import json
import re
import shutil
import sys
import tempfile
import tomllib
import unittest
import unittest.mock
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sickos_pack  # noqa: E402
from mod_eligibility import discover_eligible_pins, discover_github_pins  # noqa: E402
from prove_sickos_world import read_nbt  # noqa: E402

# Mods John left out, however they might come back: as a pin, a file or a jar
# inside another jar.
EXCLUDED = re.compile(
    "aeronautics|simulated|yungs?|alexs|iceandfire|ice-and-fire|naturalist|ribbits|immersive-?_?caves"
    "|dynamic-?_?population|isometric|battle-?_?axe|skateboard|whip|serene|quark|zeta|supplementaries|moonlight"
    "|biomes-?_?o|terralith|tectonic|lithostitched|terrablender|dungeon|structory|farmers-?_?delight"
    "|dynamic-?_?vehicles|dynamic-terrain|citadel|geckolib")


class CommittedPackTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.roster = sickos_pack.load_roster()
        cls.pins = {path.name.removesuffix(".pw.toml"): tomllib.loads(path.read_text(encoding="utf-8"))
                    for path in (ROOT / "mods").glob("*.pw.toml")}

    def test_every_committed_file_matches_the_roster(self):
        sickos_pack.check()

    def test_the_pack_is_johns_34_mods_and_their_libraries(self):
        self.assertEqual(len(sickos_pack.ALLOWED), 34)
        libraries = {entry["id"] for entry in self.roster["library"]}
        self.assertEqual(libraries, {"architectury-api", "balm"})
        base = [entry for entry in sickos_pack.entries(self.roster) if entry["id"] not in {sickos_pack.SPLIT_ID, sickos_pack.OPTIMIZER_ID}]
        self.assertEqual({entry["id"] for entry in base}, sickos_pack.ALLOWED | libraries)
        self.assertEqual(set(self.pins), {sickos_pack.artifact_key(e) for e in sickos_pack.entries(self.roster)})
        for side, count in (("client", 36), ("server", 30)):
            self.assertEqual(sum(side in sickos_pack.entry_sides(e) for e in base), count)

    def test_native_lod_stack_is_client_only(self):
        for name in ("eminus", "sodium"):
            self.assertEqual(self.pins[name]["side"], "client")
        self.assertNotIn("distant-horizons", self.pins)
        self.assertNotIn("roxy", self.pins)
        self.assertNotIn("forgified-fabric-api", self.pins)

    def test_no_excluded_mod_is_pinned_or_packed_inside_another(self):
        for entry in sickos_pack.entries(self.roster):
            self.assertTrue(entry["mods"], entry["id"])
            for name in (entry["id"], entry["name"].lower(), entry["filename"].lower(),
                         *entry["mods"], *entry["bundled"]):
                self.assertNotRegex(name, EXCLUDED)

    def test_curseforge_files_are_v29_and_belroft_on_both_sides(self):
        entry, belroft = self.roster["curseforge"]
        self.assertEqual((belroft["id"], belroft["project"], belroft["file"], belroft["release"], belroft["side"]),
                         ("belroft-transport-empire", 1618243, 10531943, "20", "both"))
        self.assertEqual((entry["id"], entry["project"], entry["file"], entry["release"], entry["side"]),
                         ("mts-official-content-pack", 292217, 7933734, "29", "both"))
        vehicles = next(entry for entry in self.roster["modrinth"] if entry["id"] == "immersive-vehicles")
        self.assertEqual(vehicles["release"], "24.0.0")

    def test_staging_vehicle_trial_has_exact_publisher_versions_on_both_sides(self):
        expected = {"unu-civilian-pack": "tWszcXdq", "unu-parts-pack": "5ikXrJTW",
                    "trin-civil-pack": "VIkviytB", "trin-part-pack": "nhdHr4ff"}
        for entry in sickos_pack.entries(self.roster):
            if entry["id"] in expected:
                self.assertEqual((entry["version"], entry["side"]), (expected[entry["id"]], "both"))
                self.assertEqual(self.pins[entry["id"]]["filename"], entry["filename"])
        # Publisher UNU basenames contain literal square brackets. They are
        # permitted without admitting path separators or traversal.
        for invalid in ("../UNU.jar", "UNU/other.jar", "UNU\\other.jar"):
            roster = sickos_pack.load_roster()
            entry = next(e for e in roster["modrinth"] if e["id"] == "unu-parts-pack")
            entry["filename"] = invalid
            with self.assertRaisesRegex(sickos_pack.SuiteError, "plain .jar name"):
                sickos_pack.validate(roster)

    def test_no_jar_is_committed(self):
        for folder in ("mods", "pack", *sickos_pack.CONFIG_FOLDERS):
            self.assertEqual(list((ROOT / folder).rglob("*.jar")), [])

    def test_client_only_mods_stay_off_the_server(self):
        client = {name for name, pin in self.pins.items() if pin["side"] == "client"}
        extra = {f"{sickos_pack.SPLIT_ID}-client"} if any(e["id"] == sickos_pack.SPLIT_ID for e in sickos_pack.entries(self.roster)) else set()
        if any(e["id"] == sickos_pack.OPTIMIZER_ID for e in sickos_pack.entries(self.roster)):
            extra.add(sickos_pack.OPTIMIZER_ID)
        self.assertEqual(client, sickos_pack.CLIENT_ONLY | {"balm"} | extra)
        server = json.loads((ROOT / "pack/server-manifest.json").read_text(encoding="utf-8"))
        everyone = json.loads((ROOT / "pack/client-manifest.json").read_text(encoding="utf-8"))
        for side, actual in (("client", everyone), ("server", server)):
            expected = sickos_pack.entries(self.roster, side)
            self.assertEqual(len(actual["mods"]), len(expected))
            self.assertEqual({(mod["id"], mod["file"]) for mod in actual["mods"]},
                             {(e["id"], f"mods/{e['filename']}") for e in expected})

    def test_the_automatic_updaters_have_nothing_to_move(self):
        self.assertEqual([name for name, pin in self.pins.items() if "update" in pin], [])
        self.assertEqual(discover_eligible_pins(ROOT)[0], [])
        self.assertEqual(discover_github_pins(ROOT), [])

    def test_versions(self):
        versions = self.roster["pack"]["versions"]
        self.assertEqual(versions["minecraft"], "1.21.1")
        self.assertGreaterEqual([int(part) for part in versions["neoforge"].split(".")], [21, 1, 265])
        prereleases = {entry["id"] for entry in self.roster["github"] if entry["prerelease"]}
        self.assertEqual(prereleases - {sickos_pack.SPLIT_ID, sickos_pack.OPTIMIZER_ID},
                         {"dynamic-atmosphere", "dynamic-immersive-vehicles", "dynamic-contracts"})

    def test_cloud_defaults_only_seed_the_requested_settings(self):
        self.assertEqual((ROOT / "config/defaultoptions/options.txt").read_text(),
                         'version:3955\nrenderClouds:"false"\n')
        settings = json.loads((ROOT / "config/defaultoptions/extra/config/eminus.json").read_text())
        self.assertEqual(settings, {"far_render_cells": 1, "worker_threads": 2, "lod_quality": "low", "detail_distance": "minimal", "fog": True, "fade": True})
        for side in ("client", "server"):
            manifest = json.loads((ROOT / f"pack/{side}-manifest.json").read_text())
            self.assertEqual({entry["file"] for entry in manifest["config"]}, set(sickos_pack.CONFIG_FILES))
        index = tomllib.loads((ROOT / "index.toml").read_text())
        self.assertTrue(all(entry.get("preserve") for entry in index["files"]
                            if entry["file"] in sickos_pack.CONFIG_FILES))

    def test_no_server_list_and_no_world(self):
        for folder in (*sickos_pack.CONFIG_FOLDERS, "pack", "mods"):
            for path in (ROOT / folder).rglob("*"):
                if path.relative_to(ROOT).as_posix() == "config/defaultoptions/options.txt":
                    continue  # first-run template, never the live options.txt
                self.assertNotIn(path.name, ("servers.dat", "level.dat", "options.txt"))
        for name in ("saves", "world"):
            self.assertFalse((ROOT / name).exists())


class ReleaseSnapshotTest(unittest.TestCase):
    def setUp(self):
        self.roster = sickos_pack.load_roster()
        self.entry = next(e for e in self.roster["github"] if e["id"] == "dynamic-contracts")
        self.snapshot = self.entry[sickos_pack.SNAPSHOT_FIELD]
        self.url = sickos_pack.file_url(self.entry)
        self.jar_bytes = b"test jar bytes"
        self.entry["sha256"] = hashlib.sha256(self.jar_bytes).hexdigest()
        self.commit = {"sha": self.entry["commit"], "commit": {"tree": {"sha": self.snapshot["source-tree"]}}}
        self.receipt = {"schema": 1, "filename": self.entry["filename"], "prerelease": True,
                        "public_release_tag": self.entry["tag"], "public_snapshot_commit": self.entry["commit"],
                        "sha256": self.entry["sha256"], "size": len(self.jar_bytes),
                        "original_source_repository_id": self.snapshot["source-repository-id"],
                        "source_commit": self.snapshot["source-commit"], "source_tree": self.snapshot["source-tree"],
                        "source_release_id": self.snapshot["source-release-id"],
                        "source_asset_id": self.snapshot["source-asset-id"], "source_tag": self.entry["tag"]}
        self.jar = {"name": self.entry["filename"], "browser_download_url": self.url,
                    "digest": "sha256:" + self.entry["sha256"], "size": len(self.jar_bytes)}
        self.sidecar = {"name": self.entry["filename"] + ".provenance.json",
                        "browser_download_url": self.url + ".provenance.json"}
        self.release = {"tag_name": self.entry["tag"], "draft": False, "prerelease": True,
                        "assets": [self.jar, self.sidecar]}
        self.pin_receipt()

    def pin_receipt(self):
        self.raw = json.dumps(self.receipt).encode()
        digest = hashlib.sha256(self.raw).hexdigest()
        self.snapshot["provenance-sha256"] = digest
        self.sidecar["digest"] = "sha256:" + digest

    def verify(self):
        with unittest.mock.patch.object(sickos_pack.suite_tool, "fetch", return_value=self.raw) as fetch:
            sickos_pack.check_release_snapshot(self.entry, self.release, self.commit)
            fetch.assert_called_once_with(self.url + ".provenance.json")

    def test_exact_snapshot_works_through_existing_fetch_entry(self):
        with (unittest.mock.patch.object(sickos_pack.suite_tool, "github_api", side_effect=[self.release, self.commit]) as api,
              unittest.mock.patch.object(sickos_pack.github_release_identity, "resolve_tag_source_sha", return_value=self.entry["commit"]) as ref,
              unittest.mock.patch.object(sickos_pack.suite_tool, "fetch", side_effect=[self.raw, self.jar_bytes]) as fetch):
            self.assertEqual(sickos_pack.fetch_entry(self.entry, "1.21.1"), self.jar_bytes)
            self.assertEqual([call.args[0] for call in api.call_args_list], [
                "repos/" + self.entry["repository"] + "/releases/tags/" + self.entry["tag"],
                "repos/" + self.entry["repository"] + "/commits/" + self.entry["commit"]])
            self.assertEqual(ref.call_args.args, (self.entry["repository"], self.entry["tag"]))
            self.assertEqual([call.args[0] for call in fetch.call_args_list], [self.url + ".provenance.json", self.url])

    def test_moved_public_tag_rejected_before_download(self):
        with (unittest.mock.patch.object(sickos_pack.suite_tool, "github_api", return_value=self.release) as api,
              unittest.mock.patch.object(sickos_pack.github_release_identity, "resolve_tag_source_sha", return_value="0" * 40),
              unittest.mock.patch.object(sickos_pack.suite_tool, "fetch") as fetch):
            with self.assertRaisesRegex(sickos_pack.SuiteError, "public snapshot tag points at"):
                sickos_pack.fetch_entry(self.entry, "1.21.1")
            api.assert_called_once()
            fetch.assert_not_called()

    def test_public_tree_must_match_original_tree(self):
        self.commit["commit"]["tree"]["sha"] = "0" * 40
        with self.assertRaisesRegex(sickos_pack.SuiteError, "snapshot tree differs"):
            self.verify()

    def test_sidecar_must_be_pinned_on_canonical_release_and_download_match(self):
        self.release["assets"] = [self.jar]
        with self.assertRaisesRegex(sickos_pack.SuiteError, "expected one provenance sidecar"):
            self.verify()
        self.release["assets"].append(self.sidecar)
        self.sidecar["browser_download_url"] = "https://example.com/provenance.json"
        with self.assertRaisesRegex(sickos_pack.SuiteError, "not on the canonical release"):
            self.verify()
        self.sidecar["browser_download_url"] = self.url + ".provenance.json"
        self.sidecar["digest"] = "sha256:" + "0" * 64
        with self.assertRaisesRegex(sickos_pack.SuiteError, "metadata digest differs"):
            self.verify()
        self.sidecar["digest"] = "sha256:" + self.snapshot["provenance-sha256"]
        self.raw += b"tampered bytes"
        with self.assertRaisesRegex(sickos_pack.SuiteError, "downloaded provenance digest differs"):
            self.verify()

    def test_even_pinned_sidecar_must_match_source_and_public_identity(self):
        for key, wrong in (("source_commit", "0" * 40), ("source_tree", "0" * 40),
                           ("source_asset_id", 1), ("public_snapshot_commit", "0" * 40),
                           ("sha256", "0" * 64), ("size", 0), ("prerelease", 1)):
            with self.subTest(key=key):
                saved = self.receipt[key]
                self.receipt[key] = wrong
                self.pin_receipt()
                with self.assertRaisesRegex(sickos_pack.SuiteError, f"provenance {key} differs"):
                    self.verify()
                self.receipt[key] = saved

    def test_no_unpinned_sidecar_bypass_and_ordinary_release_unchanged(self):
        del self.entry[sickos_pack.SNAPSHOT_FIELD]
        with self.assertRaisesRegex(sickos_pack.SuiteError, "release-snapshot is not pinned"):
            sickos_pack.check_release_snapshot(self.entry, self.release, self.commit)
        self.release["assets"] = [self.jar]
        with unittest.mock.patch.object(sickos_pack.suite_tool, "fetch") as fetch:
            sickos_pack.check_release_snapshot(self.entry, self.release, self.commit)
            fetch.assert_not_called()

    def test_malformed_source_identity_rejected_offline(self):
        self.snapshot["source-repository-id"] = True
        with self.assertRaisesRegex(sickos_pack.SuiteError, "positive id"):
            sickos_pack.validate(self.roster)


class ChecksNoticeTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name in ("mods", "pack", "config"):
            shutil.copytree(ROOT / name, self.root / name)
        for name in ("pack.toml", "index.toml"):
            shutil.copy(ROOT / name, self.root / name)

    def edit(self, name, old, new):
        text = (self.root / name).read_text(encoding="utf-8")
        self.assertIn(old, text)
        (self.root / name).write_text(text.replace(old, new, 1), encoding="utf-8")

    @contextlib.contextmanager
    def refused(self, reason):
        sickos_pack.check(self.root)
        yield
        with self.assertRaisesRegex(sickos_pack.SuiteError, reason):
            sickos_pack.check(self.root)

    def test_an_extra_pin(self):
        with self.refused("mods/quark.pw.toml is not in the roster"):
            shutil.copy(self.root / "mods/create.pw.toml", self.root / "mods/quark.pw.toml")

    def test_a_changed_hash_or_side(self):
        with self.refused("mods/create.pw.toml is missing or differs"):
            self.edit("mods/create.pw.toml", 'hash = "', 'hash = "0')
        self.edit("mods/create.pw.toml", 'hash = "0', 'hash = "')
        with self.refused("mods/eminus.pw.toml is missing or differs"):
            self.edit("mods/eminus.pw.toml", 'side = "client"', 'side = "both"')

    def test_a_mod_that_is_not_on_johns_list(self):
        with self.refused("differs from John's list"):
            self.edit("pack/roster.toml", 'id = "sable"', 'id = "aeronautics"')

    def test_an_unneeded_library(self):
        with self.refused("needed-by must name mods in this pack"):
            self.edit("pack/roster.toml", 'needed-by = ["power-grid"]', "needed-by = []")

    def test_a_client_only_mod_on_the_server(self):
        with self.refused("are client-only"):
            self.edit("pack/roster.toml", 'id = "eminus"\nname = "Eminus"\nside = "client"',
                      'id = "eminus"\nname = "Eminus"\nside = "both"')

    def test_a_download_from_somewhere_else(self):
        with self.refused("own file on cdn.modrinth.com"):
            self.edit("pack/roster.toml", "https://cdn.modrinth.com/", "https://example.com/")

    def test_another_curseforge_file(self):
        with self.refused("own address on mediafilez.forgecdn.net"):
            self.edit("pack/roster.toml", "file = 7933734", "file = 7933735")

    def test_curseforge_serving_another_file(self):
        entry = next(e for e in sickos_pack.load_roster()["curseforge"] if e["id"] == "mts-official-content-pack")
        sickos_pack.check_curseforge_record(entry, entry["url"])
        with self.assertRaisesRegex(sickos_pack.SuiteError, "CurseForge gives"):
            sickos_pack.check_curseforge_record(entry, entry["url"].replace("V29", "V30"))

    def test_a_mod_packed_inside_the_import_file(self):
        mrpack = self.root / "pack.mrpack"
        with zipfile.ZipFile(mrpack, "w") as archive:
            archive.writestr("modrinth.index.json", "{}")
            for name in sickos_pack.CONFIG_FILES:
                archive.write(ROOT / name, f"overrides/{name}")
            archive.writestr("overrides/mods/MTS Official Pack-1.21.1-V29.jar", b"jar")
        with self.assertRaisesRegex(sickos_pack.SuiteError, "unexpected contents.*V29"):
            sickos_pack.check_mrpack(sickos_pack.load_roster(), mrpack, self.root)

    def test_a_leftover_setting(self):
        with self.refused("config/defaultoptions/servers.dat is not one of the pack's settings"):
            (self.root / "config/defaultoptions").mkdir(exist_ok=True)
            (self.root / "config/defaultoptions/servers.dat").write_bytes(b"old")

    def test_a_trial_pack_leaving_before_the_world_was_looked_at(self):
        tool = sickos_pack.find_pack_references
        clean = {"format": tool.FORMAT, "packs": sorted(tool.LEAVING), "installed": sorted(tool.LEAVING),
                 "world": "0" * 64, "read": {"chunks": 1}, "unread": [], "found": []}
        record = self.root / sickos_pack.WORLD_INVENTORY
        record.unlink(missing_ok=True)
        # One more trial pack than the roster has: the same as one that was taken out.
        with unittest.mock.patch.object(sickos_pack, "TRIAL_PACKS", sickos_pack.TRIAL_PACKS | {"a-pack-that-left"}):
            with self.assertRaisesRegex(sickos_pack.SuiteError, "can't leave the pack yet.*is missing"):
                sickos_pack.check(self.root)
            for result, reason in (({**clean, "found": [{"kind": "vehicle"}]}, "still holds something"),
                                   ({**clean, "unread": ["region/r.0.0.mca"]}, "could not be read")):
                record.write_text(json.dumps(result), encoding="utf-8")
                with self.assertRaisesRegex(sickos_pack.SuiteError, reason):
                    sickos_pack.check(self.root)
            record.write_text("{", encoding="utf-8")
            with self.assertRaisesRegex(sickos_pack.SuiteError, "world-inventory.json"):
                sickos_pack.check(self.root)
            record.write_text(json.dumps(clean), encoding="utf-8")
            sickos_pack.check(self.root)

    def test_a_stale_index(self):
        with self.refused("pack.toml has an old hash"):
            with open(self.root / "index.toml", "a", encoding="utf-8") as handle:
                handle.write("\n")


class WorldReaderTest(unittest.TestCase):
    def test_reads_names_and_skips_arrays(self):
        data = (b"\x0a\x00\x00" b"\x08\x00\x06Status\x00\x04full"
                b"\x0c\x00\x01a\x00\x00\x00\x01" + bytes(8) +
                b"\x09\x00\x01l\x01\x00\x00\x00\x02\xfc\x05" b"\x00")
        self.assertEqual(read_nbt(data), {"Status": "full", "a": None, "l": [-4, 5]})


if __name__ == "__main__":
    unittest.main()
