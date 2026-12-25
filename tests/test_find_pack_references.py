import gzip
import hashlib
import importlib.util
import io
import struct
import tempfile
import tomllib
import unittest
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
        self.assertEqual(self.run_main()[0], 3)

    def test_an_official_pack_world_is_clean_and_look_alike_names_do_not_count(self):
        self.save("data/other.dat", {"a": "mts:mtsofficialpack.wrench", "b": "belroftmotorsport",
                                     "c": "my_iv_tpp", "d": "the unuparts are gone"})
        self.assertEqual(self.run_main()[0], 0)

    def test_an_unreadable_chunk_is_never_reported_as_clean(self):
        (self.world / "region/r.0.0.mca").write_bytes(region({"block_entities": [CHEST]}, compression=4))
        code, output = self.run_main()
        self.assertEqual(code, 2)
        self.assertIn("NOT READ region/r.0.0.mca", output)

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
