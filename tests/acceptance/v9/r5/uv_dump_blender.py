"""Dump per-loop UV of a Tripo .blend to .npy (Blender side of the UV repair kit)."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
import bpy
import numpy as np

ROOT = Path(r"F:\SourceCodeLibrary\Projects\dsh-agent-team-ui-testing")
OUT = ROOT / 'tests/acceptance/runs/v9-r5-uv-repair-kit'
BLENDS = {
    'tripo-real-head': ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_head.blend',
    'tripo-real-body': ROOT / 'tests/acceptance/evidence/v9/tripo-input/realistic-body/tripo_realistic_body.blend',
    'tripo-anime-head': ROOT / 'tests/acceptance/evidence/v9/tripo-input/anime-head/tripo_anime_head.blend',
    'tripo-anime-body': ROOT / 'tests/acceptance/evidence/v9/tripo-input/anime-body/tripo_anime_body.blend',
}

OUT.mkdir(parents=True, exist_ok=True)
for key, blend in BLENDS.items():
    if not blend.exists():
        print('MISSING', key, blend)
        continue
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    mesh = meshes[0].data
    nl = len(mesh.loops)
    npoly = len(mesh.polygons)
    uv = np.empty(nl * 2, dtype=np.float32)
    mesh.uv_layers.active.data.foreach_get('uv', uv)
    uv = uv.reshape(nl, 2)
    np.save(OUT / f'{key}_uv.npy', uv)
    # loop_start / loop_total to rebuild triangles
    ls = np.empty(npoly, dtype=np.int32)
    lt = np.empty(npoly, dtype=np.int32)
    mesh.polygons.foreach_get('loop_start', ls)
    mesh.polygons.foreach_get('loop_total', lt)
    np.save(OUT / f'{key}_loopstart.npy', ls)
    np.save(OUT / f'{key}_looptotal.npy', lt)
    print('UV_DUMP', key, nl, npoly, int(lt.max()), int(lt.min()))
print('UV_DUMP_DONE')
