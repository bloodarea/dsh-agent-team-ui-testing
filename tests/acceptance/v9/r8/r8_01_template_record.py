"""Record the official bundle provenance and the read-only female-body audit."""
import argparse
import hashlib
import json
from pathlib import Path


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--probe', required=True)
    ap.add_argument('--templates', required=True)
    args = ap.parse_args()
    probe = Path(args.probe)
    root = Path(args.templates) / 'human-base-meshes-v1.4.1'
    objects = json.loads((probe / 'objects.json').read_text(encoding='utf-8'))
    topology = json.loads((probe / 'female' / 'template-topology.json').read_text(encoding='utf-8'))
    wire = json.loads((probe / 'female' / 'wire' / 'wire-index.json').read_text(encoding='utf-8'))
    collection = next(c for c in objects['collections'] if c['name'] == 'Body Female - Realistic')
    body = next(o for o in objects['objects'] if o['name'] == 'GEO-body_female_realistic')
    files = {
        'bundleZip': Path(args.templates) / 'human-base-meshes-bundle-v1.4.1.zip',
        'bundleBlend': root / 'human-base-meshes-bundle-v1.4.1' / 'human_base_meshes_bundle.blend',
        'downloadIndexHtml': root / 'license-evidence' / 'download-index.html',
        'cc0LicenseText': root / 'license-evidence' / 'LICENSE.txt',
        'blenderAssetsReadme': root / 'license-evidence' / 'README.md',
        'objectsProbe': probe / 'objects.json',
        'topologyProbe': probe / 'female' / 'template-topology.json',
        'arraysProbe': probe / 'female' / 'template-arrays.json',
        'blenderLog': probe / 'female' / 'blender.log',
        'wireIndex': probe / 'female' / 'wire' / 'wire-index.json',
    }
    hashes = {key: {'path': str(path), 'bytes': path.stat().st_size, 'sha256': sha(path)}
              for key, path in files.items()}
    report = {
        'phase': 'candidate template; not yet fitted to R7 and not an R8-01 pass',
        'bundle': {
            'name': 'Human Base Meshes v1.4.1',
            'publisher': 'Blender Studio and community contributions',
            'officialDirectoryUrl': 'https://download.blender.org/demo/asset-bundles/human-base-meshes/',
            'downloadUrl': 'https://download.blender.org/demo/asset-bundles/human-base-meshes/human-base-meshes-bundle-v1.4.1.zip',
            'officialListingEntry': 'human-base-meshes-bundle-v1.4.1.zip 20-Jan-2026 14:10 50643039',
            'downloadedLocalDate': '2026-12-22 Asia/Shanghai',
            'sha256MatchesKnownOfficialDownload': bool(hashes['bundleZip']['sha256'].lower() ==
                '811f43accbb31a88266d932f8f5563b2d13586fca0ba2693aad1f5fe582b3515'),
        },
        'licenseEvidence': {
            'embeddedAssetMetadataOnCollection': collection['asset'],
            'blenderAssetsRepositoryReadme': 'https://projects.blender.org/blender/blender-assets/raw/README.md',
            'blenderAssetsRepositoryLicense': 'https://projects.blender.org/blender/blender-assets/raw/LICENSE',
            'licenseName': 'CC0 1.0 Universal',
            'readmeLine': 'All assets should have License CC0 - Public Domain',
            'assetAuthorInCollection': collection['asset'].get('author'),
            'embeddedLicenseInCollection': collection['asset'].get('license'),
            'bundleIsNotModified': True,
            'sourceNotes': 'Official Blender download directory lists the exact zip and byte size. '
                           'The blend object audit read the collection asset_data.author/description/license. '
                           'The official blender-assets repository raw LICENSE is CC0 1.0 and its README '
                           'states that assets use CC0. No redistribution outside this project is planned by this probe.',
        },
        'candidate': {
            'collection': collection['name'],
            'objectsInCollection': collection['objects'],
            'object': body['name'],
            'meshName': body['mesh'],
            'topology': topology,
            'wireIndex': wire,
        },
        'hashes': hashes,
    }
    (probe / 'template-provenance.json').write_text(json.dumps(report, indent=2, ensure_ascii=False),
                                                      encoding='utf-8')
    lines = [
        '# R8-01 合法四边面人体模板来源与初检（候选，尚未拟合）',
        '',
        '**状态：仅取得并初检候选模板，未把任何候选升格为 R8-01 通过。**',
        '',
        '## 来源与许可',
        '',
        '- 下载：Blender 官方资产包 Human Base Meshes v1.4.1。官方目录：<https://download.blender.org/demo/asset-bundles/human-base-meshes/>；实际下载文件 `human-base-meshes-bundle-v1.4.1.zip`，目录列为 20-Jan-2026 14:10、50,643,039 字节，本地字节数完全一致。',
        '- 包 SHA256：`' + hashes['bundleZip']['sha256'] + '`。',
        '- 实际用 Blender 5.3 打开包内 `.blend`，`Body Female - Realistic` 集合的 `asset_data`：`license=CC0`，`author=Dan Ulrich`，描述 "Realistic scan data model with multiresolution details"。男/女、头部、骨骼等其他集合也有各自作者和 CC0 标记；本轮只选女性身体探索。',
        '- Blender 官方 `blender-assets` 仓库的原始 README 写明所有资产使用 CC0 - Public Domain，原始 LICENSE 为 CC0 1.0 Universal；两份文档已保存并计算 SHA。证据保存在 `' + str(root / 'license-evidence') + '`。',
        '- 未改动原始 `.blend`；只读打开并导出候选统计和用于内部视图的坐标，未在外部分发。',
        '',
        '## 女性身体 Base Cage 实测',
        '',
        '- `GEO-body_female_realistic`：10,582 顶点 / 10,590 面；四边面 10,570、三角面 20、n-gon 0，四边面率 %.6f%%。' % (topology['base']['quadRatio'] * 100),
        '- 单连通分量（10,582 顶点），21,170 条边全部恰好邻接 2 面，非流形边 0、开放边 0、松散边/点 0，绕向不连续边 0、顶点邻接不是单分量的 0。欧拉数 2。',
        '- 价分布：三价 232、四价 10,106、五价 244、>5 价 0。五价极点存在但属于常见局部极点；是否位于肩肘折叠区需实际形变验证，不能仅看价数。',
        '- 有 1 层 UVMap、sculpt face set、Multires 修改器 3 级(视口/雕刻/渲染均 3)。原包收藏资产；以上是 base cage 读数，不是雕刻后的高分辨率细节。',
        '- 线框检查图：`female/wire/`（完整正、背、侧，肩臂、前臂、髋膝、躯干近景）。可见手臂/腿部主要环向和纵向线流连续，肩部有扇状接合；属于视觉初检，不等同于眼睑/嘴角或关节环线通过。',
        '',
        '## 尚未完成与边界',
        '',
        '- 尚未做任何 R7 写实/二次元高模的非刚性拟合、投射、双向距离、翻面、自交或形变测试。该包不自动等于“可动画已验收”。',
        '- 下一步按顾问建议：先锁定来源/许可，做单侧肩—肘的粗配准与拟合可行性试验；失败则不以整身模板名义通过。',
        '- R8-01 维持未通过，R9 继续阻塞；原两线 Decimate/QuadriFlow 试验与失败证据保留。I04 只作可选内部排查，本轮没有升格。',
        '',
        '证据：`template-provenance.json`、`objects.json`、`female/template-topology.json`、`female/template-arrays.json`、`female/wire/*.png`。',
    ]
    (probe / 'README.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('TEMPLATE_RECORD', hashes['bundleZip']['sha256'], body['name'])


if __name__ == '__main__':
    main()
