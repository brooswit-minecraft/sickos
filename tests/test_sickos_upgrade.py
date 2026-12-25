"""The parts of the stable-world check that need no server."""
import collections
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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
    def chunk(self, x, *sections, status="minecraft:full"):
        return {"Status": status, "xPos": x, "zPos": 0, "sections": [
            {"block_states": {"palette": [{"Name": name} for name in names]}} for names in sections]}

    def test_counts_modded_blocks_once_a_section_in_finished_chunks(self):
        world = [self.chunk(0, ["minecraft:stone", "create:shaft", "create:shaft"], ["create:shaft"]),
                 self.chunk(1, ["create:shaft"], status="minecraft:noise")]
        with mock.patch.object(upgrade, "chunks", return_value=world):
            self.assertEqual({(0, 0): {"create:shaft": 2}}, upgrade.modded(None))

    def test_new_land_does_not_hide_a_loss_in_the_old(self):
        old = {(0, 0): collections.Counter({"mod:ore": 40})}
        now = {(0, 0): collections.Counter(), (1, 0): collections.Counter({"mod:ore": 40})}
        self.assertEqual(["mod:ore"], upgrade.lost_blocks(upgrade.total(old, old), upgrade.total(now, old)))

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

    def test_every_new_mod_gets_its_own_place(self):
        places = {upgrade.new_block_position(index) for index in range(8)}
        self.assertEqual(8, len(places))
        self.assertFalse(places & {position for position, _ in upgrade.STABLE_BLOCKS})

    def test_the_stable_release_is_pinned_by_commit(self):
        workflow = (ROOT / ".github/workflows/sickos-pack.yml").read_text()
        self.assertRegex(workflow, r"STABLE_SHA: [0-9a-f]{40}\n")
        self.assertIn('git worktree add --detach build/stable "$STABLE_SHA"', workflow)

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
