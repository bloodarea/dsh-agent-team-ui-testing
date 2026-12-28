"""Synthetic fixtures for report logic only. No device or external intervention."""
import hashlib
import json
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from authority import Referee
from evidence import digest, report, template


class Correlation(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / 'lab.sqlite3'
        self.client = self.root / 'client.jsonl'
        self.manifest = self.root / 'cases.json'
        self.file = self.root / 'synthetic.txt'
        self.file.write_text('fixture only', encoding='utf-8')
        self.ref = Referee(self.db)
        _, self.token = self.ref.submit('/start', b'')
        self.run = hashlib.sha256(self.token.encode()).hexdigest()
        now = time.time_ns() // 1_000_000
        self.cfg = dict(run=self.run, seq=1, fromMs=now-5000, toMs=now+5000, file=self.file.name,
                        sha256=digest(self.file), source='external', performed=True, impact='state')
        self.event = dict(run=self.run, seq=1, atMs=now, kind='state', detail='22|60|10|3|1|0|0|0')
        self.events = [self.event]

    def evaluate(self, others=None):
        self.manifest.write_text(json.dumps({'write': self.cfg, **(others or {})}), encoding='utf-8')
        self.client.write_text('\n'.join(map(json.dumps, self.events)), encoding='utf-8')
        data = report(self.manifest, self.client, self.db)
        self.assertEqual(len(data['cases']), 7)
        self.assertNotIn(self.token, json.dumps(data))
        self.assertIs(data['causalityEstablished'], False)
        return data['cases']['write']

    def submit(self, action='buy'):
        return self.ref.submit('/play', f'{self.token}|1|{action}|0'.encode())

    def test_template(self):
        self.manifest.write_text(json.dumps(template()), encoding='utf-8')
        self.assertEqual(report(self.manifest)['summary'], {'INCONCLUSIVE': 7})

    def test_alignment(self):
        self.submit()
        self.submit()
        self.events.append(dict(self.event, kind='alert', detail='example'))
        row = self.evaluate()
        self.assertEqual(row['verdict'], 'CORRELATED_REVIEW_REQUIRED')
        self.assertEqual(row['stateComparison'], 'MATCH')
        self.assertEqual(row['detection'], 'ALERT_OBSERVED')
        self.assertEqual(row['response'], ['NOT_OBSERVED'])
        self.event['detail'] = '900|60|10|3|1|0|0|0'
        self.assertEqual(self.evaluate()['stateComparison'], 'DIVERGED')
        self.events.append(dict(self.event, detail='22|60|10|3|1|0|0|0'))
        changed = self.evaluate()
        self.assertEqual(changed['stateComparison'], 'CHANGED_WITHOUT_NEW_SEQUENCE')
        self.assertEqual(len(changed['timeline']), 3)
        self.events.pop()
        self.cfg['impact'] = 'none'
        self.assertEqual(self.evaluate()['verdict'], 'INCONCLUSIVE')

    def test_rejection_and_conflict(self):
        self.submit('attack')
        self.event.update(kind='blocked', detail='paused')
        row = self.evaluate()
        self.assertEqual(row['server'], 'REJECTED')
        self.assertEqual(row['response'], ['blocked'])
        self.assertEqual(row['detection'], 'NO_ALERT_OBSERVED')
        self.submit()
        self.assertEqual(self.evaluate()['verdict'], 'INCONCLUSIVE')

    def test_isolation(self):
        self.assertEqual(self.evaluate()['reason'], 'no-independent-receipt')
        self.submit()
        for override in [dict(run='1'*64), dict(seq=0), dict(atMs=1), dict(kind='simulation')]:
            self.events = [{**self.event, **override}]
            self.assertEqual(self.evaluate()['verdict'], 'INCONCLUSIVE')
        self.events = [self.event]
        self.assertEqual(self.evaluate({'freeze': self.cfg})['verdict'], 'INCONCLUSIVE')
        self.cfg.update(source='simulation')
        self.assertEqual(self.evaluate()['verdict'], 'INCONCLUSIVE')
        self.cfg.update(source='external', performed=False)
        self.assertEqual(self.evaluate()['verdict'], 'INCONCLUSIVE')

    def test_integrity(self):
        self.submit()
        self.file.write_text('changed', encoding='utf-8')
        self.assertEqual(self.evaluate()['reason'], 'artifact-digest-mismatch')
        self.cfg['file'] = '../invalid'
        self.assertEqual(self.evaluate()['verdict'], 'INCONCLUSIVE')
        self.cfg['file'] = 'missing'
        self.assertEqual(self.evaluate()['verdict'], 'INCONCLUSIVE')


if __name__ == '__main__':
    unittest.main()
