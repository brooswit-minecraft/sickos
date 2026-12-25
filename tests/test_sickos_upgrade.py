"""The parts of the stable-world check that need no server."""
import collections
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import prove_sickos_upgrade as upgrade  # noqa: E402
from active_suite import SuiteError  # noqa: E402


class FakeServer:
    def __init__(self, blocks):
        self.blocks = blocks

    def block(self, position, block):
        return self.blocks.get(position) == block


class UpgradeTest(unittest.TestCase):
    def test_counts_only_modded_blocks_over_all_heights(self):
        blocks = {0: collections.Counter({"minecraft:stone": 9, "create:shaft": 2}),
                  5: collections.Counter({"create:shaft": 3})}
        self.assertEqual({"create:shaft": 5}, upgrade.modded(blocks))

    def test_a_common_block_that_vanished_is_reported(self):
        before = {"mod:common": upgrade.COMMON, "mod:kept": 50, "mod:rare": upgrade.COMMON - 1}
        self.assertEqual(["mod:common"], upgrade.lost_blocks(before, {"mod:kept": 1}))
        self.assertEqual([], upgrade.lost_blocks(before, {"mod:kept": 1, "mod:common": 1}))

    def test_a_missing_test_block_fails(self):
        blocks = dict(upgrade.STABLE_BLOCKS)
        upgrade.require_blocks(FakeServer(blocks), upgrade.STABLE_BLOCKS, "now")
        for position in blocks:
            with self.subTest(position=position), self.assertRaisesRegex(SuiteError, position):
                upgrade.require_blocks(FakeServer({**blocks, position: "minecraft:air"}),
                                       upgrade.STABLE_BLOCKS, "now")

    def test_refuses_a_missing_stable_world_and_a_used_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            stable, work = Path(folder) / "stable", Path(folder) / "work"
            stable.mkdir()
            with self.assertRaisesRegex(SuiteError, "no finished world"):
                upgrade.prove({}, stable, work, None, None)
            work.mkdir()
            with self.assertRaisesRegex(SuiteError, "already exists"):
                upgrade.prove({}, stable, work, None, None)

    def test_the_stable_script_places_the_blocks_this_one_expects(self):
        source = (ROOT / "scripts/prove_sickos_world.py").read_text()
        for position, block in upgrade.STABLE_BLOCKS:
            if "layered_dirt[layers=3" in block:
                block = "dynamicterrain:layered_dirt[layers={layers},anchor=floor]"
            self.assertIn(f"setblock {position} {block}", source)


if __name__ == "__main__":
    unittest.main()
