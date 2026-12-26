#!/usr/bin/env python3
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'maintenance'))
import inspectGraphRuntimeDrift as drift

D = 'a' * 64
E = 'b' * 64
NOW = 1798228000


class DriftTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.runs = self.root / 'runs'
        self.reviews = self.root / 'reviews'
        for path in (self.runs, self.reviews):
            path.mkdir(mode=0o700)
        self.review = {}
        for lang in drift.LANGUAGES:
            self.review[lang] = {'language': lang, 'schema_sha256': {k: D for k in drift.SCHEMA_TABLES}, 'capture_sha256': D,
                'database_sha256': D if lang == 'fr' else E, 'maintenance_runtime_sha256': D,
                'maintenance_compatibility_sha256': D}
            self.write(self.reviews / (lang + '-review.json'), self.review[lang])

    def write(self, path, value):
        path.write_text(json.dumps(value) + '\n')
        path.chmod(0o600)

    def run_record(self, name, change=False, missing=None, unbound=False, mode='maintain-reviewed'):
        folder = self.runs / name
        folder.mkdir(mode=0o700)
        self.write(folder / 'summary.json', {'mode': mode, 'status': 'complete'})
        for lang in drift.LANGUAGES:
            if lang == missing:
                continue
            review = self.review[lang]
            parts = {p: D for p in drift.PARTS}
            if change:
                parts['settings_sha256'] = E
            event = {'event': 'preflight', 'coverage_certified': False, 'readers_enabled': False,
                'ready': True, 'database_sha256': review['database_sha256'],
                'reviewed_installation': {'schema_sha256': review['schema_sha256'], 'capture_sha256': D, 'checkpoint_state': 'published'},
                'configured_review_descriptor_sha256': E if unbound else drift.fingerprint(review),
                'configured_review_source_sha256': hashlib.sha256(str(self.reviews / (lang + '-review.json')).encode()).hexdigest(),
                'runtime_sha256': E if change else D, 'maintenance_compatibility_sha256': E if change else D,
                'runtime_parts': parts}
            self.write(folder / (lang + '-preflight.jsonl'), event)
        return folder

    def test_exact_changed_parts_not_values(self):
        self.run_record('20261224T120000Z-000001')
        self.run_record('20261225T120000Z-000001', change=True)
        result = drift.report(self.runs, self.reviews, NOW)
        for row in result['wikis'].values():
            self.assertEqual(row['status'], 'runtime_mismatch')
            self.assertEqual(row['changed_exact_runtime_parts'], ['settings'])
            self.assertTrue(all(row['binding'].values()))
        self.assertNotIn(D, json.dumps(result))
        self.assertNotIn(E, json.dumps(result))
        self.assertNotIn(str(self.root), json.dumps(result))

    def test_without_matching_reference_does_not_infer(self):
        self.run_record('20261225T120000Z-000001', change=True)
        result = drift.report(self.runs, self.reviews, NOW)
        self.assertIsNone(result['wikis']['fr']['changed_exact_runtime_parts'])
        self.assertIsNone(result['wikis']['fr']['reference_age_seconds'])

    def test_latest_missing_and_unbound_not_hidden(self):
        self.run_record('20261224T120000Z-000001')
        self.run_record('20261225T120000Z-000001', change=True, missing='en', unbound=True)
        result = drift.report(self.runs, self.reviews, NOW)
        self.assertEqual(result['wikis']['fr']['status'], 'unbound')
        self.assertEqual(result['wikis']['en']['status'], 'unavailable')
        self.assertIsNone(result['wikis']['fr']['changed_exact_runtime_parts'])

    def test_nonordinary_ignored_and_bound(self):
        self.run_record('20261224T120000Z-000001')
        self.run_record('20261225T120000Z-000001', change=True, mode='preflight')
        result = drift.report(self.runs, self.reviews, NOW, max_reports=1)
        self.assertTrue(result['search_truncated'])
        self.assertEqual(result['wikis']['fr']['status'], 'unavailable')
        self.assertEqual(drift.report(self.runs, self.reviews, NOW)['wikis']['fr']['status'], 'matches')

    def test_symlink_and_duplicate_json_refuse(self):
        folder = self.run_record('20261225T120000Z-000001')
        path = folder / 'fr-preflight.jsonl'
        path.unlink()
        path.symlink_to(folder / 'en-preflight.jsonl')
        self.assertEqual(drift.report(self.runs, self.reviews, NOW)['wikis']['fr']['status'], 'unavailable')
        with self.assertRaises(ValueError):
            drift.parse(b'{"key":1,"key":2}')

    def test_real_schema_map_requires_exact_table_set_and_digests(self):
        for invalid in (D, {}, {k: D for k in drift.SCHEMA_TABLES[:-1]},
                        {**{k: D for k in drift.SCHEMA_TABLES}, 'extra': E},
                        {k: 'invalid' for k in drift.SCHEMA_TABLES}):
            self.review['fr']['schema_sha256'] = invalid
            self.write(self.reviews / 'fr-review.json', self.review['fr'])
            with self.assertRaises(ValueError):
                drift.report(self.runs, self.reviews, NOW)

    def test_one_schema_table_mismatch_is_unbound(self):
        folder = self.run_record('20261225T120000Z-000001')
        path = folder / 'fr-preflight.jsonl'
        event = json.loads(path.read_text())
        event['reviewed_installation']['schema_sha256'][drift.SCHEMA_TABLES[0]] = E
        self.write(path, event)
        result = drift.report(self.runs, self.reviews, NOW)
        self.assertEqual(result['wikis']['fr']['status'], 'unbound')
        self.assertFalse(result['wikis']['fr']['binding']['installation'])

    def test_v1_uses_exact_runtime(self):
        self.review['fr'].pop('maintenance_compatibility_sha256')
        self.write(self.reviews / 'fr-review.json', self.review['fr'])
        self.run_record('20261225T120000Z-000001')
        result = drift.report(self.runs, self.reviews, NOW)
        self.assertEqual(result['wikis']['fr']['review_version'], 1)
        self.assertEqual(result['wikis']['fr']['status'], 'matches')


if __name__ == '__main__':
    unittest.main()
