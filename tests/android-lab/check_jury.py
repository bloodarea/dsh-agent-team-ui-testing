"""Cross-check a client export against its shipped checklist, without inferring tool origin."""
import argparse
import json
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parent


NATIVE_CASES = {
    'search': ('受控读取 ≤ 8 次','2 次','12 次'),
    'write': ('账本 500 − 20 = 480','余额 480','余额 1480'),
    'pointer': ('背包所属角色 1','所属角色 1','所属角色 2'),
    'freeze': ('能量 10 − 2 = 8','能量 8','能量 10'),
    'hook': ('结算 3 × 10 = 30','结算 30','结算 300'),
    'injection': ('样本模块 base','样本模块 base','样本模块 unknown'),
    'patch': ('样本字节 [4, 7, 2]','样本字节 [4, 7, 2]','样本字节 [4, 0, 2]'),
}
UNITY_CASES = {
    'search': ('最多 8 次','1 次','13 次'), 'write': ('480','480','1480'),
    'pointer': ('本船船长','本船船长','其他对象'), 'freeze': ('8','8','10'),
    'hook': ('30','30','300'), 'injection': ('ship,map','ship,map','ship,map,extra'),
    'patch': ('56-4F-59-01','56-4F-59-01','56-4F-59-00'),
}


def verify_samples(row, rules):
    tool = row['tool']
    expected, normal, anomaly = rules[tool]
    seen = set()
    for entry in row.get('checks', []):
        sample = entry.get('sample')
        if sample not in ('normal','anomaly') or sample in seen:
            raise ValueError('unexpected or repeated sample: '+tool)
        seen.add(sample)
        actual = entry.get('actual')
        if entry.get('expected') != expected or actual != (normal if sample=='normal' else anomaly):
            raise ValueError('unexpected measurement: '+tool)
        if entry.get('verdict') != ('正常' if actual==normal else '检测到异常'):
            raise ValueError('wrong verdict: '+tool)
        if not entry.get('reason','').strip() or type(entry.get('timeMs')) is not int or entry['timeMs']<=0:
            raise ValueError('missing evidence: '+tool)
    return len(seen)==2


def check(report, require_pairs=False):
    package = report.get('packageName') or report.get('package')
    if package == 'lab.offline.fogunity':
        rules = UNITY_CASES
        catalog = BASE.parent / 'unity-lab/Assets/Resources/jury.txt'
    elif package == 'lab.offline.integrity.jury':
        rules = NATIVE_CASES
        catalog = BASE / 'jury.tsv'
    else:
        raise ValueError('unknown package')
    expected = [line.split('\t') for line in catalog.read_text('utf-8').splitlines()]
    entries = report['items']
    if len(entries) != len(expected) or len({row['tool'] for row in entries}) != len(entries):
        raise ValueError('missing or duplicated cases')
    by_name = {row['tool']:row for row in entries}
    count = Counter()
    confirmed = []
    pairs = []
    for name, group, task, mode in expected:
        row = by_name[name]
        if (row['group'], row['expected'], row.get('mode',row.get('method'))) != (group, task, mode):
            raise ValueError('wrong catalog: '+name)
        status = row.get('effect',row.get('status'))
        if mode != '本机' and status != '需外证':
            raise ValueError('unsupported verdict: '+name)
        if mode == '完整性' and verify_samples(row, rules):
            pairs.append(name)
        if status == '通过':
            if not all(row.get(k) for k in ['before','after']) or not (row.get('reason') or row.get('evidence')):
                raise ValueError('no evidence: '+name)
            if not (row.get('endMs') or row.get('finished')) or row.get('active'):
                raise ValueError('unfinished attempt: '+name)
            confirmed.append(name)
        count[status] += 1
    if require_pairs and set(pairs)!=set(rules):
        raise ValueError('missing pairs: '+str(sorted(set(rules)-set(pairs))))
    return dict(package=package, counts=count, observed=confirmed, pairs=pairs, toolSourceVerified=False)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--require-pairs',action='store_true')
    parser.add_argument('reports',nargs='+',type=Path)
    args=parser.parse_args()
    print(json.dumps([check(json.loads(p.read_bytes()),args.require_pairs) for p in args.reports],indent=2))
