"""A mirrored JAR is a distribution route, not a new source identity."""
import copy
import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sickos_pack as p


class MirrorTest(unittest.TestCase):
    def setUp(self):
        self.roster = p.load_roster()
        self.entry = next(x for x in self.roster['github'] if x['id'] == 'dynamic-contracts')
        self.data = b'dummy first-party jar'
        self.entry['sha256'] = hashlib.sha256(self.data).hexdigest()
        self.proof = {'schema': 1, 'source_repository': self.entry['repository'], 'source_tag': self.entry['tag'],
                      'source_commit': self.entry['commit'], 'filename': self.entry['filename'], 'sha256': self.entry['sha256'],
                      'prerelease': self.entry['prerelease'], 'source_release_id': 101, 'source_asset_id': 102, 'size': len(self.data)}
        self.reset_proof()

    def reset_proof(self):
        self.proof_bytes = json.dumps(self.proof,sort_keys=True).encode()
        self.entry['mirror_provenance_sha256'] = hashlib.sha256(self.proof_bytes).hexdigest()
        self.release = {'id':self.entry['mirror_release_id'],'tag_name':p.mirror_tag(self.entry),'draft':False,
                        'prerelease':self.entry['prerelease'],'published_at':'2026-01-01','assets':[]}
        for name,identity,digest,size in ((self.entry['filename'],self.entry['mirror_asset_id'],self.entry['sha256'],len(self.data)),
                (self.entry['filename']+'.provenance.json',self.entry['mirror_provenance_asset_id'],self.entry['mirror_provenance_sha256'],len(self.proof_bytes))):
            self.release['assets'].append({'name':name,'id':identity,'digest':'sha256:'+digest,'size':size,'state':'uploaded',
                                           'browser_download_url':p.mirror_url(self.entry,name)})

    def mocked_fetch(self, url):
        return {p.file_url(self.entry): self.data, p.mirror_url(self.entry,self.entry['filename']+'.provenance.json'): self.proof_bytes}[url]

    def test_exact_mirror_without_private_source_api(self):
        with patch.object(p.suite_tool,'github_api',return_value=self.release) as api, patch.object(p.suite_tool,'fetch',side_effect=self.mocked_fetch):
            self.assertEqual(p.fetch_entry(self.entry,'1.21.1'),self.data)
        api.assert_called_once_with('repos/brooswit-minecraft/sickos-artifacts/releases/tags/dynamic-contracts-v0.1.0-beta.2')
        self.assertEqual(p.file_url(self.entry),'https://github.com/brooswit-minecraft/sickos-artifacts/releases/download/dynamic-contracts-v0.1.0-beta.2/dynamiccontracts-0.1.0-beta.2.jar')

    def test_wrong_release_and_asset_id_status_or_hash_refused(self):
        for key,value in [('id',-1),('tag_name','wrong'),('draft',True),('prerelease',False),('published_at',None)]:
            wrong=dict(self.release,**{key:value})
            with self.subTest(key=key),self.assertRaises(p.SuiteError):p.check_mirror_record(self.entry,wrong)
        for key,value in [('id',-1),('digest','sha256:'+'0'*64),('state','failed'),('size',0),('browser_download_url','https://untrusted.invalid/file.jar')]:
            wrong=copy.deepcopy(self.release);wrong['assets'][0][key]=value
            with self.subTest(key=key),self.assertRaises(p.SuiteError):p.check_mirror_record(self.entry,wrong)
        wrong=copy.deepcopy(self.release);wrong['assets'].append(wrong['assets'][0]);
        with self.assertRaises(p.SuiteError):p.check_mirror_record(self.entry,wrong)

    def test_wrong_source_provenance_refused_even_with_matching_digest(self):
        for key,value in [('source_commit','0'*40),('source_repository','other/repo'),('source_tag','v9.9.9'),('source_asset_id',0),('size',False),('sha256','0'*64)]:
            proof=dict(self.proof,**{key:value});blob=json.dumps(proof).encode();entry=dict(self.entry,mirror_provenance_sha256=hashlib.sha256(blob).hexdigest())
            with self.subTest(key=key),self.assertRaises(p.SuiteError):p.check_mirror_provenance(entry,blob)
        with self.assertRaises(p.SuiteError):p.check_mirror_provenance(self.entry,self.proof_bytes+b' ')
        bad = self.proof_bytes[:-1] + b', "schema": 1}'
        with self.assertRaises(p.SuiteError):p.check_mirror_provenance(dict(self.entry,mirror_provenance_sha256=hashlib.sha256(bad).hexdigest()),bad)

    def test_wrong_binary_refused(self):
        with patch.object(p.suite_tool,'github_api',return_value=self.release), patch.object(p.suite_tool,'fetch',side_effect=[self.proof_bytes,b'wrong']):
            with self.assertRaises(p.SuiteError):p.fetch_entry(self.entry,'1.21.1')

    def test_partial_mirror_and_third_party_mirror_refused(self):
        bad=copy.deepcopy(self.roster);x=next(x for x in bad['github'] if x['id']=='dynamic-contracts');del x['mirror_asset_id']
        with self.assertRaises(p.SuiteError):p.validate(bad)
        bad=copy.deepcopy(self.roster);bad['modrinth'][0].update({k:self.entry[k] for k in p.MIRROR_FIELDS})
        with self.assertRaises(p.SuiteError):p.validate(bad)
        old={k:v for k,v in self.entry.items() if k not in p.MIRROR_FIELDS};self.assertEqual(p.file_url(old),p.canonical_file_url(old))
