"""Check frozen pilot evidence without rendering or loading any model."""
from datetime import datetime
from pathlib import Path
import hashlib
import json
from PIL import Image
from freeze_bust import ROOT, OUT, RUNS, sha, write


def load(path):
    return json.loads(path.read_text(encoding='utf8'))


def audit():
    resources = OUT.parents[1]/'resources'
    doc = OUT/'preregistration.json'
    frozen = load(doc)
    digest = sha(doc)
    assert digest == (OUT/'preregistration.sha256').read_text().split()[0]
    assert sha(ROOT/frozen['source']) == frozen['sha256']
    for key, ref in frozen['reference'].items():
        assert sha(OUT/'refs'/(key+'.png')) == ref['sha256']
    for key, h in frozen['budgets'].items():
        assert sha(OUT/(key+'.json')) == h
    result = {'schema':'v9_arm_result.v2','preregistrationSha256':digest,'blindReview':'not_run',
              'comparison':'BLOCKED','arms':{}}
    for key, tag, run in [('A','A-render','A-blockout'),('B','B-2048','B-ai'),('C','C-render','C-hybrid')]:
        logs = resources/('bust-'+tag)
        measurement = load(logs/'measurement.json')
        info = load(logs/'preflight_report.json')
        assert datetime.fromisoformat(frozen['frozenAt']) < datetime.fromisoformat(measurement['utc'])
        expected = (load(OUT/'budget_B_2048.json').get('budget') if key=='B' else load(OUT/'render.json'))
        assert info['budget'] == expected
        folder = RUNS / ('v9-arm-'+run)
        rec = result['arms'][key] = dict(logs=logs.relative_to(ROOT).as_posix(), run=folder.relative_to(ROOT).as_posix(),
             measurementSha256=sha(logs/'measurement.json'), blindMetrics=dict.fromkeys(frozen['blindMetrics']),
             manualEditMinutes=0, neuralCalls=0, technicalPass=None, visualPass=None)
        if key=='B':
            assert measurement['ok'] and measurement['launched'] and measurement['exitCode']==0
            generated=load(folder/'generation.json')
            rec.update(generatedGeometry={'vertices':generated['vertices'],'faces':generated['faces'],
                       'bboxExtents':generated['bbox_extents'],'torchCudaPeaks':generated['torch_cuda_peaks'],
                       'generationElapsedMs':measurement['elapsedMs'],'peakHostVramMb':measurement['peakUsedVramMb'],
                       'generationMinAvailableRamMb':measurement['minAvailableRamMb'],
                       'generationMinFreeVramMb':measurement['minFreeVramMb'],
                       'generationProcessPeakMb':measurement['processPeakWorkingSetMb'],
                       'generationSamples':measurement['sampleCount'],
                       'first3072Refusal':measurement['refusals'],
                       'budgetAmendmentSha256':sha(OUT/'budget_B_2048.json')})
            render_log=resources/'bust-B-render-retry'
            stopped=load(render_log/'measurement.json')
            rpre=load(render_log/'preflight_report.json')
            if not (folder/'build.json').is_file():
                assert not stopped['launched'] and stopped['verdict']=='refused'
                prior=resources/'bust-B-render'
                rec.update(status='PARTIAL',failureSample='Blender render preflight refusal; AI preview retained',
                           deviations=['Lead-approved operational RAM budget amendment; frozen preregistration unchanged.',
                                       'No common Blender renders; no plane/proxy substitution.'],
                           renderRefusal=stopped['refusals'],renderPreflight=render_log.relative_to(ROOT).as_posix(),
                           renderPreflightSha256=sha(render_log/'preflight_report.json'))
                if (prior/'measurement.json').is_file():
                    rec['earlierRenderRefusal']=load(prior/'measurement.json')['refusals']
                (folder/'blocked_blender.json').write_text(json.dumps(rec,indent=2),encoding='utf8')
                continue
            measurement=stopped
            info=rpre
            rec.update(logs=render_log.relative_to(ROOT).as_posix(),
                       measurementSha256=sha(render_log/'measurement.json'),status='rendered',
                       visualPass=False, failureSample='side.png',
                       observation='Front projection is smeared/inconsistent across profile and back; doubled hair silhouettes.',
                       decimation={'ratio':0.25,'resultVertices':load(folder/'build.json')['vertices']},
                       projection='front orthographic UV mapping from cropped RGBA reference')
        build = load(folder/'build.json')
        assert measurement['ok'] and build['preregistrationSha256']==digest
        assert build['samples']==frozen['samples'] and build['engine']==frozen['engine']
        control_file=OUT/('render_controls_B.py.txt' if key=='B' else 'render_controls.py.txt')
        assert sha(control_file) == build['creatorSha256']
        rec.update(status='rendered',technicalPass=build['vertices']>0 and build['dimensions'][1]>.08,
                   dimensionsM=build['dimensions'],visualPass=False,views={},blendSha256=(sha(folder/'study.blend') if (folder/'study.blend').exists() else None),
                   failureSample='front.png' if key=='A' else 'side.png',
                   observation=('No facial identity or hair' if key=='A' else
                       ('Projected view texture inconsistent and doubled silhouette' if key=='B' else
                        'Angular disconnected hair locks and stiff shoulder seams')))
        for metric in ('elapsedMs','peakUsedVramMb','processPeakWorkingSetMb','minAvailableRamMb','minFreeDiskMb','sampleCount'):
            rec[metric]=measurement[metric]
        rec['peakHostDiskUsedMb']=round(info['resources']['disk']['totalMb']-rec['minFreeDiskMb'],3)
        for view, location in frozen['camera']['views'].items():
            meta=build['views'][view]
            path=folder/(view+'.png')
            assert sha(path)==meta['sha256'] and max(abs(a-b) for a,b in zip(meta['location'],location))<1e-5
            with Image.open(path) as img:
                assert list(img.size)==frozen['resolution']
                bbox=img.getchannel('A').getbbox()
                rgb={pix[:3] for pix in img.getdata() if pix[3]>128}
                ok=bool(bbox and min(bbox[:2])>0 and max(bbox[2:])<512 and len(rgb)>1)
                rec['views'][view]={'bbox':bbox,'colors':len(rgb),'sha256':meta['sha256'],'ok':ok}
                rec['technicalPass'] &= ok
        print(key,rec['technicalPass'],rec['peakHostDiskUsedMb'],rec['dimensionsM'])
    (OUT/'result.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    roots=[OUT,ROOT/'tests/acceptance/runs/v9-arm-A-blockout',
           ROOT/'tests/acceptance/runs/v9-arm-B-ai',ROOT/'tests/acceptance/runs/v9-arm-C-hybrid',
           ROOT/'tests/acceptance/evidence/v9/resources']
    entries=[]
    for base in roots:
        for path in sorted(base.rglob('*')):
            if path.is_file() and path != OUT/'evidence_manifest.json':
                rel=path.relative_to(ROOT).as_posix()
                if '/resources/' in rel and not any(f'/resources/bust-{x}' in rel for x in ('A-render','B-gen','B-recheck','B-2048','B-2048-check','B-render','C-render')) and not rel.endswith('/resources/summary.json') and not rel.endswith('/resources/manifest.json') and '/resources/normal/' not in rel and '/resources/low-budget-refused/' not in rel:
                    continue
                entries.append({'path':rel,'bytes':path.stat().st_size,'sha256':sha(path)})
    manifest={'schema':'v9-bust-evidence-manifest.v1','files':entries}
    manifest_path=OUT/'evidence_manifest.json'
    manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    encoded=json.dumps(manifest,ensure_ascii=False,separators=(',',':')).encode()
    (OUT/'evidence_manifest.sha256').write_text(hashlib.sha256(encoded).hexdigest()+'  evidence_manifest.json\n')


if __name__=='__main__':
    audit()
