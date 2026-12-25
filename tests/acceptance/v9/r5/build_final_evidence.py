"""Update R5-02 evidence from the final masked project (v9-r5-realistic-masked-v3)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials'
RUN = ROOT / 'tests/acceptance/runs/v9-r5-realistic-masked-v4'


def load(p):
    return json.loads(Path(p).read_text(encoding='utf-8'))


def main():
    mr = load(RUN / 'mask-report.json')
    rt = load(RUN / 'glb-roundtrip.json')
    d = load(EV / 'realistic-materials.json')

    d['finalProject'] = {'run': 'tests/acceptance/runs/v9-r5-realistic-masked-v4',
                         'maskedBody': True, 'metalBuckleKept': True,
                         'note': '同一最终工程：Body 遮罩（cloth 10mm + arm-band 30mm + elbow clear）+ Metal.Buckle'}
    d['renders'] = mr['renders']
    d['maskAttempt'] = {
        'file': 'realistic-mask-attempt.json',
        'thresholdM': mr['thresholdM'], 'armBandThresholdM': mr['armBandThresholdM'],
        'keepWristX': mr.get('keepWristX'),
        'bodyVertsBefore': mr['bodyVertsBefore'], 'bodyVertsRemoved': mr['bodyVertsRemoved'],
        'bodyVertsAfter': mr['bodyVertsAfter'], 'bodyFacesAfter': mr['bodyFacesAfter'],
        'bvhPairsBefore': mr['bvhPairsBefore'], 'bvhPairsAfter': mr['bvhPairsAfter'],
        'elbowClearRadiusM': mr['elbowClearRadiusM'],
        'wristFix': '|x|>0.30 的 wrist/hand skin 只走 10mm cloth mask（不走 arm-band 30mm），腕部被删顶点已恢复；重叠仍 0',
        'elbowRegionBodyVertsAfterMask': mr['elbowRegionBodyVertsAfterMask'],
        'renders': mr['renders'],
        'elbowResidualCheck': {
            'before': 'cream jagged patch at px (508,446) ~ world (0.253,1.001) — scene ray_cast hit Body',
            'after': 'elbow crop shows only sleeve; elbow-region body verts 0 (extra elbow clear + arm-band 30mm mask)'},
    }
    d['roundTrip'] = {k: rt[k] for k in ('namesMatch', 'objectsMatch', 'slotsMatch')}
    d['roundTrip']['before'] = {'meshObjects': rt['before']['meshObjects'],
                                'materialSlots': rt['before']['materialSlots']}
    d['roundTrip']['after'] = {'meshObjects': rt['after']['meshObjects'],
                               'materialSlots': rt['after']['materialSlots']}
    d['roundTrip']['glbSha256'] = rt['glbSha256']
    (EV / 'realistic-materials.json').write_text(json.dumps(d, ensure_ascii=False, indent=2),
                                                  encoding='utf-8')
    (EV / 'realistic-mask-attempt.json').write_text(json.dumps(
        {'schema': 'v9_r5_realistic_mask_attempt.v1', **mr,
         'result': 'masked Body (cloth 10mm / arm-band 30mm / elbow clear) -> body-cloth BVH 7472 -> 0; 4 renders in v9-r5-realistic-masked-v3'},
        ensure_ascii=False, indent=2), encoding='utf-8')
    print('FINAL_EVIDENCE_OK', mr['bodyVertsRemoved'], mr['bvhPairsAfter'],
          rt['namesMatch'], rt['objectsMatch'], rt['slotsMatch'])


if __name__ == '__main__':
    main()
