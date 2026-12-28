"""Regression checks for both clients using their exported double controls."""
import json
import unittest
from check_jury import BASE, check


class JuryTest(unittest.TestCase):
    def test_both_clients(self):
        for path in [BASE/'Build/seven-native.json', BASE.parent/'unity-lab/Build/seven-unity.json']:
            if not path.exists():
                self.skipTest('export both reports before running device evidence checks')
            data = path.read_bytes()
            with self.subTest(client=path.name):
                self.assertEqual(len(check(json.loads(data), True)['pairs']), 7)
                for case in ['missing', 'duplicate', 'verdict', 'reading', 'reason', 'tool']:
                    report = json.loads(data)
                    row = next(x for x in report['items'] if x['tool']=='write')
                    samples = row['checks']
                    fault = next(x for x in samples if x['sample']=='anomaly')
                    if case=='missing': samples.remove(fault)
                    if case=='duplicate': samples.append(fault)
                    if case=='verdict': fault['verdict']='正常'
                    if case=='reading': fault['actual']=next(x['actual'] for x in samples if x['sample']=='normal')
                    if case=='reason': fault['reason']=''
                    if case=='tool': row['status']=row['effect']='通过'
                    with self.subTest(case=case), self.assertRaises(ValueError):
                        check(report, True)


if __name__=='__main__':
    unittest.main()
