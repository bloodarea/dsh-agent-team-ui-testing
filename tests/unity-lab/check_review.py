import hashlib
import json
import unittest
from review import review, GROUPS


class Review(unittest.TestCase):
    def test_timeline(self):
        names = GROUPS
        raw = json.dumps(dict(platform='Android', bundles=[dict(name=n, sha256='aa',
            dependencies=[] if n=='common' else ['common'], assets=[dict(path=n,type='sample')])
            for n in names])).encode()
        rows = []
        report = dict(catalogSha256=hashlib.sha256(raw).hexdigest(), dropped=0, events=rows)
        def emit(op, cycle=0, name='', loaded=()):
            rows.append(dict(action=op, seq=len(rows)+1, ok=True, bundle=name, path=name,
                             cycle=cycle, detail='aa', type='sample', loaded=loaded, allocatedBytes=10))
        for action in ('catalog','missing','corrupt'):
            emit(action)
        self.assertEqual(review(raw,report)['status'], 'INCONCLUSIVE')
        for cycle in range(1,6):
            for name in names:
                for action in ('digest','asset','load'):
                    emit(action,cycle,name,names)
            emit('snapshot',cycle,loaded=names)
            for name in reversed(names):
                emit('unload',cycle,name)
            emit('snapshot',cycle)
        self.assertEqual(review(raw,report)['status'], 'PASS')
        rows[-1]['ok'] = False
        self.assertEqual(review(raw,report)['status'], 'FAIL')
        with self.assertRaises(ValueError):
            review(raw+b' ',report)


if __name__ == '__main__':
    unittest.main()
