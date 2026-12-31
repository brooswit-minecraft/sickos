"""Offline optimizer pin rules. Invented fixture only: no unpublished release is pinned."""
import copy
import hashlib
import json
import sys
import tomllib
import unittest
from unittest import mock
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import sickos_pack as sp

class OptimizerClientTest(unittest.TestCase):
    def setUp(self):
        self.base=sp.load_roster()
        self.base["github"]=[e for e in self.base["github"] if e["id"] != sp.OPTIMIZER_ID]
        self.roster=copy.deepcopy(self.base)
        self.entry=dict(id=sp.OPTIMIZER_ID,name="Sickos Optimize Client",side="client",
                        filename="sickosoptimizeclient-0.0.0-test.jar",mods=[sp.OPTIMIZER_MOD_ID],
                        bundled=[],repository=sp.OPTIMIZER_REPOSITORY,tag="v0.0.0-test",
                        commit="0"*40,prerelease=True,sha256=hashlib.sha256(b"fixture only").hexdigest())
        self.roster["github"].append(self.entry)

    def reject(self, reason):
        with self.assertRaisesRegex(sp.SuiteError, reason):
            sp.validate(self.roster)

    def test_canonical_client_artifact_changes_only_client_projection(self):
        sp.validate(self.base)
        sp.validate(self.roster)
        before=sp.expected_files(self.base,ROOT)
        after=sp.expected_files(self.roster,ROOT)
        self.assertEqual(after["pack/server-manifest.json"],before["pack/server-manifest.json"])
        for path, value in before.items():
            if path.startswith("mods/"):
                self.assertEqual(after[path],value)
        key=f"mods/{sp.OPTIMIZER_ID}.pw.toml"
        self.assertEqual(set(after)-set(before),{key})
        pin=tomllib.loads(after[key])
        self.assertEqual(pin["side"],"client")
        self.assertEqual(pin["download"]["hash"],self.entry["sha256"])
        self.assertEqual([r for r in json.loads(after["pack/client-manifest.json"])["mods"] if r["id"]==sp.OPTIMIZER_ID][0]["file"],
                         "mods/sickosoptimizeclient-0.0.0-test.jar")
        self.assertEqual(len(sp.entries(self.roster,"server")),len(sp.entries(self.base,"server")))
        self.assertEqual(len(sp.entries(self.roster,"client")),len(sp.entries(self.base,"client"))+1)

    def test_wrong_side_repository_filename_or_mod_id_refused(self):
        for field,value in (("side","both"),("side","server"),("repository","brooswit-minecraft/sickos-optimize-client-private"),
                            ("repository","brooswit-minecraft/sickos-optimize-client-other"),("filename","fake.jar"),
                            ("mods",["other_mod"]),("bundled",["nested_mod"])):
            with self.subTest(field=field,value=value):
                old=self.entry[field];self.entry[field]=value
                self.reject("requires exact canonical client-only")
                self.entry[field]=old

    def test_error_if_duplicated_or_bundled(self):
        self.roster["github"].append(copy.deepcopy(self.entry))
        self.reject("exactly one canonical client artifact")
        self.roster["github"].pop()
        other=self.roster["github"][0];other["bundled"]=sorted(set(other["bundled"])|{sp.OPTIMIZER_MOD_ID})
        self.reject("not bundled elsewhere")

    def test_no_alias_or_unapproved_new_mod(self):
        self.entry["id"]="unrelated-mod"
        self.reject("differs from John's list")
        self.entry["id"]=sp.OPTIMIZER_ID
        other=self.roster["github"][0]
        other["repository"]=sp.OPTIMIZER_REPOSITORY
        self.reject("exactly one canonical client artifact")
        other["repository"]=self.base["github"][0]["repository"]
        other["side"]="client"
        self.reject("are client-only")

    def test_public_release_receipt_binds_exact_tree_and_jar(self):
        sha = self.entry["sha256"]
        tag = self.entry["tag"]
        filename = self.entry["filename"]
        prefix = f"https://github.com/{sp.OPTIMIZER_REPOSITORY}/releases/download/{tag}/"
        tree = "1" * 40
        commit = {"commit": {"tree": {"sha": tree}}}
        record = {"schema": 1, "mod_id": sp.OPTIMIZER_MOD_ID, "version": tag[1:],
                  "repository": sp.OPTIMIZER_REPOSITORY, "tag": tag, "source_tree": tree,
                  "jar": {"name": filename, "sha256": sha}}
        def fixture():
            raw = {filename+".sha256": f"{sha}  {filename}\n".encode(),
                   "release.json": json.dumps(record).encode(), filename: b"fixture only"}
            release = {"immutable": True, "assets": [{"name": n, "browser_download_url": prefix+n,
                        "digest": "sha256:" + hashlib.sha256(v).hexdigest()} for n,v in raw.items()]}
            return release, raw
        repo = {"id": sp.OPTIMIZER_REPOSITORY_ID, "full_name": sp.OPTIMIZER_REPOSITORY, "private": False}
        release,raw=fixture()
        with mock.patch.object(sp.suite_tool,"github_api",return_value=repo), mock.patch.object(sp.suite_tool,"fetch",side_effect=lambda url: raw[url[len(prefix):]]):
            sp.check_optimizer_release(self.entry,release,commit)
            release["immutable"]=False
            with self.assertRaisesRegex(sp.SuiteError,"not immutable"):
                sp.check_optimizer_release(self.entry,release,commit)
            release["immutable"]=True
            record["source_tree"]="2"*40
            release,raw=fixture()
            with self.assertRaisesRegex(sp.SuiteError,"public source tree"):
                sp.check_optimizer_release(self.entry,release,commit)

    def test_optimizer_cannot_replace_existing_roster_entry(self):
        self.roster["github"].pop(0)
        self.reject("differs from John's list")

if __name__=="__main__":
    unittest.main()
