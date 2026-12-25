"""R7-02-ANIME-FIX driver: run the shared r7_02 stages with the anime rule set.

Why this exists
---------------
Anime-only construction is installed here in this background process:

  1. GLASSES.  This asset has no glasses -- no frame in the geometry and none painted in
     the Base Color texture; the head decoration is a hair flower.  The previous anime run
     still built a rebuilt ring, which sat entirely inside the closed head shell, so
     hiding it changed 0 pixels (its own open_failures 1 and 4).  `glasses.enabled=false`
     in the anime rule file therefore disables the frame here, and the part is removed
     from the inventory instead of being shipped invisible.

  2. The eye socket and facial part rims have recessed collars before their fans. Both
     freeze and split construct the same eye sockets. Only split adds the part closures.
     The eye patches still use the original faces, UVs and material slots.
  3. Partition uses bounded edge-key temporaries, not a different smoothing rule.

Usage (identical to r7_02_split.py, plus the stage list):
  blender -b --factory-startup --python-exit-code 1 --python r7_02_anime_driver.py -- \
      <partition|freeze|split> --blend <merged.blend> --out <evidence dir> \
      --run <run dir> [--rules <anime rules.json>] [--repeats 4] [--blend-out <blend>]
"""
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import r7_02_lib as L
import r7_02_carve as C
import r7_02_split as S
import r7_02_anime_caps as caps
import r7_02_anime_freeze as freeze
import r7_02_anime_partition as anime_partition


def args():
    a = sys.argv[sys.argv.index("--") + 1:]
    d = {"stage": a[0], "repeats": 4, "tag": "anime",
         "rules": os.path.join(HERE, "r7_02_rules_anime.json")}
    i = 1
    while i < len(a):
        if a[i].startswith("--"):
            k = a[i][2:].replace("-", "_")
            v = a[i + 1] if i + 1 < len(a) and not a[i + 1].startswith("--") else "1"
            d[k] = v
            i += 2
        else:
            i += 1
    d["repeats"] = int(d["repeats"])
    return d


def wjson(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, default=float)


_ORIG_BUILD_GLASSES = C.build_glasses


def build_glasses_gated(eye_spec, rules):
    """Shared frame builder, unless the rule set says this asset has no glasses."""
    g = rules.get("glasses") or {}
    if not bool(g.get("enabled", True)):
        rec = {"enabled": False, "built": False,
               "why": g.get("why", "glasses.enabled=false in the rule set"),
               "part_shipped": False,
               "removed_from_inventory": True}
        L.log("GLASSES_DISABLED", json.dumps(rec, default=float))
        return None, None, rec
    co, tr, rec = _ORIG_BUILD_GLASSES(eye_spec, rules)
    rec = dict(rec)
    rec["enabled"] = True
    rec["built"] = co is not None and len(co) > 0
    return co, tr, rec


class PartitionLib:
    face_adjacency = staticmethod(caps.compact_adjacency)

    def __getattr__(self, key):
        return getattr(L, key)


def close_eye_holes(tris, remove, cow, nv, cen, nrm, rules):
    hubs, fans, meta = L.boundary_cap(tris, remove, cow, nv)
    if fans is None or not len(fans):
        raise ValueError('missing eye socket rims')
    # boundary_cap closes the removed patch; we close its complement instead.
    hubs, fans, meta = caps.recess(cow, hubs, fans[:, [1, 0, 2]], meta, eye=True)
    return hubs, fans, meta, [dict(meta, mode='anime_recessed_collar')]


def main():
    A = args()
    stage = A["stage"]
    os.makedirs(A.get("out", "."), exist_ok=True)
    os.makedirs(A.get("run", "."), exist_ok=True)
    iv = {"stage": stage, "blend": A["blend"], "out": A["out"], "run": A["run"],
          "tag": A["tag"], "repeats": A["repeats"],
          "blend_sha256": L.fsha(A["blend"]) if os.path.exists(A["blend"]) else None,
          "driver": "r7_02_anime_driver.py",
          "script_sha256": {n: L.fsha(os.path.join(HERE, n)) for n in
                            ('r7_02_anime_driver.py', 'r7_02_anime_caps.py',
                             'r7_02_lib.py', 'r7_02_carve.py', 'r7_02_split.py')},
          "rules_file_sha256": L.fsha(A['rules']),
          "anime_overrides": ['no glasses', 'socket and facial collars', 'compact CSR'],
          "argv": sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []}
    iv['script_sha256']['r7_02_anime_freeze.py'] = L.fsha(os.path.join(HERE, 'r7_02_anime_freeze.py'))
    iv['script_sha256']['r7_02_anime_partition.py'] = L.fsha(os.path.join(HERE, 'r7_02_anime_partition.py'))
    wjson(os.path.join(A["out"], "invocation_%s.json" % stage), iv)
    try:
        with open(A['rules'], encoding='utf-8') as f:
            if json.load(f).get('glasses', {}).get('enabled') is not False:
                raise ValueError('anime requires glasses.enabled=false')
        if stage != 'partition':
            with open(os.path.join(A['out'], 'invocation_partition.json'), encoding='utf-8') as f:
                partition = json.load(f)
            for key in ('blend_sha256', 'rules_file_sha256'):
                if partition[key] != iv[key]:
                    raise ValueError('changed since partition: ' + key)
        if stage == 'partition':
            S.L = PartitionLib()
        elif stage == 'split':
            frozen_path = os.path.join(A['out'], 'invocation_freeze.json')
            if os.path.exists(os.path.join(A['out'], 'invocation_freeze_prepare.json')):
                frozen_path = os.path.join(A['out'], 'invocation_freeze_prepare.json')
            with open(frozen_path, encoding='utf-8') as f:
                frozen = json.load(f)
            for key in ('blend_sha256', 'rules_file_sha256', 'script_sha256'):
                if frozen[key] != iv[key]:
                    raise ValueError('changed since freeze: ' + key)
            A['skin_cap_hook'] = caps.recess
        elif stage not in ('freeze', 'freeze_prepare', 'freeze_orig', 'freeze_cut') or A['repeats'] < 3:
            raise ValueError('expected partition, freeze (at least three repeats), or split')
        C.build_glasses = build_glasses_gated
        C.close_eye_holes = close_eye_holes
        if stage == 'freeze_prepare':
            rc = freeze.prepare(A)
        elif stage in ('freeze_orig', 'freeze_cut'):
            with open(os.path.join(A['out'], 'invocation_freeze_prepare.json'), encoding='utf-8') as f:
                prepared = json.load(f)
            for key in ('blend_sha256', 'rules_file_sha256', 'script_sha256'):
                if prepared[key] != iv[key]:
                    raise ValueError('changed since freeze preparation: ' + key)
            rc = freeze.render(A, stage[7:])
        else:
            rc = S.STAGES[stage](A)
        if stage == 'partition' and A.get('seam_proof'):
            anime_partition.apply_structural_bridge(A)
        if stage == 'split':
            path = os.path.join(A['out'], 'r7_02_split.json')
            with open(path, encoding='utf-8') as f:
                result = json.load(f)
            skin = result['parts']['SKIN']
            if not skin['cap_meta'].get('collar_loops'):
                raise ValueError('no front facial collars in split')
            skin['provenance']['cap_faces'] = (
                'SKIN -1: eye socket collar; -2: part closures with facial collars. '
                'Within each sentinel group see face_ranges_local in carve.cap_loop_detail[0] '
                'and parts.SKIN.cap_meta respectively; start inclusive, end exclusive.')
            wjson(path, result)
    except Exception:
        wjson(os.path.join(A["out"], "error_%s.json" % stage),
              {"stage": stage, "error": traceback.format_exc(), "invocation": iv})
        L.log("STAGE_FAILED", stage)
        traceback.print_exc()
        sys.stdout.flush()
        os._exit(1)
    L.log("STAGE_OK", stage, rc)
    sys.stdout.flush()
    os._exit(0)


if __name__ == '__main__':
    main()
