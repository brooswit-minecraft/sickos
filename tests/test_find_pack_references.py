import gzip
import hashlib
import importlib.util
import io
import json
import struct
import tempfile
import tomllib
import unittest
import unittest.mock
import zlib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("find_pack_references", ROOT / "scripts/find_pack_references.py")
references = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(references)


def text(value):
    data = value.encode()
    return struct.pack(">H", len(data)) + data


def body(value):
    if isinstance(value, dict):
        return b"".join(bytes([kind(item)]) + text(name) + body(item) for name, item in value.items()) + b"\0"
    if isinstance(value, list):
        inner = kind(value[0]) if value else 0
        return bytes([inner]) + struct.pack(">i", len(value)) + b"".join(map(body, value))
    if isinstance(value, bytes):
        return struct.pack(">i", len(value)) + value
    if isinstance(value, float):
        return struct.pack(">d", value)
    return struct.pack(">i", value) if isinstance(value, int) else text(value)


def kind(value):
    return {dict: 10, list: 9, bytes: 7, float: 6, int: 3, str: 8}[type(value)]


def nbt(value):
    return b"\x0a" + text("") + body(value)


def region(chunk, compression=2):
    """A region file with one chunk in its first slot."""
    packed = zlib.compress(nbt(chunk)) if compression == 2 else nbt(chunk)
    payload = struct.pack(">I", len(packed) + 1) + bytes([compression]) + packed
    return ((2).to_bytes(3, "big") + b"\x01").ljust(8192, b"\0") + payload.ljust(4096, b"\0")


def sable(entry, sector, slot=33, outside=False):
    """One of Sable's files with one entry, the way Sable 2.0.7 writes it."""
    packed = b"" if outside else gzip.compress(nbt(entry))
    payload = struct.pack(">I", len(packed) + 1) + (b"\x10" if outside else b"\0") + packed
    rooms = -(-len(payload) // sector)
    span = struct.pack(">I", 4096 // sector << 8 | rooms)
    return (b"\0" * 4 * slot + span).ljust(4096, b"\0") + payload.ljust(rooms * sector, b"\0")


CHEST = {"id": "minecraft:chest", "x": 1, "y": 64, "z": -3, "Items": [
    {"id": "mts:mtsofficialpack.wrench", "count": 1},
    {"id": "minecraft:shulker_box", "count": 1, "components": {"minecraft:container": [
        {"item": {"id": "mts:unucivil.turtle", "count": 1}}]}}]}
CAR = {"id": "mts:builder_existing", "Pos": [8.0, 70.0, 9.0], "packID": "iv_tcp_v3_civil",
       "systemName": "sedan", "part_0": {"packID": "mtsofficialpack", "systemName": "engine"}}


class FindPackReferences(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.world = Path(folder.name) / "world"
        (self.world / "region").mkdir(parents=True)
        self.save("level.dat", {"Data": {"LevelName": "test"}})

    def save(self, name, value):
        path = self.world / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(gzip.compress(nbt(value)))

    def run_main(self, *extra):
        output = io.StringIO()
        with redirect_stdout(output):
            code = references.main([str(self.world), *extra])
        return code, output.getvalue()

    def test_finds_nested_items_placed_vehicles_and_players_but_not_the_official_pack(self):
        (self.world / "region/r.0.0.mca").write_bytes(region({"block_entities": [CHEST]}))
        (self.world / "entities").mkdir()
        (self.world / "entities/r.0.0.mca").write_bytes(region({"Entities": [CAR], "pad": b"\1\2\3"}))
        self.save("playerdata/a.dat", {"Inventory": [{"id": "mts:belroftmotors.key", "count": 1}]})
        found = references.scan(self.world)["found"]
        self.assertEqual({(row["where"], row["text"]) for row in found}, {
            ("region", "mts:unucivil.turtle"), ("entities", "iv_tcp_v3_civil"),
            ("playerdata/a.dat", "mts:belroftmotors.key")})
        self.assertEqual([row["places"] for row in found if row["where"] == "entities"], [[(8, 70, 9)]])
        self.assertEqual({row["kind"] for row in found}, {"item", "vehicle"})
        self.assertEqual(self.run_main()[0], 3)

    def test_moving_structures_that_sable_saves_are_read_too(self):
        folder = self.world / "sublevels"
        (folder / "r.0.0.0.s").mkdir(parents=True)
        (folder / "r.0.0.slvlr").write_bytes(sable({"pointers": b"\1\2"}, 128))
        (folder / "r.1.0.slvlr").write_bytes(b"\0" * 4096)
        self.assertEqual(self.run_main()[0], 0)
        (folder / "r.0.0.0.slvls").write_bytes(sable({"plot": {"block_entities": [CHEST]}}, 4096))
        result = references.scan(self.world)
        self.assertEqual([(row["where"], row["text"]) for row in result["found"]], [("sublevels", "mts:unucivil.turtle")])
        self.assertEqual((result["read"]["Sable files"], result["read"]["Sable entries"], result["unread"]), (3, 2, []))
        (folder / "r.0.0.0.slvls").write_bytes(sable(None, 4096, outside=True))
        self.assertEqual(self.run_main()[0], 2)  # its own file is missing
        self.save("sublevels/r.0.0.0.s/33.slvl", {"plot": {"block_entities": [CHEST]}})
        self.assertEqual(self.run_main()[0], 3)
        whole = sable({"a": "b"}, 128)
        for data in (whole[:4000], whole[:4096], whole[:4110], whole[:4100] + b"\1" + whole[4101:],
                     whole[:132] + b"\0\0\1\1" + whole[136:]):
            (folder / "r.0.0.slvlr").write_bytes(data)
            self.assertEqual(self.run_main()[0], 2)

    def test_an_official_pack_world_is_clean_and_look_alike_names_do_not_count(self):
        self.save("data/other.dat", {"a": "mts:mtsofficialpack.wrench", "b": "belroftmotorsport",
                                     "c": "my_iv_tpp", "d": "the unuparts are gone"})
        self.assertEqual(self.run_main()[0], 0)

    def test_an_unreadable_chunk_is_never_reported_as_clean(self):
        (self.world / "region/r.0.0.mca").write_bytes(region({"block_entities": [CHEST]}, compression=4))
        code, output = self.run_main()
        self.assertEqual(code, 2)
        self.assertIn("NOT READ region/r.0.0.mca, chunk 0,0", output)

    def test_anything_it_does_not_understand_counts_as_not_read(self):
        whole = region({"block_entities": [CHEST]})
        for name, data in {"region/r.0.0.mca": whole[:4096], "region/c.9.9.mcc": b"x", "data/a.sqlite": b"SQL\0x",
                           "data/b.dat": b"", "data/c.dat": nbt({"a": "b"}) + b"more", "data/d.json": b"{",
                           "region/r.1.0.mca": whole[:8192] + b"\0" * 100}.items():
            with self.subTest(name):
                path = self.world / name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(data)
                self.assertEqual(self.run_main()[0], 2)
                path.unlink()
        (self.world / "elsewhere").symlink_to(self.world.parent)
        self.assertEqual(self.run_main()[0], 2)

    def test_a_torn_region_file_is_never_clean(self):
        whole = region({"a": "nothing of the packs"})
        path = self.world / "region/r.0.0.mca"
        path.write_bytes(whole)
        self.assertEqual(self.run_main()[0], 0)
        entry = lambda sector, count: sector.to_bytes(3, "big") + bytes([count]) + whole[4:]
        length = lambda n: whole[:8192] + struct.pack(">I", n) + whole[8196:]
        stored = int.from_bytes(whole[8192:8196], "big")
        second = lambda sector, count: whole[:4] + sector.to_bytes(3, "big") + bytes([count]) + whole[8:]
        wide = whole[:3] + b"\2" + whole[4:] + b"\0" * 4096  # one chunk with room to spare
        for name, data in {
            "four zero bytes": b"\0" * 4, "half a header": whole[:4096], "no chunk after the header": whole[:8192],
            "the chunk's body cut short": whole[:8192 + 4 + stored - 1], "a header of zeros before data": b"\0" * 8192 + whole[8192:],
            "a chunk inside the header": entry(1, 1), "a chunk past the end": entry(9, 1), "a chunk without room": entry(2, 0),
            "a length of zero": length(0), "a length past its room": length(4093), "a length too short": length(stored - 9),
            "two chunks in one place": second(2, 1), "a last sector cut to its data": whole[:8192 + 4 + stored],
            "a last sector one byte short": whole[:-1], "a first sector without a count": second(3, 0), "a count without a first sector": second(0, 1),
            "a place partly past the end": entry(2, 2), "places that overlap in one sector": wide[:4] + b"\0\0\3\1" + wide[8:],
        }.items():
            with self.subTest(name):
                path.write_bytes(data)
                code, output = self.run_main()
                self.assertEqual(code, 2)
                self.assertIn("NOT READ region/r.0.0.mca", output)

    def test_chunks_that_share_a_place_are_both_not_read(self):
        whole = region({"a": "nothing of the packs"})
        (self.world / "region/r.0.0.mca").write_bytes(whole[:4] + whole[:4] + whole[8:])
        result = references.scan(self.world)
        self.assertEqual((len(result["unread"]), result["read"].get("chunks", 0)), (2, 0))

    def test_a_whole_region_file_with_a_gap_a_cleared_chunk_and_neighbors_is_read(self):
        one = region({"a": "nothing of the packs"})
        chunk = one[8192:]
        header = bytearray(8192)
        header[0:4], header[4:8], header[12:16] = b"\0\0\2\1", b"\0\0\4\1", b"\0\0\5\2"  # sector 3 is free
        header[4096 + 8:4096 + 12] = b"\1\2\3\4"  # the time of a chunk the game cleared
        (self.world / "region/r.0.0.mca").write_bytes(bytes(header) + chunk + b"\7" * 4096 + chunk + chunk + b"\0" * 4096)
        (self.world / "region/r.0.1.mca").write_bytes(bytes(4096 + 8) + b"\1\2\3\4" + bytes(4084))
        result = references.scan(self.world)
        self.assertEqual((result["unread"], result["read"]["chunks"]), ([], 3))

    def test_a_torn_table_of_a_moving_structures_file_is_never_clean(self):
        folder = self.world / "sublevels"
        folder.mkdir()
        for name, sector in (("r.0.0.slvlr", 128), ("r.0.0.0.slvls", 4096)):
            whole = sable({"a": "nothing of the packs"}, sector, slot=0)
            first = whole[:4]
            (folder / name).write_bytes(whole)
            self.assertEqual(self.run_main()[0], 0)
            for what, data in {
                "two entries in one place": first + first + whole[8:], "a last sector cut short": whole[:-1],
                "a count without a first sector": first + b"\0\0\0\1" + whole[8:],
                "a first sector without a count": first + b"\0\0\x40\0" + whole[8:],
                "a place partly past the end": first[:3] + bytes([first[3] + 1]) + whole[4:],
                "an empty header before data": b"\0" * 4096 + whole[4096:], "half a header": whole[:2048],
            }.items():
                with self.subTest(what, file=name):
                    (folder / name).write_bytes(data)
                    code, output = self.run_main()
                    self.assertEqual(code, 2)
                    self.assertIn(f"NOT READ sublevels/{name}", output)
            (folder / name).unlink()

    def test_a_region_file_without_a_byte_is_counted_apart(self):
        (self.world / "region/r.0.0.mca").write_bytes(b"")
        self.assertEqual(references.scan(self.world)["read"]["empty region files"], 1)

    def test_one_broken_chunk_does_not_hide_what_the_others_hold(self):
        (self.world / "region/r.0.0.mca").write_bytes(region({"block_entities": [CHEST]}))
        data = bytearray((self.world / "region/r.0.0.mca").read_bytes())
        data[4:8] = (9999).to_bytes(3, "big") + b"\1"
        (self.world / "region/r.0.0.mca").write_bytes(data)
        result = references.scan(self.world)
        self.assertEqual((len(result["found"]), len(result["unread"])), (1, 1))

    def test_a_world_that_changes_meanwhile_is_not_clean(self):
        (self.world / "notes.txt").write_text("unuparts-extra is no pack")
        with unittest.mock.patch.object(references, "text_matcher") as text_matcher:
            text_matcher.return_value.finditer = lambda text: self.save("data/new.dat", {"a": "b"}) or []
            result = references.scan(self.world)
        self.assertIn("changed while it was being read", result["unread"][0])

    def test_text_files_are_searched_too(self):
        (self.world / "serverconfig").mkdir()
        (self.world / "serverconfig/a.toml").write_text('item = "mts:unuparts.wheel"\nother = "unuparts-extra"\n')
        found = references.scan(self.world)["found"]
        self.assertEqual([(row["text"], row["count"]) for row in found], [("mts:unuparts.wheel", 1)])

    def test_the_installed_list_and_statistics_are_kept_apart(self):
        self.trial_world()
        (self.world / "stats").mkdir()
        (self.world / "stats/a.json").write_text(json.dumps({"stats": {"minecraft:used": {"mts:unucivil.turtle": 3}}}))
        result = references.scan(self.world)
        self.assertEqual((result["found"], result["statistics"]), ([], 1))
        self.assertEqual(result["installed"], sorted(references.LEAVING))
        self.save("level.dat", {"Data": {"Player": {"Inventory": [{"id": "mts:unucivil.turtle"}]}}})
        self.assertEqual(len(references.scan(self.world)["found"]), 1)

    def trial_world(self):
        self.save("level.dat", {"Data": {"LevelName": "test"}, "fml": {
            "LoadingModList": [{"ModId": name} for name in (*references.LEAVING, "mts")]}})
        (self.world / "region/r.0.0.mca").write_bytes(region({"block_entities": []}))

    def test_only_a_clean_and_complete_result_of_a_trial_world_lets_the_packs_leave(self):
        self.trial_world()
        clean = references.scan(self.world)
        self.assertIsNone(references.refusal(json.loads(json.dumps(clean))))
        for change, reason in ((dict(found=[{}]), "still holds"), (dict(unread=["x"]), "could not be read"),
                               (dict(packs=["unucivil"]), "exactly the five"), (dict(installed=[]), "never ran"),
                               (dict(read={}), "which world"), (dict(world=""), "which world"), (dict(format=0), "not a result")):
            self.assertIn(reason, references.refusal({**clean, **change}))
        for key in clean.keys() - {"checked", "statistics"}:
            self.assertIsNotNone(references.refusal({name: value for name, value in clean.items() if name != key}), key)
        self.assertIsNotNone(references.refusal([]))

    def test_other_packs_can_be_named(self):
        self.save("data/other.dat", {"a": "mts:mtsofficialpack.wrench"})
        self.assertEqual(self.run_main("--pack", "mtsofficialpack")[0], 3)

    def test_leaves_the_world_alone_and_refuses_to_write_into_it(self):
        (self.world / "region/r.0.0.mca").write_bytes(region({"block_entities": [CHEST]}))

        def state():
            return {path: hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
                    for path in self.world.rglob("*")}
        before = state()
        self.run_main("--json", str(self.world.parent / "result.json"))
        self.assertEqual(state(), before)
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            references.main([str(self.world), "--json", str(self.world / "result.json")])

    def test_the_default_list_is_exactly_the_five_trial_files(self):
        roster = tomllib.loads((ROOT / "pack/roster.toml").read_text(encoding="utf-8"))
        trial = {"unu-civilian-pack", "unu-parts-pack", "trin-civil-pack", "trin-part-pack", "belroft-transport-empire"}
        pinned = {mod for source in roster.values() if isinstance(source, list) for entry in source
                  if isinstance(entry, dict) and entry.get("id") in trial for mod in entry["mods"]}
        if pinned:  # nothing to compare with once the five have left the roster
            self.assertEqual(set(references.LEAVING), pinned)


if __name__ == "__main__":
    unittest.main()
